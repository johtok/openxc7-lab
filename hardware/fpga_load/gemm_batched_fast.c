#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "real_models_data_qat.h"

/*
 * Round 2 (/goal): Zero-libm fast host runner on ebaz_hp01_mxfp4_ml8_gemm (0xEBA20049):
 *   - Replaces log2f/ceilf/ldexpf/fabsf with IEEE-754 bit exponent + POW2 LUT
 *   - Replaces linear 8-entry E2M1 distance search with branchless threshold checks
 *   - Uses QAT-trained MXFP4 weights (real_models_data_qat.h)
 *   - Keeps exact hardware E8M0 + E2M1 semantics!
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

/* Zero-libm MXFP4 block-16 quantizer using IEEE-754 exponent + exact midpoints */
static inline uint64_t fast_quant_mxfp4_blk16(const float x[16], int *exp_out) {
    float amax = 0.0f;
    for (int k = 0; k < 16; k++) {
        union { float f; uint32_t u; } v;
        v.f = x[k];
        v.u &= 0x7FFFFFFFu;
        if (v.f > amax) amax = v.f;
    }
    if (amax == 0.0f) { *exp_out = 0; return 0ULL; }
    /* Exact ceil(log2(amax / 6.0)): subtract tiny epsilon to match float32 log2f */
    union { float f; uint32_t u; } t;
    t.f = amax * 0.1666666567f;
    int e = (int)((t.u >> 23) & 0xFFu) - 127;
    if (t.u & 0x007FFFFFu) e++;
    float inv = fast_pow2(-e);
    /* Exact E2M1 midpoints between {0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0}:
     * {0.25, 0.75, 1.25, 1.75, 2.5, 3.5, 5.0} */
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

    uint64_t *x_buf = (uint64_t *)(base + 0x0000);
    int32_t  *y_buf = (int32_t  *)(base + 0x8000);
    uint64_t x_phys = phys + 0x0000;
    uint64_t y_phys = phys + 0x8000;

    static float h1[DIGITS_N_TEST][32], h2[DIGITS_N_TEST][16], lg[DIGITS_N_TEST][16];
    static int   ex1[DIGITS_N_TEST][4], ex2[DIGITS_N_TEST][2], ex3[DIGITS_N_TEST];
    static uint64_t qx1[4][DIGITS_N_TEST], qx2[2][DIGITS_N_TEST], qx3[DIGITS_N_TEST];
    static float ex1_s[DIGITS_N_TEST][4], ex2_s[DIGITS_N_TEST][2], ex3_s[DIGITS_N_TEST];
    static int32_t y_l1[DIGITS_N_TEST * 8];

    for (int s = 0; s < DIGITS_N_TEST; s++)
        for (int kt = 0; kt < 4; kt++) {
            qx1[kt][s] = fast_quant_mxfp4_blk16(&DIGITS_X[s][kt * 16], &ex1[s][kt]);
            ex1_s[s][kt] = fast_pow2(ex1[s][kt] - 2);
        }

    const int ITERS = 30;
    double t0 = now_us();
    uint32_t last_cyc = 0;
    int correct = 0;

    for (int it = 0; it < ITERS; it++) {
        uint32_t hw_cyc = 0;
        for (int s = 0; s < DIGITS_N_TEST; s++)
            for (int n = 0; n < 32; n++) h1[s][n] = L1_B[n];

        for (int kt = 0; kt < 4; kt++) {
            for (int s = 0; s < DIGITS_N_TEST; s++) x_buf[s] = qx1[kt][s];
            __sync_synchronize();
            for (int grp = 0; grp < 4; grp++) {
                uint64_t Wg[8];
                float ws[8];
                for (int n = 0; n < 8; n++) {
                    int idx = grp * 8 + n;
                    Wg[n] = L1_W[idx][kt];
                    ws[n] = fast_pow2((int)L1_E[idx][kt]);
                }
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, x_phys, y_phys, DIGITS_N_TEST, 1);
                __sync_synchronize();
                memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int32_t));
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    float es = ex1_s[s][kt];
                    int32_t *ys = &y_l1[s * 8];
                    float *hs = &h1[s][grp * 8];
                    for (int n = 0; n < 8; n++)
                        hs[n] += (float)ys[n] * (ws[n] * es);
                }
            }
        }
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float *hs = h1[s];
            for (int n = 0; n < 32; n++) if (hs[n] < 0.0f) hs[n] = 0.0f;
            for (int kt = 0; kt < 2; kt++) {
                qx2[kt][s] = fast_quant_mxfp4_blk16(&hs[kt * 16], &ex2[s][kt]);
                ex2_s[s][kt] = fast_pow2(ex2[s][kt] - 2);
            }
            for (int n = 0; n < 16; n++) h2[s][n] = L2_B[n];
        }

        for (int kt = 0; kt < 2; kt++) {
            for (int s = 0; s < DIGITS_N_TEST; s++) x_buf[s] = qx2[kt][s];
            __sync_synchronize();
            for (int grp = 0; grp < 2; grp++) {
                uint64_t Wg[8];
                float ws[8];
                for (int n = 0; n < 8; n++) {
                    int idx = grp * 8 + n;
                    Wg[n] = L2_W[idx][kt];
                    ws[n] = fast_pow2((int)L2_E[idx][kt]);
                }
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, x_phys, y_phys, DIGITS_N_TEST, 1);
                __sync_synchronize();
                memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int32_t));
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    float es = ex2_s[s][kt];
                    int32_t *ys = &y_l1[s * 8];
                    float *hs = &h2[s][grp * 8];
                    for (int n = 0; n < 8; n++)
                        hs[n] += (float)ys[n] * (ws[n] * es);
                }
            }
        }
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float *hs = h2[s];
            for (int n = 0; n < 16; n++) if (hs[n] < 0.0f) hs[n] = 0.0f;
            qx3[s] = fast_quant_mxfp4_blk16(hs, &ex3[s]);
            ex3_s[s] = fast_pow2(ex3[s] - 2);
            for (int n = 0; n < 10; n++) lg[s][n] = L3_B[n];
            for (int n = 10; n < 16; n++) lg[s][n] = 0.0f;
        }

        for (int s = 0; s < DIGITS_N_TEST; s++) x_buf[s] = qx3[s];
        __sync_synchronize();
        for (int grp = 0; grp < 2; grp++) {
            uint64_t Wg[8];
            float ws[8];
            for (int n = 0; n < 8; n++) {
                int idx = grp * 8 + n;
                Wg[n] = L3_W[idx][0];
                ws[n] = fast_pow2((int)L3_E[idx][0]);
            }
            load_bram_slot0(r, Wg);
            hw_cyc += run_gemm_hw(r, x_phys, y_phys, DIGITS_N_TEST, 1);
            __sync_synchronize();
            memcpy(y_l1, y_buf, DIGITS_N_TEST * 8 * sizeof(int32_t));
            for (int s = 0; s < DIGITS_N_TEST; s++) {
                float es = ex3_s[s];
                int32_t *ys = &y_l1[s * 8];
                float *ls = &lg[s][grp * 8];
                for (int n = 0; n < 8; n++)
                    ls[n] += (float)ys[n] * (ws[n] * es);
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
    printf("Fast+QAT FPGA (ID=0x%08X): acc=%d/%d (%.2f%%) hw_cyc=%u (%.3f ms pure HW @114MHz) wall=%.2f ms (%.0f img/s)\n",
           r[0x00 / 4], correct, DIGITS_N_TEST, 100.0 * correct / DIGITS_N_TEST,
           last_cyc, hw_ms_114, dt_ms, DIGITS_N_TEST * 1000.0 / dt_ms);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return 0;
}
