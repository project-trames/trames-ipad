// SPDX-License-Identifier: GPL-3.0-or-later
// Supplemental Linux ABI coverage; not a modified upstream gVisor test.
#define _GNU_SOURCE
#include <errno.h>
#include <linux/prctl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef PR_GET_AUXV
#define PR_GET_AUXV 0x41555856
#endif

static int checks;
static void check(int condition, const char *name) {
    if (!condition) {
        fprintf(stderr, "FAIL %s: errno=%d (%s)\n", name, errno, strerror(errno));
        exit(1);
    }
    ++checks;
    printf("PASS %s\n", name);
    fflush(stdout);
}

int main(int argc, char **argv) {
    const unsigned long slack = 1000003;
    if (argc == 2 && strcmp(argv[1], "--exec") == 0) {
        check(prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == (int)slack,
              "timer-slack-preserved-across-exec");
        return 0;
    }
    check(prctl(PR_GET_TIMING, 0UL, 0UL, 0UL, 0UL) == PR_TIMING_STATISTICAL,
          "get-statistical-timing");
    check(prctl(PR_SET_TIMING, PR_TIMING_STATISTICAL, 0UL, 0UL, 0UL) == 0,
          "set-statistical-timing");
    errno = 0;
    check(prctl(PR_SET_TIMING, 999UL, 0UL, 0UL, 0UL) == -1 && errno == EINVAL,
          "reject-unknown-timing");
    int original = prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL);
    check(original >= 0, "query-original-timer-slack");
    check(prctl(PR_SET_TIMERSLACK, slack, 0UL, 0UL, 0UL) == 0,
          "set-thread-timer-slack");
    check(prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == (int)slack,
          "query-thread-timer-slack");
    pid_t child = fork();
    check(child >= 0, "fork-for-timer-slack");
    if (child == 0) {
        check(prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == (int)slack,
              "fork-inherits-current-timer-slack");
        check(prctl(PR_SET_TIMERSLACK, 42UL, 0UL, 0UL, 0UL) == 0,
              "child-changes-independent-timer-slack");
        check(prctl(PR_SET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == 0,
              "child-resets-inherited-default");
        check(prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == (int)slack,
              "child-default-is-fork-inherited-value");
        execl(argv[0], argv[0], "--exec", (char *)NULL);
        perror("exec supplemental prctl fixture");
        _exit(1);
    }
    int status = -1;
    check(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 0,
          "child-and-exec-complete");
    check(prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == (int)slack,
          "child-does-not-change-parent-slack");
    check(prctl(PR_SET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == 0,
          "parent-resets-original-default");
    check(prctl(PR_GET_TIMERSLACK, 0UL, 0UL, 0UL, 0UL) == original,
          "parent-original-default-restored");
    check(prctl(PR_TASK_PERF_EVENTS_DISABLE, 0UL, 0UL, 0UL, 0UL) == 0,
          "disable-creators-perf-events");
    check(prctl(PR_TASK_PERF_EVENTS_ENABLE, 0UL, 0UL, 0UL, 0UL) == 0,
          "enable-creators-perf-events");
    static int tid_word;
    check(syscall(SYS_set_tid_address, &tid_word) == syscall(SYS_gettid),
          "set-original-clear-child-tid");
    uintptr_t tid_address = 0;
    check(prctl(PR_GET_TID_ADDRESS, &tid_address, 0UL, 0UL, 0UL) == 0
              && tid_address == (uintptr_t)&tid_word,
          "get-original-clear-child-tid");
    int capacity = prctl(PR_GET_AUXV, 1UL, 0UL, 0UL, 0UL);
    check(capacity >= 16 && capacity <= 4096 && capacity % 16 == 0,
          "auxv-size-query-does-not-touch-pointer");
    unsigned char *data = malloc((size_t)capacity + 32);
    check(data != NULL, "allocate-auxv-oracle");
    memset(data, 0xa5, (size_t)capacity + 32);
    check(prctl(PR_GET_AUXV, data, (unsigned long)capacity + 32, 0UL, 0UL) == capacity,
          "auxv-copy-returns-full-capacity");
    for (int i = capacity; i < capacity + 32; ++i)
        check(data[i] == 0xa5, "auxv-copy-does-not-overrun-capacity");
    const uintptr_t *pairs = (const uintptr_t *)data;
    int saw_pagesize = 0, saw_null = 0;
    for (int i = 0; i < capacity / 16; ++i) {
        if (pairs[2 * i] == AT_PAGESZ)
            saw_pagesize = pairs[2 * i + 1] == getauxval(AT_PAGESZ);
        if (pairs[2 * i] == AT_NULL) { saw_null = 1; break; }
    }
    check(saw_pagesize && saw_null, "auxv-matches-current-image-and-is-terminated");
    unsigned char prefix[16];
    check(prctl(PR_GET_AUXV, prefix, sizeof(prefix), 0UL, 0UL) == capacity
              && memcmp(prefix, data, sizeof(prefix)) == 0,
          "auxv-short-copy-has-original-prefix-and-full-return-size");
    errno = 0;
    check(prctl(PR_GET_AUXV, 1UL, 8UL, 0UL, 0UL) == -1 && errno == EFAULT,
          "auxv-invalid-output-pointer-faults");
    free(data);
    printf("PRCTL_CONTROLS_OK parent_checks=%d auxv_capacity=%d\n", checks, capacity);
    return 0;
}
