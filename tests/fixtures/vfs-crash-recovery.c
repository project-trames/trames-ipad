// SPDX-License-Identifier: GPL-3.0-or-later
// Acknowledged files are immutable after the checkpoint marker.
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum { FILES = 24, BYTES = 4096 };
static void require(int ok, const char *operation) {
    if (!ok) { perror(operation); exit(1); }
}
static void name(char *out, size_t capacity, const char *base, const char *suffix) {
    int size = snprintf(out, capacity, "%s/%s", base, suffix);
    require(size > 0 && (size_t)size < capacity, "bounded fixture path");
}
static void data(unsigned char *out, int file) {
    for (int i = 0; i < BYTES; ++i) out[i] = (unsigned char)((file * 17 + i * 13) ^ 0xc3);
}
int main(int argc, char **argv) {
    require(argc == 3, "usage: prepare|verify BASE");
    const char *base = argv[2];
    char path[4096], pending[4096], tree[4096];
    name(pending, sizeof(pending), base, "pending");
    name(tree, sizeof(tree), base, "tree");
    unsigned char expected[BYTES], actual[BYTES];
    if (!strcmp(argv[1], "prepare")) {
        require(mkdir(base, 0700) == 0, "mkdir base");
        require(mkdir(pending, 0700) == 0, "mkdir pending");
        for (int file = 0; file < FILES; ++file) {
            char suffix[48]; snprintf(suffix, sizeof(suffix), "file-%02d", file);
            name(path, sizeof(path), pending, suffix);
            int fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
            require(fd >= 0, "create checkpoint file"); data(expected, file);
            size_t done = 0;
            while (done < BYTES) {
                ssize_t n = write(fd, expected + done, BYTES - done);
                require(n > 0, "write checkpoint bytes"); done += (size_t)n;
            }
            require(fsync(fd) == 0, "fsync file"); require(close(fd) == 0, "close file");
        }
        name(path, sizeof(path), pending, "link-text");
        require(symlink("file-00", path) == 0, "symlink");
        int dir = open(pending, O_RDONLY | O_DIRECTORY);
        require(dir >= 0 && fsync(dir) == 0, "fsync pending directory"); close(dir);
        require(rename(pending, tree) == 0, "atomic directory rename");
        dir = open(base, O_RDONLY | O_DIRECTORY);
        require(dir >= 0 && fsync(dir) == 0, "fsync parent directory"); close(dir);
        puts("DURABLE_CHECKPOINT_READY"); fflush(stdout);
        // These post-checkpoint entries may be present or absent after a crash.
        for (int file = 0; file < 8; ++file) {
            char suffix[48]; snprintf(suffix, sizeof(suffix), "uncommitted-%02d", file);
            name(path, sizeof(path), base, suffix);
            int fd = open(path, O_CREAT | O_WRONLY, 0600);
            if (fd >= 0) {
                ssize_t written = write(fd, expected, sizeof(expected));
                close(fd);
                if (written < 0) break;
            }
        }
        for (;;) pause();
    }
    require(!strcmp(argv[1], "verify"), "known mode");
    int count = 0;
    DIR *directory = opendir(tree); require(directory != NULL, "replayed directory");
    struct dirent *entry;
    while ((entry = readdir(directory))) if (strncmp(entry->d_name, "file-", 5) == 0) ++count;
    closedir(directory); require(count == FILES, "exact acknowledged file set");
    for (int file = 0; file < FILES; ++file) {
        char suffix[48]; snprintf(suffix, sizeof(suffix), "file-%02d", file);
        name(path, sizeof(path), tree, suffix);
        int fd = open(path, O_RDONLY); require(fd >= 0, "reopen acknowledged file");
        size_t done = 0;
        while (done < BYTES) {
            ssize_t n = read(fd, actual + done, BYTES - done);
            require(n > 0, "read acknowledged bytes"); done += (size_t)n;
        }
        unsigned char extra; require(read(fd, &extra, 1) == 0, "exact acknowledged length");
        close(fd); data(expected, file);
        require(memcmp(expected, actual, BYTES) == 0, "acknowledged bytes unchanged");
        printf("CHECKPOINT_FILE %02d %d\n", file, BYTES);
        require(fwrite(actual, 1, BYTES, stdout) == BYTES, "publish recovered bytes");
        putchar('\n');
    }
    name(path, sizeof(path), tree, "link-text");
    char link[32] = {0}; ssize_t size = readlink(path, link, sizeof(link));
    require(size == 7 && memcmp(link, "file-00", 7) == 0, "replayed symlink");
    puts("CRASH_RECOVERY_OK files=24 bytes=98304");
    return 0;
}
