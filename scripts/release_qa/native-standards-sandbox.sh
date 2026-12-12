#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Invoke only inside mapped user, PID, mount, net, IPC and UTS namespaces.
set -eu
base=$1; inputs=$2; results=$3; work=$4; mode=$5
# Refuse a host-root identity map. Guest uid 0 must map to the non-root QA range.
awk '$1==0 && $2==1000000 && $3==65536 {ok=1} END {exit !ok}' /proc/self/uid_map
mount --make-rprivate /
root=$work/root
mount -t tmpfs -o size=256m,mode=755 tmpfs "$root"
cp -R "$base"/. "$root/"
mkdir -p "$root/opt/inputs" "$root/results" "$root/proc" "$root/dev" "$root/tmp" "$root/.old-root"
chmod 1777 "$root/tmp"
mount --bind "$inputs" "$root/opt/inputs"
mount -o remount,bind,ro "$root/opt/inputs"
mount --bind "$results" "$root/results"
mount -t proc proc "$root/proc"
for node in null zero full random urandom; do
 touch "$root/dev/$node"
 mount --bind "/dev/$node" "$root/dev/$node"
done
cd "$root"
pivot_root . .old-root
exec /bin/sh -ec '/bin/busybox umount -l /.old-root; /bin/busybox rmdir /.old-root; exec /native-init /usr/bin/python3 /qa/standards_run.py /opt/inputs /results' qa-native
