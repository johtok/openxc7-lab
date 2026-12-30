#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE 0x40000000UL
#define GP0_SIZE 0x1000UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)
#define EXPECT_ID 0xEBA200D7U
#define N_IN 784
#define N_OUT 10
#define SMP_BYTES 792
#define HDR_BYTES 256U
#define TILE_BYTES 12800U   /* 256 B shared exp header + 12,544 B INT8 mantissas = 1.02 B/param! */
#define X_OFF 0x080000U

static inline double now_ms(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec * 1e-6;
}

static uint32_t run_chunk(volatile uint32_t *gp0, uint32_t x_phys, uint32_t n_smp, int train_en,
                          uint32_t *out_cyc, uint32_t *out_st, uint32_t *out_tr, uint32_t *out_tw) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = n_smp;
    gp0[0x0C / 4] = (train_en ? 2U : 0U) | 1U;
    uint32_t st = 0;
    for (int spin = 0; spin < 200000000; spin++) { st = gp0[0x10 / 4]; if (st & 2) break; }
    *out_st = st; *out_cyc = gp0[0x14 / 4]; *out_tr = gp0[0x30 / 4]; *out_tw = gp0[0x34 / 4];
    return gp0[0x18 / 4];
}

static void pack_samples(uint8_t *dst, const uint8_t *x, const uint8_t *y, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) {
        uint8_t *p = dst + (size_t)i * SMP_BYTES;
        memcpy(p, x + (size_t)i * N_IN, N_IN);
        memset(p + N_IN, 0, 8);
        p[N_IN] = y[i];
    }
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.bin> [fclk_mhz] [epochs] [batch_sz]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 80.0;
    int epochs = (argc >= 4) ? atoi(argv[3]) : 5;
    uint32_t batch_sz = (argc >= 5) ? (uint32_t)atoi(argv[4]) : 32U;
    if (batch_sz < 1 || batch_sz > 32) batch_sz = 32;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    char magic[8]; uint32_t hdr[3];
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "EBAZDDRT", 8) != 0 || fread(hdr, 4, 3, f) != 3) {
        fprintf(stderr, "bad header\n"); return 1;
    }
    uint32_t n_hid = hdr[0], n_tr = hdr[1], n_te = hdr[2], n_grp = n_hid / 16;
    size_t w1_elems = (size_t)n_hid * N_IN, w2_elems = (size_t)N_OUT * n_hid;
    int16_t *w1_q16 = malloc(w1_elems * 2), *w2 = malloc(w2_elems * 2);
    uint8_t *x_tr = malloc((size_t)n_tr * N_IN), *y_tr = malloc(n_tr);
    uint8_t *x_te = malloc((size_t)n_te * N_IN), *y_te = malloc(n_te);
    if (!w1_q16 || !w2 || !x_tr || !y_tr || !x_te || !y_te ||
        fread(w1_q16, 2, w1_elems, f) != w1_elems ||
        fread(w2, 2, w2_elems, f) != w2_elems ||
        fread(x_tr, 1, (size_t)n_tr * N_IN, f) != (size_t)n_tr * N_IN ||
        fread(y_tr, 1, n_tr, f) != n_tr ||
        fread(x_te, 1, (size_t)n_te * N_IN, f) != (size_t)n_te * N_IN ||
        fread(y_te, 1, n_te, f) != n_te) { fprintf(stderr, "short read\n"); return 1; }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    int dfd = open("/dev/fpga_dma_big", O_RDWR | O_SYNC);
    uint64_t phys64 = 0, sz64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz64) < 0) { perror("ioctl"); return 1; }
    uint32_t dma_phys = (uint32_t)phys64;
    uint8_t *dma = mmap(NULL, (size_t)sz64, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);

    /* Pack W1 as BFP8 (group=32): 256B shared exponent header + 12,544B INT8 mantissas per tile! */
    for (uint32_t g = 0; g < n_grp; g++) {
        uint8_t *tile = dma + (size_t)g * TILE_BYTES;
        uint64_t *exp_hdr = (uint64_t *)tile;
        memset(exp_hdr, 0, HDR_BYTES);
        uint8_t exp_tbl[16][25];
        for (uint32_t l = 0; l < 16; l++) {
            const int16_t *row = w1_q16 + (size_t)(g * 16 + l) * N_IN;
            for (uint32_t blk = 0; blk < 25; blk++) {
                int k0 = blk * 32, k1 = (k0 + 32 < N_IN) ? (k0 + 32) : N_IN;
                int mx = 0;
                for (int k = k0; k < k1; k++) { int a = abs(row[k] >> 8); if (a > mx) mx = a; }
                /* Choose shared right-shift e in [0..3] so mantissas stay in [-127, 127] with max precision */
                uint8_t e = 0;
                if (mx <= 15) e = 3;
                else if (mx <= 31) e = 2;
                else if (mx <= 63) e = 1;
                else e = 0;
                exp_tbl[l][blk] = e;
                exp_hdr[blk] |= ((uint64_t)e << (l * 4));
            }
        }
        int8_t *mant = (int8_t *)(tile + HDR_BYTES);
        for (uint32_t k = 0; k < N_IN; k++) {
            uint32_t blk = k >> 5;
            for (uint32_t h = 0; h < 2; h++) {
                int8_t *dst = mant + ((size_t)k * 2 + h) * 8;
                for (uint32_t s = 0; s < 8; s++) {
                    uint32_t l = h * 8 + s;
                    int e = exp_tbl[l][blk];
                    int v = (w1_q16[(size_t)(g * 16 + l) * N_IN + k] << e) >> 8;
                    if (v > 127) v = 127; else if (v < -127) v = -127;
                    dst[s] = (int8_t)v;
                }
            }
        }
    }

    gp0[0x20 / 4] = dma_phys;
    gp0[0x24 / 4] = n_grp;
    gp0[0x38 / 4] = batch_sz;
    gp0[0x0C / 4] = 4U;
    for (uint32_t j = 0; j < N_OUT; j++) {
        gp0[0x28 / 4] = j * 512U;
        for (uint32_t k = 0; k < n_hid; k++) gp0[0x2C / 4] = (uint16_t)w2[j * n_hid + k];
    }

    const uint32_t CHUNK = 500;
    uint8_t *x_dma = dma + X_OFF;
    uint32_t x_phys = dma_phys + X_OFF;
    uint32_t ok = 0, cyc = 0, st = 0, tr_cnt = 0, tw_cnt = 0, tot_inf = 0;
    for (uint32_t off = 0; off < n_te; off += CHUNK) {
        uint32_t b = (n_te - off < CHUNK) ? (n_te - off) : CHUNK;
        pack_samples(x_dma, x_te + (size_t)off * N_IN, y_te + off, b);
        ok += run_chunk(gp0, x_phys, b, 0, &cyc, &st, &tr_cnt, &tw_cnt);
        if (!(st & 2) || (st & 4)) { fprintf(stderr, "EVAL FAIL st=0x%x\n", st); return 2; }
        tot_inf += cyc;
    }
    printf("ID=0x%08X BFP8(g=32)+LFSR-SR fclk=%.2fMHz 784->%u->10 B=%u (W1=%zuKB = 1.02 B/p!)\n",
           gp0[0], fclk_mhz, n_hid, batch_sz, (size_t)n_grp * TILE_BYTES / 1024);
    printf("  n_tr=%u n_te=%u init_acc=%u/%u (%.2f%%) inf=%.1f cyc/img (%.2f us/img)\n",
           n_tr, n_te, ok, n_te, 100.0 * ok / n_te, (double)tot_inf / n_te, ((double)tot_inf / n_te) / fclk_mhz);

    for (int ep = 1; ep <= epochs; ep++) {
        double t0 = now_ms(); uint64_t ep_cyc = 0, ep_tr = 0, ep_tw = 0;
        for (uint32_t off = 0; off < n_tr; off += CHUNK) {
            uint32_t b = (n_tr - off < CHUNK) ? (n_tr - off) : CHUNK;
            pack_samples(x_dma, x_tr + (size_t)off * N_IN, y_tr + off, b);
            run_chunk(gp0, x_phys, b, 1, &cyc, &st, &tr_cnt, &tw_cnt);
            if (!(st & 2) || (st & 4)) { fprintf(stderr, "TRAIN FAIL st=0x%x\n", st); return 2; }
            ep_cyc += cyc; ep_tr += tr_cnt; ep_tw += tw_cnt;
        }
        double e2e = now_ms() - t0, km = (double)ep_cyc / (fclk_mhz * 1e3);
        double ddr_mb = ((double)ep_tr * TILE_BYTES + (double)ep_tw * 12544.0) / (1024.0 * 1024.0);
        ok = 0;
        for (uint32_t off = 0; off < n_te; off += CHUNK) {
            uint32_t b = (n_te - off < CHUNK) ? (n_te - off) : CHUNK;
            pack_samples(x_dma, x_te + (size_t)off * N_IN, y_te + off, b);
            ok += run_chunk(gp0, x_phys, b, 0, &cyc, &st, &tr_cnt, &tw_cnt);
        }
        printf("  ep %d: test_acc=%u/%u (%.2f%%)  k=%.1f ms  e2e=%.1f ms  (%.1f smp/s, %.1f MB/s DDR3!)\n",
               ep, ok, n_te, 100.0 * ok / n_te, km, e2e, 1000.0 * n_tr / e2e, ddr_mb / (e2e / 1000.0));
    }
    return 0;
}
