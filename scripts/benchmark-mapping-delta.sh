#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run inside a guest with cc and memfd_create. Columns in microseconds:
# untouched shared pages, getpid, protect R/RW + byte write on a different
# memfd, anonymous map + write + unmap. Discard the warm-up at each size.
set -eu
d=$(mktemp -d)
cd "$d"
trap 'rm -f m.c m; cd /; rmdir "$d"' EXIT
cat >m.c <<'C'
#define _GNU_SOURCE
#include <sys/mman.h>
#include <sys/syscall.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <stdint.h>
#include <time.h>
static uint64_t ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
static volatile unsigned char *pool(int pages) {
    int fd = memfd_create("bindings", 0);
    if (fd < 0 || ftruncate(fd, 4096UL * pages))
        abort();
    volatile unsigned char *p =
        mmap(NULL, 4096UL * pages, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED || close(fd))
        abort();
    for (int i = 0; i < pages; i++)
        p[4096 * i] = i;
    return p;
}
int main(void) {
    int sizes[] = {1, 256, 1024, 4096, 1};
    for (int s = 0; s < 5; s++) {
        int n = sizes[s];
        volatile unsigned char *p = pool(n);
        volatile unsigned char *q = pool(1);
        for (int r = 0; r < 4; r++) {
            uint64_t a = ns();
            for (int i = 0; i < 500; i++)
                if (syscall(SYS_getpid) < 1)
                    abort();
            uint64_t b = ns();
            for (int i = 0; i < 64; i++) {
                if (mprotect((void *)q, 4096, PROT_READ) ||
                    mprotect((void *)q, 4096, PROT_READ | PROT_WRITE))
                    abort();
                q[0]++;
            }
            uint64_t c = ns();
            for (int i = 0; i < 64; i++) {
                volatile char *tmp = mmap(0, 4096, PROT_READ | PROT_WRITE,
                                          MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
                if (tmp == MAP_FAILED)
                    abort();
                *tmp = 1;
                if (munmap((void *)tmp, 4096))
                    abort();
            }
            uint64_t z = ns();
            if (r)
                printf("%d %.3f %.3f %.3f\n", n, (b - a) / 500000.,
                       (c - b) / 64000., (z - c) / 64000.);
            fflush(stdout);
        }
        for (int i = 0; i < n; i++)
            if (p[i * 4096] != (i & 255))
                abort();
        if (q[0] || munmap((void *)q, 4096) || munmap((void *)p, n * 4096))
            abort();
    }
}
C
cc -O2 m.c -o m
./m
