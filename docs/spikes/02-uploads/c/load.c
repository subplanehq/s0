// Spike 2: load generator and checker for the upload servers. Disposable.
// load PORT SERVER_PID MODE ...
//   load PORT PID bench CONNS OBJ_MIB SECONDS
//   load PORT PID soak SLOW FAST SECONDS KEEP_EVERY [ABORT_PCT]
//   load PORT PID one OBJ_BYTES KEEP            (one upload, e.g. 5 GiB)
// Object bytes come from a 256 MiB random pattern P: byte j of template t is P[(off_t + j) % |P|].
// Expected CRC64NVME, CRC32 and MD5 of every template are computed before the load starts, and
// every reply's digests are compared with them. Kept objects are read back by a checker thread
// that drops 4 random shards of 12 per stripe, rebuilds them with ISA-L, compares the CRC64 of the
// rebuilt data, and re-encodes the parity and compares it with the stored parity.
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
#include <time.h>
#include <unistd.h>
#define MB 1048576L
#define SH (MB / 8)
#define PLEN (256 * MB + 4099)
typedef unsigned char u8;
static u8 *P; static int port, spid;
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static uint64_t rng = 0x9e3779b97f4a7c15; static uint64_t rnd(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return rng; }
typedef struct { long off, len; uint64_t c64; uint32_t c32; char md5[33]; } Tmpl;
static Tmpl T[64]; static int nt;
static void *digest(void *a) { Tmpl *t = a; uint64_t c64 = 0; uint32_t c32 = 0; MD5_CTX m; MD5_Init(&m);
  long pos = t->off % PLEN, left = t->len; while (left) { long n = PLEN - pos; if (n > left) n = left; if (n > 64 * MB) n = 64 * MB;
    c64 = crc64_rocksoft_refl(c64, P + pos, n); c32 = crc32_gzip_refl(c32, P + pos, n); MD5_Update(&m, P + pos, n); pos = (pos + n) % PLEN; left -= n; }
  u8 h[16]; MD5_Final(h, &m); for (int i = 0; i < 16; i++) sprintf(t->md5 + 2 * i, "%02x", h[i]); t->c64 = c64; t->c32 = c32; return 0; }
static int add_tmpl(long len) { T[nt].off = (rnd() % (PLEN / 4096)) * 4096 + nt * 7; T[nt].len = len; return nt++; }
static void digest_all(void) { pthread_t th[64]; for (int i = 0; i < nt; i++) pthread_create(th + i, 0, digest, T + i); for (int i = 0; i < nt; i++) pthread_join(th[i], 0); }
// ---- checker ----
static u8 encm[96]; static u8 enct[32 * 8 * 4];
typedef struct Job { char name[64]; int t; struct Job *next; } Job;
static Job *jobs; static pthread_mutex_t jm = PTHREAD_MUTEX_INITIALIZER; static long chk_ok, chk_bad, chk_pending; static const char *sdir;
static int check_file(const char *path, Tmpl *t) {
  int fd = open(path, O_RDONLY); if (fd < 0) return -1;
  u8 *st = aligned_alloc(4096, 12 * SH), *rec = aligned_alloc(4096, 8 * SH), *par = aligned_alloc(4096, 4 * SH);
  long nstripes = (t->len + MB - 1) / MB; uint64_t c64 = 0; int bad = 0;
  for (long s = 0; s < nstripes && !bad; s++) {
    if (pread(fd, st, 12 * SH, s * 12 * SH) != 12 * SH) { bad = 1; break; }
    int lost[12] = {0}, nl = 0; while (nl < 4) { int k = rnd() % 12; if (!lost[k]) lost[k] = 1, nl++; }
    u8 b[64], inv[64], dm[32 * 8], *src[8], *dst[8]; int r = 0, nd = 0, miss[8];
    for (int i = 0; i < 12 && r < 8; i++) if (!lost[i]) { memcpy(b + 8 * r, encm + 8 * i, 8); src[r++] = st + i * SH; }
    if (gf_invert_matrix(b, inv, 8)) { bad = 1; break; }
    for (int i = 0; i < 8; i++) if (lost[i]) { memcpy(dm + 8 * nd, inv + 8 * i, 8); miss[nd] = i; dst[nd++] = rec + i * SH; }
    for (int i = 0; i < 8; i++) if (!lost[i]) memcpy(rec + i * SH, st + i * SH, SH);
    if (nd) { u8 g[32 * 8 * 8]; ec_init_tables(8, nd, dm, g); ec_encode_data(SH, 8, nd, g, src, dst); }
    (void)miss;
    long n = t->len - s * MB; if (n > MB) n = MB; c64 = crc64_rocksoft_refl(c64, rec, n);
    u8 *dv[8], *pv[4]; for (int i = 0; i < 8; i++) dv[i] = rec + i * SH; for (int i = 0; i < 4; i++) pv[i] = par + i * SH;
    ec_encode_data(SH, 8, 4, enct, dv, pv); if (memcmp(par, st + 8 * SH, 4 * SH)) bad = 2; }
  close(fd); free(st); free(rec); free(par);
  if (!bad && c64 != t->c64) bad = 3;
  return bad; }
static void *checker(void *a) { (void)a; for (;;) { pthread_mutex_lock(&jm); Job *j = jobs; if (j) jobs = j->next; pthread_mutex_unlock(&jm);
    if (!j) { usleep(100000); continue; }
    char path[256]; snprintf(path, sizeof path, "%s/%s", sdir, j->name); int r = check_file(path, T + j->t);
    if (r) { __atomic_add_fetch(&chk_bad, 1, __ATOMIC_RELAXED); fprintf(stderr, "CHECK FAIL %s reason %d\n", j->name, r); } else __atomic_add_fetch(&chk_ok, 1, __ATOMIC_RELAXED);
    unlink(path); __atomic_sub_fetch(&chk_pending, 1, __ATOMIC_RELAXED); free(j); } }
// ---- connections ----
typedef struct { int fd, st; int slow; long rate; double allow, last; int t; long sent, total, abort_at; int keep; char name[64]; char rb[1024]; int rn; char head[512]; int hn, hs; int blocked; double t0; } Conn;
enum { IDLE, SEND, WAIT };
static Conn *C; static int nc; static long done_ok, done_bad, aborts, errs, bytes; static int keep_every, abort_pct; static long seq;
static int *slow_t, nslow_t, *fast_t, nfast_t; static int ep;
static void start(Conn *c) {
  int fd = socket(AF_INET, SOCK_STREAM, 0), one = 1; setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, 4);
  struct sockaddr_in s = {AF_INET, htons(port), {htonl(INADDR_LOOPBACK)}};
  if (connect(fd, (void *)&s, sizeof s)) { perror("connect"); exit(1); }
  fcntl(fd, F_SETFL, O_NONBLOCK); c->fd = fd; c->st = IDLE; struct epoll_event e = {EPOLLIN | EPOLLOUT | EPOLLET, {.ptr = c}}; epoll_ctl(ep, EPOLL_CTL_ADD, fd, &e); }
static void next_obj(Conn *c) {
  c->t = c->slow ? slow_t[rnd() % nslow_t] : fast_t[rnd() % nfast_t]; c->total = T[c->t].len; c->sent = 0;
  static long kc; c->keep = keep_every && (++kc % keep_every == 0);
  c->abort_at = c->slow && abort_pct && (long)(rnd() % 100) < abort_pct ? (long)(rnd() % c->total) : -1;
  snprintf(c->name, sizeof c->name, "o%ld_%d", __atomic_add_fetch(&seq, 1, __ATOMIC_RELAXED), (int)(c - C));
  c->hn = snprintf(c->head, sizeof c->head, "PUT /%s HTTP/1.1\r\nHost: s0\r\nContent-Length: %ld\r\n%s\r\n", c->name, c->total, c->keep ? "x-keep: 1\r\n" : "");
  c->hs = 0; c->st = SEND; c->rn = 0; c->t0 = now(); }
static void reconnect(Conn *c) { epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, 0); close(c->fd); start(c); next_obj(c); }
static void pump(Conn *c, double t) {
  if (c->st != SEND || c->blocked) return;
  if (c->slow) { c->allow += (t - c->last) * c->rate; if (c->allow > c->rate) c->allow = c->rate; } c->last = t;
  while (c->hs < c->hn) { ssize_t w = send(c->fd, c->head + c->hs, c->hn - c->hs, MSG_NOSIGNAL); if (w < 0) { if (errno == EAGAIN) { c->blocked = 1; return; } errs++; reconnect(c); return; } c->hs += w; }
  for (int rounds = 0; c->sent < c->total && rounds < 16; rounds++) {
    long n = c->total - c->sent; if (c->slow) { if (c->allow < 1) return; if (n > (long)c->allow) n = (long)c->allow; }
    if (c->abort_at >= 0 && c->sent + n > c->abort_at) n = c->abort_at - c->sent;
    if (n == 0 && c->abort_at >= 0) { aborts++; reconnect(c); return; }
    long pos = (T[c->t].off + c->sent) % PLEN; if (n > PLEN - pos) n = PLEN - pos; if (n > 4 * MB) n = 4 * MB;
    ssize_t w = send(c->fd, P + pos, n, MSG_NOSIGNAL);
    if (w < 0) { if (errno == EAGAIN) { c->blocked = 1; return; } errs++; fprintf(stderr, "send error %s on %s\n", strerror(errno), c->name); reconnect(c); return; }
    c->sent += w; bytes += w; if (c->slow) c->allow -= w; }
  if (c->sent == c->total) c->st = WAIT; }
static void on_reply(Conn *c) {
  for (;;) { ssize_t r = recv(c->fd, c->rb + c->rn, sizeof c->rb - 1 - c->rn, 0);
    if (r == 0 || (r < 0 && errno != EAGAIN)) { if (c->st != IDLE) { errs++; fprintf(stderr, "server closed %s (state %d, sent %ld/%ld)\n", c->name, c->st, c->sent, c->total); } reconnect(c); return; }
    if (r < 0) return; c->rn += r; c->rb[c->rn] = 0; char *e = strstr(c->rb, "\r\n\r\n"); if (!e) continue;
    Tmpl *t = T + c->t; char *a = strstr(c->rb, "x-crc64: "), *b = strstr(c->rb, "x-crc32: "), *m = strstr(c->rb, "x-md5: ");
    int ok = !memcmp(c->rb, "HTTP/1.1 200", 12) && a && b && m && strtoull(a + 9, 0, 16) == t->c64 && strtoul(b + 9, 0, 16) == t->c32 && !memcmp(m + 7, t->md5, 32);
    if (ok) { done_ok++; if (c->keep) { Job *j = calloc(1, sizeof *j); strcpy(j->name, c->name); j->t = c->t; __atomic_add_fetch(&chk_pending, 1, __ATOMIC_RELAXED); pthread_mutex_lock(&jm); j->next = jobs; jobs = j; pthread_mutex_unlock(&jm); } }
    else { done_bad++; fprintf(stderr, "BAD DIGEST %s tmpl %d: %.200s\n", c->name, c->t, c->rb); }
    next_obj(c); return; } }
static long rss_kb(void) { char p[64], l[256]; snprintf(p, sizeof p, "/proc/%d/status", spid); FILE *f = fopen(p, "r"); long v = -1; if (!f) return -1; while (fgets(l, sizeof l, f)) if (!strncmp(l, "VmRSS:", 6)) v = atol(l + 6); fclose(f); return v; }
static double cpu_s(void) { char p[64]; snprintf(p, sizeof p, "/proc/%d/stat", spid); FILE *f = fopen(p, "r"); if (!f) return -1; unsigned long u = 0, s = 0; char buf[1024]; if (!fgets(buf, sizeof buf, f)) { fclose(f); return -1; } fclose(f); char *q = strrchr(buf, ')'); sscanf(q + 2, "%*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %lu %lu", &u, &s); return (u + s) / (double)sysconf(_SC_CLK_TCK); }
int main(int ac, char **av) {
  if (ac < 4) return fprintf(stderr, "see header\n"), 2;
  port = atoi(av[1]); spid = atoi(av[2]); const char *mode = av[3]; sdir = getenv("S0_DIR") ? getenv("S0_DIR") : "/home/user/s0data";
  setvbuf(stdout, 0, _IOLBF, 0);
  P = aligned_alloc(4096, PLEN + 4096); uint64_t s = 88172645463325252ull; for (long i = 0; i < PLEN; i += 8) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; memcpy(P + i, &s, 8); }
  gf_gen_cauchy1_matrix(encm, 12, 8); ec_init_tables(8, 4, encm + 64, enct);
  int nslow = 0, nfast = 0; double dur = 0; long ratelo = 16384, ratehi = 262144;
  slow_t = calloc(64, sizeof(int)); fast_t = calloc(64, sizeof(int));
  if (!strcmp(mode, "bench")) { keep_every = getenv("KEEP") ? atoi(getenv("KEEP")) : 0; nfast = atoi(av[4]); long obj = atol(av[5]) * MB; dur = atof(av[6]); for (int i = 0; i < 4; i++) fast_t[nfast_t++] = add_tmpl(obj - i * 4097); }
  else if (!strcmp(mode, "soak")) { nslow = atoi(av[4]); nfast = atoi(av[5]); dur = atof(av[6]); keep_every = atoi(av[7]); abort_pct = ac > 8 ? atoi(av[8]) : 5;
    long smin = getenv("SLOW_MIB_MIN") ? atol(getenv("SLOW_MIB_MIN")) : 16, sstep = getenv("SLOW_MIB_STEP") ? atol(getenv("SLOW_MIB_STEP")) : 3;
    for (int i = 0; i < 16; i++) slow_t[nslow_t++] = add_tmpl((smin + sstep * i) * MB + i * 1237);
    fast_t[nfast_t++] = add_tmpl(5368709120L); fast_t[nfast_t++] = add_tmpl(512 * MB + 1); fast_t[nfast_t++] = add_tmpl(1024 * MB - 3); }
  else if (!strcmp(mode, "one")) { nfast = 1; dur = 1e9; keep_every = atoi(av[5]); fast_t[nfast_t++] = add_tmpl(atol(av[4])); }
  double td = now(); digest_all(); fprintf(stderr, "digests for %d templates in %.1f s\n", nt, now() - td);
  pthread_t ck; pthread_create(&ck, 0, checker, 0);
  ep = epoll_create1(0); nc = nslow + nfast; C = calloc(nc, sizeof *C);
  for (int i = 0; i < nc; i++) { Conn *c = C + i; c->slow = i < nslow; c->rate = c->slow ? ratelo + (ratehi - ratelo) * (long)i / (nslow > 1 ? nslow - 1 : 1) : 0; c->last = now(); start(c); next_obj(c); }
  double t0 = now(), tl = t0, cpu0 = cpu_s(); long b0 = 0, rss_max = 0; struct epoll_event evs[512]; long ok_mark = 0;
  printf("# mode %s slow %d fast %d dur %.0f\n# t_s MBps total_GB ok bad aborts errs chk_ok chk_bad chk_pend rss_MiB server_cores\n", mode, nslow, nfast, dur);
  for (;;) {
    double t = now(); int n = epoll_wait(ep, evs, 512, nslow ? 5 : 1);
    for (int i = 0; i < n; i++) { Conn *c = evs[i].data.ptr; if (evs[i].events & EPOLLOUT) c->blocked = 0; if (evs[i].events & (EPOLLIN | EPOLLERR | EPOLLHUP)) on_reply(c); }
    t = now(); for (int i = 0; i < nc; i++) pump(C + i, t);
    if (t - tl >= 10 || t - t0 >= dur || (!strcmp(mode, "one") && done_ok + done_bad > 0)) { long r = rss_kb(); if (r > rss_max) rss_max = r; double cp = cpu_s();
      printf("%.0f %.0f %.2f %ld %ld %ld %ld %ld %ld %ld %.0f %.2f\n", t - t0, (bytes - b0) / 1e6 / (t - tl), bytes / 1e9, done_ok, done_bad, aborts, errs, chk_ok, chk_bad, chk_pending, r / 1024.0, (cp - cpu0) / (t - tl));
      cpu0 = cp; b0 = bytes; tl = t; ok_mark = done_ok;
      if (r < 0) { printf("SERVER GONE\n"); return 3; }
      if (t - t0 >= dur || (!strcmp(mode, "one") && done_ok + done_bad > 0)) break; } }
  (void)ok_mark;
  double tw = now(); while (chk_pending > 0 && now() - tw < 600) usleep(200000);
  printf("# end ok %ld bad %ld aborts %ld errs %ld chk_ok %ld chk_bad %ld peak_rss_MiB %.0f avg_MBps %.0f\n", done_ok, done_bad, aborts, errs, chk_ok, chk_bad, rss_max / 1024.0, bytes / 1e6 / (now() - t0 - (now() - tw)));
  return done_bad || chk_bad ? 1 : 0; }
