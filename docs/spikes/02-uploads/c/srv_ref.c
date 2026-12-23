// Spike 2: C reference upload server. Disposable.
// srv_ref PORT REACTORS DIR
// R reactor threads, each with its own epoll and SO_REUSEPORT listener. Own HTTP/1.1 framing
// (PUT with Content-Length, keep-alive). Per stripe of 1 MiB: CRC64NVME, CRC32, MD5 over the
// received bytes, 8+4 encode, pwrite of 12 x 128 KiB to one file per object, fdatasync every
// 256 stripes and before the reply. Reply headers carry the three digests.
// Header "x-keep: 1" keeps the file for the checker, otherwise it is unlinked after the sync.
// S0_FAULT=flip|parity|lose|rx plants a fault in 1 of every 97 stripes (harness self-test).
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <isa-l.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <openssl/md5.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#define MB 1048576
#define SH (MB / 8)
#define SYNC_EVERY 256
typedef unsigned char u8;
static int port, nreact; static const char *dir; static u8 tbl[32 * 8 * 4]; static int fault, nodisk; static long stripes_seen;
typedef struct { int fd, file, phase, keep; char head[8192]; int hn; long len, got; u8 *buf; int fill; long stripe; uint64_t c64; uint32_t c32; MD5_CTX md5; char path[256]; } Conn;
static void reset(Conn *c) { c->phase = 0; c->hn = 0; c->file = -1; free(c->buf); c->buf = 0; c->fill = 0; c->stripe = 0; }
static void drop(Conn *c) { if (c->file >= 0) { close(c->file); unlink(c->path); } free(c->buf); close(c->fd); free(c); }
static int flush_stripe(Conn *c, u8 *par) {
  int n = c->fill;
  if (fault == 4 && __atomic_load_n(&stripes_seen, __ATOMIC_RELAXED) % 97 == 96) c->buf[0] ^= 1; // received byte corrupted before hashing
  c->c64 = crc64_rocksoft_refl(c->c64, c->buf, n); c->c32 = crc32_gzip_refl(c->c32, c->buf, n); MD5_Update(&c->md5, c->buf, n);
  if (n < MB) memset(c->buf + n, 0, MB - n);
  u8 *dv[8], *pv[4]; for (int i = 0; i < 8; i++) dv[i] = c->buf + i * SH; for (int i = 0; i < 4; i++) pv[i] = par + i * SH;
  ec_encode_data(SH, 8, 4, tbl, dv, pv);
  long k = __atomic_add_fetch(&stripes_seen, 1, __ATOMIC_RELAXED); int planted = fault && k % 97 == 0;
  if (planted && fault == 1) c->buf[k % MB] ^= 1;      // stored data differs from what was hashed
  if (planted && fault == 2) par[k % (4 * SH)] ^= 1;   // parity wrong, data right
  off_t at = (off_t)c->stripe * (MB + 4 * SH);
  if (!nodisk && !(planted && fault == 3)) { if (pwrite(c->file, c->buf, MB, at) != MB || pwrite(c->file, par, 4 * SH, at + MB) != 4 * SH) return -1; }
  c->stripe++; c->fill = 0;
  if (!nodisk && c->stripe % SYNC_EVERY == 0 && fdatasync(c->file)) return -1;
  return 0; }
static int finish(Conn *c) {
  if (!nodisk && fdatasync(c->file)) return -1;
  close(c->file); c->file = -1; if (!c->keep) unlink(c->path);
  u8 h[16]; MD5_Final(h, &c->md5); char o[256], hx[33]; for (int i = 0; i < 16; i++) sprintf(hx + 2 * i, "%02x", h[i]);
  int m = snprintf(o, sizeof o, "HTTP/1.1 200 OK\r\nx-crc64: %016llx\r\nx-crc32: %08x\r\nx-md5: %s\r\nContent-Length: 0\r\n\r\n", (unsigned long long)c->c64, c->c32, hx);
  if (send(c->fd, o, m, MSG_NOSIGNAL) != m) return -1;
  free(c->buf); c->buf = 0; c->phase = 0; c->hn = 0; return 0; }
static int begin(Conn *c, char *e) {
  // e points after "\r\n\r\n"; head is c->head[0..e)
  char *h = c->head; if (memcmp(h, "PUT /", 5)) return -1;
  char *sp = strchr(h + 5, ' '); if (!sp || sp - (h + 5) > 100) return -1;
  char name[128]; memcpy(name, h + 5, sp - (h + 5)); name[sp - (h + 5)] = 0;
  for (char *p = name; *p; p++) if (*p == '/' || *p == '.') *p = '_';
  char *cl = strcasestr(h, "\r\ncontent-length:"); if (!cl || cl > e) return -1; c->len = atol(cl + 17);
  c->keep = strcasestr(h, "\r\nx-keep: 1") && strcasestr(h, "\r\nx-keep: 1") < e;
  snprintf(c->path, sizeof c->path, "%s/%s", dir, name);
  c->file = open(c->path, O_RDWR | O_CREAT | O_TRUNC, 0644); if (c->file < 0) return -1;
  c->buf = aligned_alloc(4096, MB); c->fill = 0; c->got = 0; c->stripe = 0; c->c64 = 0; c->c32 = 0; MD5_Init(&c->md5);
  int extra = c->hn - (e - c->head); if (extra > c->len) return -1;
  memcpy(c->buf, e, extra); c->fill = extra; c->got = extra; c->phase = 1; c->hn = 0;
  return 0; }
// returns -1 to drop
static int on_read(Conn *c, u8 *par) {
  for (;;) {
    if (c->phase == 0) {
      ssize_t r = recv(c->fd, c->head + c->hn, sizeof c->head - c->hn, 0);
      if (r == 0) return -1; if (r < 0) return errno == EAGAIN ? 0 : -1;
      c->hn += r; char *e = memmem(c->head, c->hn, "\r\n\r\n", 4);
      if (!e) { if (c->hn == sizeof c->head) return -1; continue; }
      if (begin(c, e + 4)) return -1;
      if (c->fill == MB && flush_stripe(c, par)) return -1;
      if (c->got == c->len) { if (c->fill && flush_stripe(c, par)) return -1; if (finish(c)) return -1; }
      continue; }
    long want = c->len - c->got; if (want > MB - c->fill) want = MB - c->fill;
    ssize_t r = recv(c->fd, c->buf + c->fill, want, 0);
    if (r == 0) return -1; if (r < 0) return errno == EAGAIN ? 0 : -1;
    c->fill += r; c->got += r;
    if (c->fill == MB && flush_stripe(c, par)) return -1;
    if (c->got == c->len) { if (c->fill && flush_stripe(c, par)) return -1; if (finish(c)) return -1; } } }
static void *reactor(void *a) {
  (void)a; int one = 1; int ls = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0);
  setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, 4); setsockopt(ls, SOL_SOCKET, SO_REUSEPORT, &one, 4);
  struct sockaddr_in s = {AF_INET, htons(port), {htonl(INADDR_LOOPBACK)}};
  if (bind(ls, (void *)&s, sizeof s) || listen(ls, 4096)) { perror("bind"); exit(1); }
  int ep = epoll_create1(0); struct epoll_event ev = {EPOLLIN, {.ptr = 0}}; epoll_ctl(ep, EPOLL_CTL_ADD, ls, &ev);
  u8 *par = aligned_alloc(4096, 4 * SH); struct epoll_event evs[256];
  for (;;) { int n = epoll_wait(ep, evs, 256, -1);
    for (int i = 0; i < n; i++) { Conn *c = evs[i].data.ptr;
      if (!c) { for (;;) { int fd = accept4(ls, 0, 0, SOCK_NONBLOCK); if (fd < 0) break; setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, 4);
          c = calloc(1, sizeof *c); c->fd = fd; reset(c); struct epoll_event e2 = {EPOLLIN | EPOLLRDHUP, {.ptr = c}}; epoll_ctl(ep, EPOLL_CTL_ADD, fd, &e2); } continue; }
      if (on_read(c, par)) { epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, 0); drop(c); } } } }
int main(int ac, char **av) {
  if (ac < 4) return fprintf(stderr, "usage: srv_ref PORT REACTORS DIR\n"), 2;
  port = atoi(av[1]); nreact = atoi(av[2]); dir = av[3]; char *f = getenv("S0_FAULT"); nodisk = getenv("S0_NODISK") != 0;
  fault = !f ? 0 : !strcmp(f, "flip") ? 1 : !strcmp(f, "parity") ? 2 : !strcmp(f, "lose") ? 3 : !strcmp(f, "rx") ? 4 : 0;
  u8 a[96]; gf_gen_cauchy1_matrix(a, 12, 8); ec_init_tables(8, 4, a + 64, tbl);
  pthread_t t; for (int i = 0; i < nreact; i++) pthread_create(&t, 0, reactor, 0);
  pause(); }
