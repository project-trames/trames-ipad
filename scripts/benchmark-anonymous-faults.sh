#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run inside a Linux guest with cc. Each line gives the page stride, first
# touch time and unmap time in microseconds per 1 MiB mapping. Exclude
# the first of six batches at each stride. Read before writing to check zeroes.
set -eu
d=$(mktemp -d)
cd "$d"
trap 'rm -f m.c m; cd /; rmdir "$d"' EXIT
cat >m.c <<'C'
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
static uint64_t ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
int main(void) {
    for (int stride = 1; stride <= 16; stride *= 4) {
        for (int k = 0; k < 6; k++) {
            size_t size = 1024 * 1024;
            uint64_t a = 0, b = 0;
            for (int round = 0; round < 32; round++) {
                volatile unsigned char *p =
                    mmap(NULL, size, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
                if (p == MAP_FAILED)
                    abort();
                uint64_t t = ns();
                for (int i = 0; i < 256; i += stride) {
                    if (p[i * 4096])
                        abort();
                    p[i * 4096] = 1;
                }
                uint64_t u = ns();
                if (munmap((void *)p, size))
                    abort();
                a += u - t;
                b += ns() - u;
            }
            if (k)
                printf("%d %.3f %.3f\n", stride, a / 32000., b / 32000.);
            fflush(stdout);
        }
    }
}
C
cc -O2 m.c -o m
./m
