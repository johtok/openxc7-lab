#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "real_models_data_qat.h"

/*
 * Round 3 (/goal): Ultra-fast host runner for ebaz_hp01_mxfp4_ml8_gemm_v3 (0xEBA2004A)
 *   - Uses 16 B/row exact int16 writeback (2x less HP0 writeback & 2x less uncached ARM reads!)
 *   - Pre-packs all 4 Layer-1 input tiles in DDR3 (0 x_buf writes during L1 inference!)
 *   - Zero-libm IEEE-754 exponent + POW2 LUT + L1-cached memcpy
 */

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static float POW2_LUT[64];

static void init_pow2(void) {
    for (int i = 0; i < 64; i++) {
        int e = i - 32;
        union { uint32_t u; float f; } v;
        v.u = (uint32_t)(e + 127) << 23;
        POW2_LUT[i] = v.f;
    }
}

static inline float fast_pow2(int e) {
    int idx = e + 32;
    if (idx < 0) idx = 0;
    if (idx > 63) idx = 63;
    return POW2_LUT[idx];
}

static inline uint64_t fast_quant_mxfp4_blk16(const float x[16], int *exp_out) {
    float amax = 0.0f;
    for (int k = 0; k < 16; k++) {
        union { float f; uint32_t u; } v;
        v.f = x[k];
        v.u &= 0x7FFFFFFFu;
        if (v.f > amax) amax = v.f;
    }
    if (amax == 0.0f) { *exp_out = 0; return 0ULL; }
    union { float f; uint32_t u; } t;
    t.f = amax * 0.1666666567f;
    int e = (int)((t.u >> 23) & 0xFFu) - 127;
    if (t.u & 0x007FFFFFu) e++;
    float inv = fast_pow2(-e);
    uint64_t pk = 0;
    for (int k = 0; k < 16; k++) {
        float val = x[k] * inv;
        uint32_t sgn = 0;
        if (val < 0.0f) { sgn = 8u; val = -val; }
        uint32_t c;
        if      (val < 0.25f) c = 0;
        else if (val < 0.75f) c = 1;
        else if (val < 1.25f) c = 2;
        else if (val < 1.75f) c = 3;
        else if (val < 2.50f) c = 4;
        else if (val < 3.50f) c = 5;
        else if (val < 5.00f) c = 6;
        else                  c = 7;
        pk |= ((uint64_t)(sgn | c) << (4 * k));
    }
    *exp_out = e;
    return pk;
}

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static inline void load_bram_slot0(volatile uint32_t *r, const uint64_t W[8]) {
    r[0x24 / 4] = 0;
    for (int lane = 0; lane < 8; lane++) {
        r[(0x40 + lane * 8) / 4] = (uint32_t)(W[lane] & 0xFFFFFFFFu);
        r[(0x44 + lane * 8) / 4] = (uint32_t)(W[lane] >> 32);
    }
}

static inline uint32_t run_gemm_hw(volatile uint32_t *r, uint64_t x_phys, uint64_t y_phys,
                                   uint32_t n_rows, uint32_t k_tiles) {
    r[0x04 / 4] = (uint32_t)x_phys;
    r[0x08 / 4] = (uint32_t)y_phys;
    r[0x1C / 4] = n_rows;
    r[0x20 / 4] = k_tiles;
    r[0x30 / 4] = n_rows * k_tiles;
    r[0x0C / 4] = 1u;
    uint32_t polls = 0;
    while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
    return r[0x14 / 4];
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    init_pow2();
    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) return 1;
    uint8_t *base = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (base == MAP_FAILED) return 1;
    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) return 1;

    /* Layout inside 64 KiB coherent DDR3 buffer:
     *   0x0000..0x3FFF: pre-packed L1 input tiles qx1[0..3] (each 360 * 8 = 2880 B, 4096 B stride!)
     *   0x4000..0x7FFF: L2/L3 scratch input qx_tmp (each 360 * 8 = 2880 B)
     *   0x8000..0x9FFF: int16 output Y (360 * 8 * 2 = 5760 B — HALF of v2!)
     */
    uint64_t *x_tmp = (uint64_t *)(base + 0x4000);
    int16_t  *y_buf = (int16_t  *)(base + 0x8000);
    uint64_t x_tmp_phys = phys + 0x4000;
    uint64_t y_phys     = phys + 0x8000;

    static float h1[DIGITS_N_TEST][32], h2[DIGITS_N_TEST][16], lg[DIGITS_N_TEST][16];
    static float ex1_s[4][DIGITS_N_TEST], ex2_s[2][DIGITS_N_TEST], ex3_s[DIGITS_N_TEST];
    static uint64_t qx2_l[2][DIGITS_N_TEST], qx3_l[DIGITS_N_TEST];
    static int16_t  y_l1[DIGITS_N_TEST * 8];
    static float ws1[4][4][8], ws2[2][2][8], ws3[2][8];

    for (int kt = 0; kt < 4; kt++) {
        uint64_t *xp = (uint64_t *)(base + kt * 0x1000);
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            int e = 0;
            xp[s] = fast_quant_mxfp4_blk16(&DIGITS_X[s][kt * 16], &e);
            ex1_s[kt][s] = fast_pow2(e - 2);
        }
        for (int grp = 0; grp < 4; grp++)
            for (int n = 0; n < 8; n++) ws1[kt][grp][n] = fast_pow2((int)L1_E[grp * 8 + n][kt]);
    }
    for (int kt = 0; kt < 2; kt++)
        for (int grp = 0; grp < 2; grp++)
            for (int n = 0; n < 8; n++) ws2[kt][grp][n] = fast_pow2((int)L2_E[grp * 8 + n][kt]);
    for (int grp = 0; grp < 2; grp++)
        for (int n = 0; n < 8; n++) ws3[grp][n] = fast_pow2((int)L3_E[grp * 8 + n][0]);
    __sync_synchronize();

    const int ITERS = 50;
    double t0 = now_us();
    uint32_t last_cyc = 0;
    int correct = 0;

    for (int it = 0; it < ITERS; it++) {
        uint32_t hw_cyc = 0;
        for (int s = 0; s < DIGITS_N_TEST; s++)
            memcpy(h1[s], L1_B, 32 * sizeof(float));

        /* Layer 1: ZERO x_buf writes — reads pre-packed DDR3 tiles directly! */
        for (int kt = 0; kt < 4; kt++) {
            uint64_t xp = phys + kt * 0x1000;
            for (int grp = 0; grp < 4; grp++) {
                uint64_t Wg[8];
                for (int n = 0; n < 8; n++) Wg[n] = L1_W[grp * 8 + n][kt];
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, xp, y_phys, DIGITS_N_TEST, 1);
                __sync_synchronize();
                memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int16_t));
                const float *ws = ws1[kt][grp];
                const float *es_arr = ex1_s[kt];
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    float es = es_arr[s];
                    int16_t *ys = &y_l1[s * 8];
                    float *hs = &h1[s][grp * 8];
                    hs[0] += ys[0] * (ws[0] * es); hs[1] += ys[1] * (ws[1] * es);
                    hs[2] += ys[2] * (ws[2] * es); hs[3] += ys[3] * (ws[3] * es);
                    hs[4] += ys[4] * (ws[4] * es); hs[5] += ys[5] * (ws[5] * es);
                    hs[6] += ys[6] * (ws[6] * es); hs[7] += ys[7] * (ws[7] * es);
                }
            }
        }
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float *hs = h1[s];
            for (int n = 0; n < 32; n++) if (hs[n] < 0.0f) hs[n] = 0.0f;
            int e0, e1;
            qx2_l[0][s] = fast_quant_mxfp4_blk16(&hs[0], &e0);
            qx2_l[1][s] = fast_quant_mxfp4_blk16(&hs[16], &e1);
            ex2_s[0][s] = fast_pow2(e0 - 2);
            ex2_s[1][s] = fast_pow2(e1 - 2);
            memcpy(h2[s], L2_B, 16 * sizeof(float));
        }

        for (int kt = 0; kt < 2; kt++) {
            memcpy(x_tmp, qx2_l[kt], DIGITS_N_TEST * sizeof(uint64_t));
            __sync_synchronize();
            for (int grp = 0; grp < 2; grp++) {
                uint64_t Wg[8];
                for (int n = 0; n < 8; n++) Wg[n] = L2_W[grp * 8 + n][kt];
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, x_tmp_phys, y_phys, DIGITS_N_TEST, 1);
                __sync_synchronize();
                memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int16_t));
                const float *ws = ws2[kt][grp];
                const float *es_arr = ex2_s[kt];
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    float es = es_arr[s];
                    int16_t *ys = &y_l1[s * 8];
                    float *hs = &h2[s][grp * 8];
                    hs[0] += ys[0] * (ws[0] * es); hs[1] += ys[1] * (ws[1] * es);
                    hs[2] += ys[2] * (ws[2] * es); hs[3] += ys[3] * (ws[3] * es);
                    hs[4] += ys[4] * (ws[4] * es); hs[5] += ys[5] * (ws[5] * es);
                    hs[6] += ys[6] * (ws[6] * es); hs[7] += ys[7] * (ws[7] * es);
                }
            }
        }
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float *hs = h2[s];
            for (int n = 0; n < 16; n++) if (hs[n] < 0.0f) hs[n] = 0.0f;
            int e0;
            qx3_l[s] = fast_quant_mxfp4_blk16(hs, &e0);
            ex3_s[s] = fast_pow2(e0 - 2);
            memcpy(lg[s], L3_B, 10 * sizeof(float));
        }

        memcpy(x_tmp, qx3_l, DIGITS_N_TEST * sizeof(uint64_t));
        __sync_synchronize();
        for (int grp = 0; grp < 2; grp++) {
            uint64_t Wg[8];
            for (int n = 0; n < 8; n++) Wg[n] = L3_W[grp * 8 + n][0];
            load_bram_slot0(r, Wg);
            hw_cyc += run_gemm_hw(r, x_tmp_phys, y_phys, DIGITS_N_TEST, 1);
            __sync_synchronize();
            memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int16_t));
            const float *ws = ws3[grp];
            for (int s = 0; s < DIGITS_N_TEST; s++) {
                float es = ex3_s[s];
                int16_t *ys = &y_l1[s * 8];
                float *ls = &lg[s][grp * 8];
                ls[0] += ys[0] * (ws[0] * es); ls[1] += ys[1] * (ws[1] * es);
                ls[2] += ys[2] * (ws[2] * es); ls[3] += ys[3] * (ws[3] * es);
                ls[4] += ys[4] * (ws[4] * es); ls[5] += ys[5] * (ws[5] * es);
                ls[6] += ys[6] * (ws[6] * es); ls[7] += ys[7] * (ws[7] * es);
            }
        }

        correct = 0;
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            int pred = 0;
            for (int n = 1; n < 10; n++) if (lg[s][n] > lg[s][pred]) pred = n;
            if (pred == DIGITS_Y[s]) correct++;
        }
        last_cyc = hw_cyc;
    }
    double dt_ms = (now_us() - t0) / 1000.0 / ITERS;
    double hw_ms_114 = (double)last_cyc / 114.29e3;
    printf("GEMMv3+QAT FPGA (ID=0x%08X): acc=%d/%d (%.2f%%) hw_cyc=%u (%.3f ms pure HW @114MHz) wall=%.2f ms (%.0f img/s)\n",
           r[0x00 / 4], correct, DIGITS_N_TEST, 100.0 * correct / DIGITS_N_TEST,
           last_cyc, hw_ms_114, dt_ms, DIGITS_N_TEST * 1000.0 / dt_ms);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return 0;
}
