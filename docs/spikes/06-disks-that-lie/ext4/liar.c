// A block device that lies, as a FUSE file ("disk") for a loop device, steered through a second file ("ctl").
// Test equipment, not part of s0. Commands, each one write to ctl:
//   ok            behave
//   fail          refuse (EIO) every 512-byte-aligned chunk write that holds s0 data (see MARK)
//   lose N        report the Nth 4 KB block holding s0 data as written, but drop it
//   shift N       store the Nth such block 4 KB further on
// Reading ctl gives "SEEN TOLD": blocks with s0 data written since the last lie was ordered, and lies told.
#define FUSE_USE_VERSION 31
#define _GNU_SOURCE
#include <fuse.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static const unsigned char MARK[7] = {0x00, 0x73, 0x65, 0x69, 0x6c, 0x30, 0x73};  // bytes 1-7 of the store's magic
static int back;
static off_t size;
static char mode[8] = "ok";
static long nth, seen, told;

static int marked(const char *b, size_t n) {
    for (size_t i = 0; i + 512 <= n; i += 512)
        if (!memcmp(b + i + 1, MARK, 7)) return 1;
    return 0;
}
static int l_getattr(const char *p, struct stat *s, struct fuse_file_info *fi) {
    (void)fi;
    memset(s, 0, sizeof *s);
    if (!strcmp(p, "/")) { s->st_mode = S_IFDIR | 0755; s->st_nlink = 2; return 0; }
    s->st_nlink = 1;
    if (!strcmp(p, "/disk")) { s->st_mode = S_IFREG | 0600; s->st_size = size; return 0; }
    if (!strcmp(p, "/ctl")) { s->st_mode = S_IFREG | 0600; s->st_size = 64; return 0; }
    return -ENOENT;
}
static int l_open(const char *p, struct fuse_file_info *fi) { (void)p; fi->direct_io = 1; return 0; }
static int l_truncate(const char *p, off_t n, struct fuse_file_info *fi) { (void)p; (void)n; (void)fi; return 0; }
static int l_read(const char *p, char *b, size_t n, off_t at, struct fuse_file_info *fi) {
    (void)fi;
    if (!strcmp(p, "/ctl")) {
        char t[64];
        int k = snprintf(t, sizeof t, "%ld %ld\n", seen, told);
        if (at >= k) return 0;
        if (n > (size_t)(k - at)) n = k - at;
        memcpy(b, t + at, n);
        return n;
    }
    ssize_t r = pread(back, b, n, at);
    return r < 0 ? -errno : r;
}
static int l_write(const char *p, const char *b, size_t n, off_t at, struct fuse_file_info *fi) {
    (void)fi;
    if (!strcmp(p, "/ctl")) {
        char t[32] = {0};
        memcpy(t, b, n < 31 ? n : 31);
        nth = 0;
        sscanf(t, "%7s %ld", mode, &nth);
        if (strcmp(mode, "ok")) seen = told = 0;  // "ok" keeps the counts, so they can be read afterwards
        return n;
    }
    if (!strcmp(mode, "fail") && marked(b, n)) { told++; return -EIO; }
    for (size_t i = 0; i < n;) {
        size_t k = 4096 - (at + i) % 4096;
        if (k > n - i) k = n - i;
        off_t to = at + i;
        if (marked(b + i, k) && ++seen == nth) {
            if (!strcmp(mode, "lose")) { told++; i += k; continue; }
            if (!strcmp(mode, "shift")) { told++; to += 4096; }
        }
        ssize_t r = pwrite(back, b + i, k, to);
        if (r != (ssize_t)k) return -EIO;
        i += k;
    }
    return n;
}
static int l_fsync(const char *p, int d, struct fuse_file_info *fi) { (void)p; (void)d; (void)fi; return 0; }
static void *l_init(struct fuse_conn_info *c, struct fuse_config *f) { (void)c; f->kernel_cache = 0; f->attr_timeout = 0; return NULL; }
static const struct fuse_operations ops = {
    .getattr = l_getattr, .open = l_open, .read = l_read, .write = l_write, .truncate = l_truncate, .fsync = l_fsync, .init = l_init };

int main(int argc, char **argv) {  // liar BACKING MOUNTPOINT
    if (argc != 3) return 2;
    back = open(argv[1], O_RDWR);
    struct stat s;
    if (back < 0 || fstat(back, &s)) { perror(argv[1]); return 1; }
    size = s.st_size;
    char *a[] = {argv[0], argv[2], "-s", NULL};  // one thread, so "the Nth write" is well defined
    return fuse_main(3, a, &ops, NULL);
}
