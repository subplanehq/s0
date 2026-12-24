/* Disks that remember every write and flush, and that can go bad. A FUSE folder with one file per disk, to put loop
 * devices on. gcc -O2 -o baddisk baddisk.c $(pkg-config --cflags --libs fuse3)
 *   baddisk MOUNTPOINT FOLDER COUNT RECORD
 * FOLDER holds disk0, disk1 and so on, which exist already. FOLDER/log gets everything that was written, if RECORD is 1.
 * FOLDER/seq holds the number of records so far. Commands go to the file ctl, one at a time: DISK WHAT [HOW MANY] [BY].
 */
#define FUSE_USE_VERSION 34
#include <errno.h>
#include <fcntl.h>
#include <fuse_lowlevel.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

enum { WRITE = 1, FLUSH = 2 };
struct record { uint32_t kind, disk; uint64_t at, len; };

enum fault { OK, HANG, HANG_WRITES, HANG_READS, BAD_READS, BAD_WRITES, BAD_FLUSH, LOSE, FLIP_WRITE, FLIP_READ, MISPLACE, WRONG_READ };
static const char *names[] = { "ok", "hang", "hang-writes", "hang-reads", "bad-reads", "bad-writes", "bad-flush", "lose",
                               "flip-write", "flip-read", "misplace", "wrong-read" };

#define MOST 32
static struct disk { int fd; off_t size; enum fault fault; long left, by; } disks[MOST];
static int count, log_fd = -1;
static uint64_t *seq;
static uint64_t hits[MOST];

/* A request that hangs. It is let go when the disk is well again. */
static struct held { fuse_req_t req; struct held *next; int disk; } *held;

static struct disk *disk_of(fuse_ino_t ino) { return ino >= 3 && ino < 3 + (fuse_ino_t)count ? &disks[ino - 3] : NULL; }

static void note(uint32_t kind, uint32_t disk, const void *buf, uint64_t at, uint64_t len) {
    if (log_fd >= 0) {
        struct record r = { kind, disk, at, len };
        if (write(log_fd, &r, sizeof r) != sizeof r || (kind == WRITE && write(log_fd, buf, len) != (ssize_t)len)) { perror("log"); exit(1); }
    }
    __atomic_add_fetch(seq, 1, __ATOMIC_SEQ_CST);
}

/* Whether the fault hits this request. Faults with a count wear off. */
static int hit(struct disk *d, enum fault a, enum fault b) {
    if (d->fault != a && d->fault != b) return 0;
    hits[d - disks]++;
    if (d->left > 0 && --d->left == 0) d->fault = OK;
    return 1;
}
static void hold(fuse_req_t req, struct disk *d) {
    struct held *h = malloc(sizeof *h);
    h->req = req; h->next = held; h->disk = d - disks; held = h;
}

static void fill(fuse_ino_t ino, struct stat *st) {
    memset(st, 0, sizeof *st);
    st->st_ino = ino;
    struct disk *d = disk_of(ino);
    if (ino == 1) { st->st_mode = S_IFDIR | 0700; st->st_nlink = 2; }
    else { st->st_mode = S_IFREG | 0600; st->st_nlink = 1; st->st_size = d ? d->size : 0; st->st_blksize = 4096; st->st_blocks = st->st_size / 512; }
}
static void do_lookup(fuse_req_t req, fuse_ino_t parent, const char *name) {
    struct fuse_entry_param e;
    int n;
    char end;
    (void)parent;
    memset(&e, 0, sizeof e);
    if (!strcmp(name, "ctl")) e.ino = 2;
    else if (sscanf(name, "disk%d%c", &n, &end) == 1 && n >= 0 && n < count) e.ino = 3 + n;
    else { fuse_reply_err(req, ENOENT); return; }
    e.attr_timeout = e.entry_timeout = 1e6;
    fill(e.ino, &e.attr);
    fuse_reply_entry(req, &e);
}
static void do_getattr(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi) {
    struct stat st;
    (void)fi;
    fill(ino, &st);
    fuse_reply_attr(req, &st, 1e6);
}
static void do_setattr(fuse_req_t req, fuse_ino_t ino, struct stat *a, int what, struct fuse_file_info *fi) {
    (void)a; (void)what;
    do_getattr(req, ino, fi);
}
static void do_open(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi) {
    if (ino == 1) { fuse_reply_err(req, EISDIR); return; }
    fi->direct_io = 1;
    fuse_reply_open(req, fi);
}
static void do_read(fuse_req_t req, fuse_ino_t ino, size_t size, off_t at, struct fuse_file_info *fi) {
    (void)fi;
    struct disk *d = disk_of(ino);
    if (!d) {
        char text[MOST * 24];
        int n = 0;
        for (int i = 0; i < count; i++) n += sprintf(text + n, "%d %s %lu\n", i, names[disks[i].fault], hits[i]);
        if (at >= n) n = 0; else n -= at;
        fuse_reply_buf(req, text + at, (size_t)n < size ? (size_t)n : size);
        return;
    }
    if (hit(d, HANG, HANG_READS)) { hold(req, d); return; }
    if (hit(d, BAD_READS, BAD_READS)) { fuse_reply_err(req, EIO); return; }
    static char *buf;
    if (!buf) buf = malloc(1 << 21);
    if (hit(d, WRONG_READ, WRONG_READ)) at = at >= d->by ? at - d->by : at + d->by;
    ssize_t n = pread(d->fd, buf, size, at);
    if (n < 0) { fuse_reply_err(req, errno); return; }
    if (hit(d, FLIP_READ, FLIP_READ)) buf[n / 3] ^= 16;
    fuse_reply_buf(req, buf, n);
}
static int command(const char *text) {
    int n;
    char what[32];
    long left = 0, by = 0;
    if (sscanf(text, "%d %31s %ld %ld", &n, what, &left, &by) < 2 || n < 0 || n >= count) return EINVAL;
    for (unsigned i = 0; i < sizeof names / sizeof *names; i++) if (!strcmp(what, names[i])) {
        disks[n].fault = i; disks[n].left = left; disks[n].by = by;
        for (struct held **h = &held; i == OK && *h;) {
            struct held *x = *h;
            if (x->disk != n) { h = &x->next; continue; }
            *h = x->next;
            fuse_reply_err(x->req, EIO);
            free(x);
        }
        return 0;
    }
    return EINVAL;
}
static void do_write(fuse_req_t req, fuse_ino_t ino, const char *buf, size_t size, off_t at, struct fuse_file_info *fi) {
    (void)fi;
    struct disk *d = disk_of(ino);
    if (!d) {
        char text[128];
        snprintf(text, sizeof text, "%.*s", (int)size, buf);
        int e = command(text);
        if (e) fuse_reply_err(req, e); else fuse_reply_write(req, size);
        return;
    }
    if (hit(d, HANG, HANG_WRITES)) { hold(req, d); return; }
    if (hit(d, BAD_WRITES, BAD_WRITES)) { fuse_reply_err(req, EIO); return; }
    if (hit(d, LOSE, LOSE)) { fuse_reply_write(req, size); return; }
    if (hit(d, FLIP_WRITE, FLIP_WRITE)) ((char *)buf)[size / 3] ^= 16;
    if (hit(d, MISPLACE, MISPLACE)) at = at >= d->by ? at - d->by : at + d->by;
    if (pwrite(d->fd, buf, size, at) != (ssize_t)size) { fuse_reply_err(req, errno ? errno : EIO); return; }
    note(WRITE, d - disks, buf, at, size);
    fuse_reply_write(req, size);
}
static void do_fsync(fuse_req_t req, fuse_ino_t ino, int datasync, struct fuse_file_info *fi) {
    (void)datasync; (void)fi;
    struct disk *d = disk_of(ino);
    if (d && hit(d, HANG, HANG_WRITES)) { hold(req, d); return; }
    if (d && hit(d, BAD_FLUSH, BAD_WRITES)) { fuse_reply_err(req, EIO); return; }
    if (d) note(FLUSH, d - disks, NULL, 0, 0);
    fuse_reply_err(req, 0);
}
/* Without this the loop device offers discards, which would have to be recorded too. */
static void do_fallocate(fuse_req_t req, fuse_ino_t ino, int mode, off_t at, off_t len, struct fuse_file_info *fi) {
    (void)ino; (void)mode; (void)at; (void)len; (void)fi;
    fuse_reply_err(req, EOPNOTSUPP);
}
/* With the usual 12 open requests at a time, the ones that hang on one disk would stop all the others too. */
static void do_init(void *u, struct fuse_conn_info *c) { (void)u; c->max_write = 1 << 20; c->max_background = 4096; c->congestion_threshold = 4096; }

static const struct fuse_lowlevel_ops ops = {
    .init = do_init, .lookup = do_lookup, .getattr = do_getattr, .setattr = do_setattr, .open = do_open, .read = do_read,
    .write = do_write, .fsync = do_fsync, .fallocate = do_fallocate,
};

int main(int argc, char **argv) {
    if (argc != 5) { fprintf(stderr, "baddisk MOUNTPOINT FOLDER COUNT RECORD\n"); return 2; }
    char path[4096];
    count = atoi(argv[3]);
    if (count < 1 || count > MOST) return 2;
    for (int i = 0; i < count; i++) {
        struct stat st;
        snprintf(path, sizeof path, "%s/disk%d", argv[2], i);
        disks[i].fd = open(path, O_RDWR);
        if (disks[i].fd < 0 || fstat(disks[i].fd, &st)) { perror(path); return 1; }
        disks[i].size = st.st_size;
    }
    snprintf(path, sizeof path, "%s/log", argv[2]);
    if (atoi(argv[4])) log_fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    snprintf(path, sizeof path, "%s/seq", argv[2]);
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
    if (fd < 0 || ftruncate(fd, 8)) { perror(path); return 1; }
    seq = mmap(NULL, 8, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);

    char *args[] = { argv[0], "-o", "fsname=baddisk,allow_other", NULL };
    struct fuse_args a = FUSE_ARGS_INIT(3, args);
    struct fuse_session *s = fuse_session_new(&a, &ops, sizeof ops, NULL);
    if (!s || fuse_set_signal_handlers(s) || fuse_session_mount(s, argv[1])) return 1;
    printf("ready\n");
    fflush(stdout);
    fuse_session_loop(s);
    fuse_session_unmount(s);
    return 0;
}
