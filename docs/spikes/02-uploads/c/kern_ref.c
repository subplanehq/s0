// Spike 2: C reference kernels, one core, 256 MiB input fed in 1 MiB steps. Disposable.
// gcc -O3 -march=native kern_ref.c -lisal -lcrypto -o kern_ref ; taskset -c 2 ./kern_ref
#include <immintrin.h>
#include <isa-l.h>
#include <openssl/evp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define MB 1048576ull
#define TOTAL (256 * MB)
typedef unsigned char u8;
static uint64_t now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
static unsigned gm(unsigned a, unsigned b) { unsigned r = 0; while (b) { if (b & 1) r ^= a; a <<= 1; if (a & 256) a ^= 285; b >>= 1; } return r; }
static unsigned gi(unsigned a) { unsigned r = 1; for (int i = 0; i < 254; i++) r = gm(r, a); return r; }
// Same nibble-table AVX2 algorithm as the Blood kernel (diagnostic only).
static u8 T[4 * 8 * 64] __attribute__((aligned(64)));
static void tabs(int k, int m) { for (int p = 0; p < m; p++) for (int d = 0; d < k; d++) { unsigned c = gi((p + k) ^ d); u8 *t = T + (p * k + d) * 64; for (int i = 0; i < 32; i++) t[i] = gm(c, i & 15), t[32 + i] = gm(c, (i & 15) << 4); } }
static __attribute__((noinline)) void enc_hand(const u8 *D, u8 *P, int k, int m, size_t sh) {
  __m256i mk = _mm256_set1_epi8(15);
  for (size_t b = 0; b < sh; b += 4096) for (int p = 0; p < m; p++) for (size_t i = b; i < b + 4096; i += 64) {
    __m256i a0 = _mm256_setzero_si256(), a1 = a0;
    for (int d = 0; d < k; d++) { const u8 *t = T + (p * k + d) * 64; __m256i lo = _mm256_load_si256((void *)t), hi = _mm256_load_si256((void *)(t + 32));
      __m256i x = _mm256_loadu_si256((void *)(D + d * sh + i)), y = _mm256_loadu_si256((void *)(D + d * sh + i + 32));
      a0 ^= _mm256_shuffle_epi8(lo, x & mk) ^ _mm256_shuffle_epi8(hi, _mm256_srli_epi16(x, 4) & mk);
      a1 ^= _mm256_shuffle_epi8(lo, y & mk) ^ _mm256_shuffle_epi8(hi, _mm256_srli_epi16(y, 4) & mk); }
    _mm256_storeu_si256((void *)(P + p * sh + i), a0); _mm256_storeu_si256((void *)(P + p * sh + i + 32), a1); } }
// Hand pclmul CRC64NVME (from docs/research/bench/c/cpu_ref.c), diagnostic only.
static uint64_t CT[256];
static void ci(void) { for (uint64_t n = 0; n < 256; n++) { uint64_t c = n; for (int i = 0; i < 8; i++) c = c & 1 ? (c >> 1) ^ 0x9a6c9329ac4bc9b5ull : c >> 1; CT[n] = c; } }
static inline __m128i F(__m128i x, __m128i k) { return _mm_clmulepi64_si128(x, k, 0x00) ^ _mm_clmulepi64_si128(x, k, 0x11); }
static uint64_t crc64_hand(uint64_t crc, const u8 *d, size_t n) {
  uint64_t c = ~crc; size_t i = 0;
  if (n >= 128) { __m128i s[4]; for (int j = 0; j < 4; j++) s[j] = _mm_loadu_si128((void *)(d + 16 * j)); s[0] ^= _mm_cvtsi64_si128(c);
    __m128i k = _mm_set_epi64x(0x62242240ace5045a, 0x0c32cdb31e18a84a), k1 = _mm_set_epi64x(0x21e9761e252621ac, 0xeadc41fd2ba3d420);
    for (i = 64; n - i >= 64; i += 64) for (int j = 0; j < 4; j++) s[j] = F(s[j], k) ^ _mm_loadu_si128((void *)(d + i + 16 * j));
    for (int j = 1; j < 4; j++) s[j] ^= F(s[j - 1], k1);
    u8 b[16]; _mm_storeu_si128((void *)b, s[3]); c = 0; for (int j = 0; j < 16; j++) c = CT[(c ^ b[j]) & 255] ^ (c >> 8); }
  for (; i < n; i++) c = CT[(c ^ d[i]) & 255] ^ (c >> 8);
  return ~c; }
static int cmpu(const void *a, const void *b) { uint64_t x = *(uint64_t *)a, y = *(uint64_t *)b; return x < y ? -1 : x > y; }
int main(void) {
  ci();
  u8 *D = aligned_alloc(4096, TOTAL), *P = aligned_alloc(4096, 4 * MB / 8);
  uint64_t s = 88172645463325252ull;
  for (size_t i = 0; i < TOTAL; i++) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; D[i] = s; }
  if (crc64_rocksoft_refl(0, (u8 *)"123456789", 9) != 0xae8b14860a799888ull) return puts("isal crc64 check value wrong"), 1;
  if (crc32_gzip_refl(0, (u8 *)"123456789", 9) != 0xcbf43926u) return puts("isal crc32 check value wrong"), 1;
  u8 a[12 * 8], tb[32 * 8 * 4]; gf_gen_cauchy1_matrix(a, 12, 8); ec_init_tables(8, 4, a + 64, tb);
  for (int p = 0; p < 4; p++) for (int d = 0; d < 8; d++) if (a[64 + p * 8 + d] != gi((p + 8) ^ d)) return puts("matrix differs"), 1;
  tabs(8, 4);
  enum { NS = 7 }; const char *nm[NS] = {"crc64nvme", "crc32", "md5", "ec8+4", "crc64nvme-hand", "ec8+4-hand", "memcpy"};
  uint64_t r[NS][5]; uint64_t chk[NS] = {0};
  u8 *C = aligned_alloc(4096, MB);
  for (int run = 0; run < 5; run++) {
    uint64_t t0, q; uint32_t c32; u8 h[16]; unsigned hl;
    t0 = now(); q = 0; for (size_t o = 0; o < TOTAL; o += MB) q = crc64_rocksoft_refl(q, D + o, MB); r[0][run] = now() - t0; chk[0] = q;
    t0 = now(); c32 = 0; for (size_t o = 0; o < TOTAL; o += MB) c32 = crc32_gzip_refl(c32, D + o, MB); r[1][run] = now() - t0; chk[1] = c32;
    t0 = now(); EVP_MD_CTX *m = EVP_MD_CTX_new(); EVP_DigestInit_ex(m, EVP_md5(), 0); for (size_t o = 0; o < TOTAL; o += MB) EVP_DigestUpdate(m, D + o, MB); EVP_DigestFinal_ex(m, h, &hl); EVP_MD_CTX_free(m); r[2][run] = now() - t0; memcpy(&chk[2], h, 8);
    t0 = now(); c32 = 0; for (size_t o = 0; o < TOTAL; o += MB) { u8 *dv[8], *pv[4]; for (int i = 0; i < 8; i++) dv[i] = D + o + i * MB / 8; for (int i = 0; i < 4; i++) pv[i] = P + i * MB / 8; ec_encode_data(MB / 8, 8, 4, tb, dv, pv); c32 = crc32_gzip_refl(c32, P, MB / 2); } r[3][run] = now() - t0; chk[3] = c32;
    t0 = now(); q = 0; for (size_t o = 0; o < TOTAL; o += MB) q = crc64_hand(q, D + o, MB); r[4][run] = now() - t0; chk[4] = q;
    t0 = now(); c32 = 0; for (size_t o = 0; o < TOTAL; o += MB) { enc_hand(D + o, P, 8, 4, MB / 8); c32 = crc32_gzip_refl(c32, P, MB / 2); } r[5][run] = now() - t0; chk[5] = c32;
    t0 = now(); for (size_t o = 0; o < TOTAL; o += MB) { memcpy(C, D + o, MB); __asm__ volatile("" ::"r"(C) : "memory"); } r[6][run] = now() - t0;
  }
  // ec rows include a crc32 of the parity (also done on the Blood side) so the check is identical.
  for (int i = 0; i < NS; i++) { qsort(r[i], 5, 8, cmpu); printf("c %-15s %6llu MB/s  min %6llu max %6llu  chk %016llx\n", nm[i], (unsigned long long)(TOTAL * 1000 / r[i][2]), (unsigned long long)(TOTAL * 1000 / r[i][4]), (unsigned long long)(TOTAL * 1000 / r[i][0]), (unsigned long long)chk[i]); }
  return 0;
}
