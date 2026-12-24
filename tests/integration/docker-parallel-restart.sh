#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run as root in an isolated Alpine session with Docker and bridge networking.
# Uses the installed musl BusyBox. No registry, existing Docker store or image.
set -eu
test -z "$(pgrep -x dockerd || :)"
root=$(mktemp -d /tmp/trames-start-XXXXXXXX)
cd "$root"
export DOCKER_HOST="unix://$root/docker.sock"
docker() { timeout -k 3 120 /usr/bin/docker "$@"; }
daemon=
stop() {
    if [ -n "$daemon" ]; then
        kill -TERM "$daemon" 2>/dev/null || :
        wait "$daemon" || :
        daemon=
    fi
}
cleanup() {
    if [ "$1" -ne 0 ]; then
        if [ -s state ]; then
            for name in $(awk '$2 != "running" || $3 != 0 {print $1}' state); do
                echo "Container log for $name"
                docker logs --tail 20 "${name#/}" || :
            done
        fi
        tail -n 30 daemon-*.log || :
    fi
    stop
    cd /
    if ! pgrep -x dockerd >/dev/null && ! grep -Fq "$root/" /proc/mounts; then
        rm -rf "$root"
    fi
}
trap 'cleanup $?' EXIT
start() {
    dockerd --host "$DOCKER_HOST" --data-root "$root/data" --exec-root "$root/exec" \
        --pidfile "$root/docker.pid" >"daemon-$1.log" 2>&1 &
    daemon=$!
    for i in $(seq 1 120); do
        if [ -S docker.sock ] && timeout -k 1 5 /usr/bin/docker info >/dev/null 2>&1; then
            return
        fi
        kill -0 "$daemon" || return 1
        sleep 1
    done
    return 1
}
check() {
    sleep 5
    docker ps -a --no-trunc --format '{{.ID}} {{.Names}} {{.Status}}'
    docker inspect -f '{{.Name}} {{.State.Status}} {{.RestartCount}} {{(index .NetworkSettings.Networks "qa-net").EndpointID}} {{.State.Error}}' "$@" >state
    cat state
    test "$(grep -cE '^/qa[0-9]+ running 0 [a-f0-9]+ *$' state)" -eq "$#"
    test "$(docker network inspect qa-net -f '{{len .Containers}}')" -eq "$#"
}
mkdir -p image/lib
cp /bin/busybox image/busybox
cp -L /lib/ld-musl-*.so.1 image/lib/
tar cf image.tar -C image .
start first
docker import image.tar stress:local
docker network create qa-net
set --
for i in $(seq 1 11); do
    docker create --restart always --network qa-net --name "qa$i" \
        -p 127.0.0.1:0:8080 stress:local /busybox sleep 900 >/dev/null
    set -- "$@" "qa$i"
done
pids=
for name do
    docker start "$name" &
    pids="$pids $!"
done
failed=0
for pid in $pids; do wait "$pid" || failed=1; done
check "$@"
test "$failed" -eq 0
for round in second third; do
    stop
    start "$round"
    check "$@"
done
address=$(docker port qa1 8080/tcp)
docker rm -f "$@"
test "$(docker network inspect qa-net -f '{{len .Containers}}')" -eq 0
# Reuse a previous endpoint name and the exact host port without repairing
# the network, deleting stale records or retrying an unsuccessful start.
docker run -d --name qa1 --network qa-net -p "$address:8080" stress:local /busybox sleep 900
check qa1
docker rm -f qa1
docker network rm qa-net
echo TRAMES_DOCKER_PARALLEL_OK
