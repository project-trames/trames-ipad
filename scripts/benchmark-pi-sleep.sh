#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run in a Linux guest with cc. Output threads, handoff, owner check and
# 5 ms nanosleep in nanoseconds. Discard the first acquisition per group.
set -eu
d=$(mktemp -d)
cd "$d"
trap 'rm -f m.c m; cd /; rmdir "$d"' EXIT
cat >m.c <<'C'
#define _GNU_SOURCE
#include <linux/futex.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

enum { SAMPLES = 400 };
static _Atomic int lock;
static uint64_t samples[SAMPLES][3], previous;
static int position, threads;

static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static void *run(void *unused) {
    (void)unused;
    for (int j = 0; j < SAMPLES / threads; j++) {
        if (syscall(SYS_futex, &lock, FUTEX_LOCK_PI_PRIVATE, 0, 0, 0, 0))
            abort();
        int i = position++;
        uint64_t acquired = now();
        if ((lock & FUTEX_TID_MASK) != gettid())
            abort();
        uint64_t start = now();
        if (nanosleep(&(struct timespec){0, 5000000}, NULL))
            abort();
        uint64_t end = now();
        samples[i][0] = acquired - previous;
        samples[i][1] = start - acquired;
        samples[i][2] = end - start;
        previous = end;
        if (syscall(SYS_futex, &lock, FUTEX_UNLOCK_PI_PRIVATE, 0, 0, 0, 0))
            abort();
    }
    return NULL;
}

int main(void) {
    const int counts[] = {1, 2, 100};
    for (unsigned i = 0; i < sizeof(counts) / sizeof(*counts); i++) {
        threads = counts[i];
        position = 0;
        pthread_t workers[100];
        for (int j = 0; j < threads; j++)
            if (pthread_create(&workers[j], NULL, run, NULL))
                abort();
        for (int j = 0; j < threads; j++)
            if (pthread_join(workers[j], NULL))
                abort();
        if (position != SAMPLES)
            abort();
        for (int j = 1; j < position; j++)
            printf("%d %llu %llu %llu\n", threads,
                   (unsigned long long)samples[j][0],
                   (unsigned long long)samples[j][1],
                   (unsigned long long)samples[j][2]);
        fflush(stdout);
    }
}
C
cc -O2 m.c -pthread -o m
./m
