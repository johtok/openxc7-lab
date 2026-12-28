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
 * Round 4 (/goal): Profiled + ARM Cortex-A9 optimized runner for gemm_v3 (0xEBA2004A)
 *   - Reports exact microsecond breakdown: hw_wait | dma_read | accum | quant
 *   - Uses cached pointer math + unrolled int16->float convert + NEON-friendly loops
 */

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static float POW2_LUT[64];
static void init_pow2(void) {
    for (int i = 0; i < 64; i++) {
        union { uint32_t u; float f; } v;
        v.u = (uint32_t)(i - 32 + 127) << 23;
        POW2_LUT[i] = v.f;
    }
}
static inline float fast_pow2(int e) {
    int idx = e + 32;
    return POW2_LUT[idx < 0 ? 0 : (idx > 63 ? 63 : idx)];
}

/* Branchless-friendly fast MXFP4 block-16 quantizer */
static inline uint64_t fast_quant_blk16(const float * restrict x, int * restrict exp_out) {
    float amax = 0.0f;
    for (int k = 0; k < 16; k++) {
        float v = x[k];
        if (v < 0.0f) v = -v;
        if (v > amax) amax = v;
    }
    if (amax == 0.0f) { *exp_out = 0; return 0ULL; }
    union { float f; uint32_t u; } t;
    t.f = amax * 0.1666666567f;
    int e = (int)((t.u >> 23) & 0xFFu) - 127 + ((t.u & 0x007FFFFFu) != 0);
    float inv = fast_pow2(-e);
    uint64_t pk = 0;
    for (int k = 0; k < 16; k++) {
        float val = x[k] * inv;
        uint32_t sgn = 0;
        if (val < 0.0f) { sgn = 8u; val = -val; }
        uint32_t c = (val >= 0.25f) + (val >= 0.75f) + (val >= 1.25f) + (val >= 1.75f)
                   + (val >= 2.50f) + (val >= 3.50f) + (val >= 5.00f);
        pk |= ((uint64_t)(sgn | c) << (4 * k));
    }
    *exp_out = e;
    return pk;
}

static inline double now_us(void) {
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

static inline uint32_t run_gemm_hw(volatile uint32_t *r, uint64_t x_phys, uint64_t y_phys, uint32_t n_rows) {
    r[0x04 / 4] = (uint32_t)x_phys;
    r[0x08 / 4] = (uint32_t)y_phys;
    r[0x1C / 4] = n_rows;
    r[0x20 / 4] = 1u;
    r[0x30 / 4] = n_rows;
    r[0x0C / 4] = 1u;
    while ((r[0x10 / 4] & 2u) == 0) {}
    return r[0x14 / 4];
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    init_pow2();
    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) return 1;
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) return 1;
    uint8_t *base = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (base == MAP_FAILED) return 1;
    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) return 1;
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) return 1;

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
            xp[s] = fast_quant_blk16(&DIGITS_X[s][kt * 16], &e);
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

    const int ITERS = 100;
    double t_hw = 0, t_dma = 0, t_acc = 0, t_qnt = 0;
    double t0 = now_us();
    uint32_t last_cyc = 0;
    int correct = 0;

    for (int it = 0; it < ITERS; it++) {
        uint32_t hw_cyc = 0;
        double a, b;
        for (int s = 0; s < DIGITS_N_TEST; s++) memcpy(h1[s], L1_B, 32 * sizeof(float));

        for (int kt = 0; kt < 4; kt++) {
            uint64_t xp = phys + kt * 0x1000;
            for (int grp = 0; grp < 4; grp++) {
                uint64_t Wg[8];
                for (int n = 0; n < 8; n++) Wg[n] = L1_W[grp * 8 + n][kt];
                a = now_us();
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, xp, y_phys, DIGITS_N_TEST);
                b = now_us(); t_hw += b - a;
                memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int16_t));
                a = now_us(); t_dma += a - b;
                const float *ws = ws1[kt][grp];
                const float *es_arr = ex1_s[kt];
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    float es = es_arr[s];
                    const int16_t *ys = &y_l1[s * 8];
                    float *hs = &h1[s][grp * 8];
                    hs[0] += ys[0] * ws[0] * es; hs[1] += ys[1] * ws[1] * es;
                    hs[2] += ys[2] * ws[2] * es; hs[3] += ys[3] * ws[3] * es;
                    hs[4] += ys[4] * ws[4] * es; hs[5] += ys[5] * ws[5] * es;
                    hs[6] += ys[6] * ws[6] * es; hs[7] += ys[7] * ws[7] * es;
                }
                t_acc += now_us() - a;
            }
        }
        a = now_us();
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float *hs = h1[s];
            for (int n = 0; n < 32; n++) if (hs[n] < 0.0f) hs[n] = 0.0f;
            int e0, e1;
            qx2_l[0][s] = fast_quant_blk16(&hs[0], &e0);
            qx2_l[1][s] = fast_quant_blk16(&hs[16], &e1);
            ex2_s[0][s] = fast_pow2(e0 - 2);
            ex2_s[1][s] = fast_pow2(e1 - 2);
            memcpy(h2[s], L2_B, 16 * sizeof(float));
        }
        t_qnt += now_us() - a;

        for (int kt = 0; kt < 2; kt++) {
            memcpy(x_tmp, qx2_l[kt], DIGITS_N_TEST * sizeof(uint64_t));
            __sync_synchronize();
            for (int grp = 0; grp < 2; grp++) {
                uint64_t Wg[8];
                for (int n = 0; n < 8; n++) Wg[n] = L2_W[grp * 8 + n][kt];
                a = now_us();
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, x_tmp_phys, y_phys, DIGITS_N_TEST);
                b = now_us(); t_hw += b - a;
                memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int16_t));
                a = now_us(); t_dma += a - b;
                const float *ws = ws2[kt][grp];
                const float *es_arr = ex2_s[kt];
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    float es = es_arr[s];
                    const int16_t *ys = &y_l1[s * 8];
                    float *hs = &h2[s][grp * 8];
                    hs[0] += ys[0] * ws[0] * es; hs[1] += ys[1] * ws[1] * es;
                    hs[2] += ys[2] * ws[2] * es; hs[3] += ys[3] * ws[3] * es;
                    hs[4] += ys[4] * ws[4] * es; hs[5] += ys[5] * ws[5] * es;
                    hs[6] += ys[6] * ws[6] * es; hs[7] += ys[7] * ws[7] * es;
                }
                t_acc += now_us() - a;
            }
        }
        a = now_us();
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float *hs = h2[s];
            for (int n = 0; n < 16; n++) if (hs[n] < 0.0f) hs[n] = 0.0f;
            int e0;
            qx3_l[s] = fast_quant_blk16(hs, &e0);
            ex3_s[s] = fast_pow2(e0 - 2);
            memcpy(lg[s], L3_B, 10 * sizeof(float));
        }
        t_qnt += now_us() - a;

        memcpy(x_tmp, qx3_l, DIGITS_N_TEST * sizeof(uint64_t));
        __sync_synchronize();
        for (int grp = 0; grp < 2; grp++) {
            uint64_t Wg[8];
            for (int n = 0; n < 8; n++) Wg[n] = L3_W[grp * 8 + n][0];
            a = now_us();
            load_bram_slot0(r, Wg);
            hw_cyc += run_gemm_hw(r, x_tmp_phys, y_phys, DIGITS_N_TEST);
            b = now_us(); t_hw += b - a;
            memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int16_t));
            a = now_us(); t_dma += a - b;
            const float *ws = ws3[grp];
            for (int s = 0; s < DIGITS_N_TEST; s++) {
                float es = ex3_s[s];
                const int16_t *ys = &y_l1[s * 8];
                float *ls = &lg[s][grp * 8];
                ls[0] += ys[0] * ws[0] * es; ls[1] += ys[1] * ws[1] * es;
                ls[2] += ys[2] * ws[2] * es; ls[3] += ys[3] * ws[3] * es;
                ls[4] += ys[4] * ws[4] * es; ls[5] += ys[5] * ws[5] * es;
                ls[6] += ys[6] * ws[6] * es; ls[7] += ys[7] * ws[7] * es;
            }
            t_acc += now_us() - a;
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
    printf("GEMMv3+Profiled (ID=0x%08X): acc=%d/%d (%.2f%%) hw_cyc=%u wall=%.2f ms (%.0f img/s)\n",
           r[0x00 / 4], correct, DIGITS_N_TEST, 100.0 * correct / DIGITS_N_TEST,
           last_cyc, dt_ms, DIGITS_N_TEST * 1000.0 / dt_ms);
    printf("  breakdown/iter: hw_call=%.2f ms | dma_memcpy=%.2f ms | accum=%.2f ms | quant=%.2f ms\n",
           t_hw / 1000.0 / ITERS, t_dma / 1000.0 / ITERS, t_acc / 1000.0 / ITERS, t_qnt / 1000.0 / ITERS);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return 0;
}
