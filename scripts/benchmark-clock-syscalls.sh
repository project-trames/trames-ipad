#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run inside a guest with cc. The gaps separate the loops in a cumulative
# host profile. Use the same script without profiling for wall-clock timing.
set -eu
d=$(mktemp -d)
cd "$d"
trap 'rm -f m.c m; cd /; rmdir "$d"' EXIT
cat >m.c <<'C'
#define _GNU_SOURCE
#include <sys/syscall.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
static double now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        abort();
    return t.tv_sec + t.tv_nsec * 1e-9;
}
int main(void) {
    struct timespec t;
    sleep(2);
    double a = now();
    for (int i = 0; i < 400000; i++)
        if (syscall(SYS_getpid) < 1)
            abort();
    printf("getpid %.3f us\n", (now() - a) * 2.5);
    fflush(stdout);
    sleep(2);
    a = now();
    for (int i = 0; i < 130000; i++)
        if (syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &t))
            abort();
    printf("clock %.3f us\n", (now() - a) * 1e6 / 130000);
    fflush(stdout);
    sleep(2);
}
C
cc -O2 m.c -o m
./m
