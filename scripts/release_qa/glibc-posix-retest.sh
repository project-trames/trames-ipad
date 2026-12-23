#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run only inside the QA guest with the owned glibc snapshot mounted at /work.
# Use <arch> --prepare-only before the first make test on a fresh snapshot.
set -eu
case "${1-}" in arm64|native) ;; *) exit 2 ;; esac
case "$#:${2-}" in 1:|2:--prepare-only) ;; *) exit 2 ;; esac
cd "/work/glibc-$1-build"
src=../glibc-d2097651cc57834dbfcaa102ddfacae0d86cfb66
test -s iconvdata/ISO8859-1.so
test -s "$src/iconvdata/gconv-modules"
test -s "$src/iconvdata/gconv-modules-extra.conf"
mkdir -p iconvdata/gconv-modules.d
for x in gconv-modules gconv-modules.d/gconv-modules-extra.conf; do
    f="$src/iconvdata/${x##*/}"
    if test -e "iconvdata/$x"; then cmp "$f" "iconvdata/$x"; else cp "$f" "iconvdata/$x"; fi
done
if test "${2-}" = --prepare-only; then exit 0; fi

# Keep old evidence. Force upstream gen-locales.mk to regenerate the locales
# even if a previous short write left a valid-looking LC_CTYPE timestamp.
base=$(mktemp -d /work/qa-gconv-XXXXXX)
echo "$base"
for d in localedata/*/LC_COLLATE; do
    if test -f "$d" && test "$(stat -c %s "$d")" = 1048576; then
        mv "${d%/*}" "$base/"
    fi
done
status=0
for name in tst-regex tst-fnmatch; do
    t=posix/$name
    sha256sum "$t" > "$base/$name.sha256"
    cat "$base/$name.sha256"
    for ext in test-result out; do
        if test -f "$t.$ext"; then mv "$t.$ext" "$base/"; fi
    done
    make test t="$t" run-built-tests=yes TEST_CC=gcc TEST_CXX=g++ AR=ar OBJDUMP=objdump \
        OBJCOPY=objcopy NM=nm READELF=readelf RANLIB=ranlib LD=ld BUILD_CC=gcc \
        > "$base/$name.log" 2>&1 || { tail -10 "$base/$name.log"; exit 1; }
    sha256sum -c "$base/$name.sha256"
    cat "$t.test-result"
    if ! grep -Fxq "PASS: $t" "$t.test-result" || ! grep -Fxq 'original exit status 0' "$t.test-result"; then
        tail -8 "$t.out"
        status=1
    fi
done
stat -c '%n %s' localedata/de_DE.UTF-8/LC_COLLATE
exit "$status"
