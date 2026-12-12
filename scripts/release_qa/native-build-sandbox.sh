#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run only inside the existing QA mapped-user/PID/mount/net namespaces.
set -eu
work=$1
entry=${2:-/work/build-glibc.sh}
case "$entry" in /work/*.sh) ;; *) echo 'expected a QA /work shell entry point' >&2; exit 2;; esac
awk '$1==0 && $2==1000000 && $3==65536 {ok=1} END {exit !ok}' /proc/self/uid_map
mount --make-rprivate /
root=$work/.namespace-root
mount -t tmpfs -o size=64m,mode=755 tmpfs "$root"
mkdir -p "$root/usr" "$root/work" "$root/tmp" "$root/proc" "$root/dev" "$root/etc" "$root/.old-root"
# Public system toolchain is visible read-only; no host home or runtime state.
mount --bind /usr "$root/usr"
mount -o remount,bind,ro "$root/usr"
ln -s usr/bin "$root/bin";ln -s usr/sbin "$root/sbin";ln -s usr/lib "$root/lib";ln -s usr/lib64 "$root/lib64"
mount --bind "$work" "$root/work"
mount -t tmpfs -o size=256m,mode=1777 tmpfs "$root/tmp"
mount -t proc proc "$root/proc"
for node in null zero full random urandom; do touch "$root/dev/$node";mount --bind "/dev/$node" "$root/dev/$node";done
printf 'root:x:0:0:QA:/tmp:/bin/sh\nnobody:x:65534:65534:QA:/tmp:/bin/false\n' > "$root/etc/passwd"
printf 'root:x:0:\nnogroup:x:65534:\n' > "$root/etc/group"
mkdir -p "$root/etc/alternatives"
mount --bind /etc/alternatives "$root/etc/alternatives"
mount -o remount,bind,ro "$root/etc/alternatives"
cp /etc/ld.so.cache "$root/etc/ld.so.cache"
cd "$root"
pivot_root . .old-root
exec /bin/sh -ec 'umount -l /.old-root;rmdir /.old-root;exec /work/native-init /bin/sh "$1"' qa-native-build "$entry"
