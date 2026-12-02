// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

enum { WORKERS = 4, BINDS = 100 };
static pthread_barrier_t barrier;
static atomic_uint signals, finished, interrupted;
static char directory[80];
static void caught(int signal) {
    (void)signal;
    atomic_fetch_add_explicit(&signals, 1, memory_order_relaxed);
}
static void *worker(void *opaque) {
    unsigned index = *(unsigned *)opaque;
    int start = pthread_barrier_wait(&barrier);
    assert(start == 0 || start == PTHREAD_BARRIER_SERIAL_THREAD);
    for (unsigned i = 0; i < BINDS; ++i) {
        int fd = socket(AF_UNIX, SOCK_STREAM, 0);
        assert(fd >= 0);
        struct sockaddr_un address = {.sun_family = AF_UNIX};
        int n = snprintf(address.sun_path, sizeof address.sun_path, "%s/%u-%u", directory, index, i);
        assert(n > 0 && (size_t)n < sizeof address.sun_path);
        int result = bind(fd, (void *)&address, sizeof address);
        if (result < 0 && errno == EINTR) {
            atomic_fetch_add_explicit(&interrupted, 1, memory_order_relaxed);
        } else {
            assert(result == 0);
            assert(unlink(address.sun_path) == 0);
        }
        assert(close(fd) == 0);
    }
    atomic_fetch_add_explicit(&finished, 1, memory_order_release);
    return NULL;
}
int main(void) {
    struct sigaction action = {.sa_handler = caught};
    assert(sigemptyset(&action.sa_mask) == 0);
    // Deliberately omit SA_RESTART: internal bind exclusion is not peer I/O.
    assert(sigaction(SIGUSR1, &action, NULL) == 0);
    assert(mkdir("/tmp", 0777) == 0 || errno == EEXIST);
    snprintf(directory, sizeof directory, "/tmp/trames-bind-signal-%ld", (long)getpid());
    assert(mkdir(directory, 0700) == 0);
    assert(pthread_barrier_init(&barrier, NULL, WORKERS + 1) == 0);
    pthread_t threads[WORKERS]; unsigned indices[WORKERS];
    for (unsigned i = 0; i < WORKERS; ++i) {
        indices[i] = i;
        assert(pthread_create(&threads[i], NULL, worker, &indices[i]) == 0);
    }
    int start = pthread_barrier_wait(&barrier);
    assert(start == 0 || start == PTHREAD_BARRIER_SERIAL_THREAD);
    while (atomic_load_explicit(&finished, memory_order_acquire) < WORKERS) {
        for (unsigned i = 0; i < WORKERS; ++i) {
            int result = pthread_kill(threads[i], SIGUSR1);
            assert(result == 0 || result == ESRCH);
        }
        struct timespec delay = {.tv_nsec = 200000};
        assert(nanosleep(&delay, NULL) == 0);
    }
    for (unsigned i = 0; i < WORKERS; ++i) assert(pthread_join(threads[i], NULL) == 0);
    assert(pthread_barrier_destroy(&barrier) == 0);
    assert(rmdir(directory) == 0);
    printf("unix-bind-signal binds=%u signals=%u eintr=%u\n", WORKERS * BINDS,
           atomic_load(&signals), atomic_load(&interrupted));
    assert(atomic_load(&signals) > 0);
    assert(atomic_load(&interrupted) == 0);
    return 0;
}
