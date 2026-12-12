#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run inside a 64-bit Linux guest with cc. Single mapping rows report us per
# getpid after warmup. touch/sync/release are ns for the entire operation,
# tagged 0 for private and 1 for shared. many0 uses 64 memfds and many1
# aliases a single file 64 times. Modes 0/1/2 are no/sparse/continuous stores.
set -eu
d=$(mktemp -d)
cd "$d"
trap 'rm -f bench.c bench; cd /; rmdir "$d"' EXIT
cat >bench.c <<'C'
#define _GNU_SOURCE
#include <sys/mman.h>
#include <sys/syscall.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <time.h>
#include <stdint.h>
static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
static void probe(int shared, int pages) {
    int fd = -1;
    size_t n = 4096UL * pages;
    if (shared) {
        fd = memfd_create("qa-dirty", 0);
        if (fd < 0 || ftruncate(fd, n))
            abort();
    }
    volatile char *p =
        mmap(NULL, n, PROT_READ | PROT_WRITE,
             shared ? MAP_SHARED : MAP_PRIVATE | MAP_ANONYMOUS, fd, 0);
    if (p == MAP_FAILED)
        abort();
    uint64_t fault = now();
    for (size_t i = 0; i < n; i += 4096)
        p[i] = 1;
    printf("touch %d %d %lu\n", shared, pages, now() - fault);
    long pid = syscall(SYS_getpid);
    for (int r = 0; r < 4; r++) {
        uint64_t a = now();
        for (int i = 0; i < 2000; i++)
            if (syscall(SYS_getpid) != pid)
                abort();
        uint64_t z = now();
        if (r)
            printf("%s %d %.3f\n", shared ? "memfd" : "private", pages,
                   (z - a) / 2000000.);
    }
    fflush(stdout);
    fault = now();
    if (msync((void *)p, n, MS_SYNC))
        abort();
    printf("sync %d %d %lu\n", shared, pages, now() - fault);
    fault = now();
    if (munmap((void *)p, n))
        abort();
    if (fd >= 0)
        close(fd);
    printf("release %d %d %lu\n", shared, pages, now() - fault);
}

static void many(int aliases) {
    volatile char *p[64];
    int fd = -1;
    for (int j = 0; j < 64; j++) {
        if (!aliases || !j) {
            fd = memfd_create("pool", 0);
            if (fd < 0 || ftruncate(fd, 262144))
                abort();
        }
        p[j] = mmap(0, 262144, 3, MAP_SHARED, fd, 0);
        if (p[j] == MAP_FAILED)
            abort();
        for (int i = 0; i < 64; i++)
            p[j][4096 * i] = 1;
        if (!aliases || j == 63)
            close(fd);
    }
    for (int r = 0; r < 3; r++) {
        uint64_t a = now();
        for (int i = 0; i < 2000; i++) {
            if (r == 1 && !(i % 64))
                p[0][0]++;
            if (r == 2)
                p[i % 64][4096 * ((i / 64) % 64)]++;
            syscall(SYS_getpid);
        }
        printf("many%d %d %.3f\n", aliases, r, (now() - a) / 2000000.);
    }
    for (int j = 0; j < 64; j++)
        if (munmap((void *)p[j], 262144))
            abort();
}
int main(void) {
    for (int p = 1; p <= 4096; p *= 4)
        if (p == 1 || p >= 256) {
            probe(0, p);
            probe(1, p);
        }
    probe(0, 1);
    many(0);
    many(1);
    return 0;
}
C
cc -O2 bench.c -o bench
for i in 1 2 3 4 5; do ./bench; done
