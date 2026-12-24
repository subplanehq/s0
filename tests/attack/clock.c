//go:build ignore

// Loaded into each server with LD_PRELOAD. Adds the first number in the file $ATTACK_CLOCK to the wall clock.
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static volatile long long *shift;

__attribute__((constructor)) static void start(void) {
    int fd = open(getenv("ATTACK_CLOCK"), O_RDONLY | O_CLOEXEC);
    void *p = fd < 0 ? MAP_FAILED : mmap(0, 8, PROT_READ, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED) abort();
    close(fd);
    shift = p;
}

int clock_gettime(clockid_t id, struct timespec *t) {
    int r = syscall(SYS_clock_gettime, id, t);
    if (r || !shift || (id != CLOCK_REALTIME && id != CLOCK_REALTIME_COARSE)) return r;
    long long ns = t->tv_nsec + *shift % 1000000000;
    t->tv_sec += *shift / 1000000000;
    if (ns < 0) ns += 1000000000, t->tv_sec--;
    if (ns >= 1000000000) ns -= 1000000000, t->tv_sec++;
    t->tv_nsec = ns;
    return 0;
}
