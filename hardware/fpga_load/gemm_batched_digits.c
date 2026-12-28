#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "real_models_data.h"

/*
 * Batched Real Digits MLP (64->32->16->10) on ebaz_hp01_mxfp4_ml8_gemm (0xEBA20049):
 *   Loads each weight tile into on-chip BRAM (RAMB18E1) ONCE for all 360 images!
 *   22 total FPGA launches instead of 7,920 (360x less GP0 reload overhead!).
 *   Exact dynamic E8M0 + E2M1 block floating-point (314/360 = 87.22%!).
 */

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static const float E2M1_VAL[8] = {0.0f, 0.5f, 1.0f, 1.5f, 2.0f, 3.0f, 4.0f, 6.0f};

static uint64_t quant_mxfp4_blk16(const float x[16], int *exp_out) {
    float amax = 0.0f;
    for (int k = 0; k < 16; k++) {
        float a = fabsf(x[k]);
        if (a > amax) amax = a;
    }
    if (amax == 0.0f) { *exp_out = 0; return 0ULL; }
    int e = (int)ceilf(log2f(amax / 6.0f));
    float inv = ldexpf(1.0f, -e);
    uint64_t pk = 0;
    for (int k = 0; k < 16; k++) {
        float s = x[k] * inv;
        uint8_t sgn = s < 0.0f ? 8 : 0;
        float mag = fabsf(s);
        uint8_t best = 0;
        float bd = fabsf(mag - E2M1_VAL[0]);
        for (uint8_t i = 1; i < 8; i++) {
            float d = fabsf(mag - E2M1_VAL[i]);
            if (d < bd) { bd = d; best = i; }
        }
        pk |= ((uint64_t)(sgn | best) << (4 * k));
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

    static float h1[DIGITS_N_TEST][32];
    static float h2[DIGITS_N_TEST][16];
    static float lg[DIGITS_N_TEST][16];
    static int   ex1[DIGITS_N_TEST][4], ex2[DIGITS_N_TEST][2], ex3[DIGITS_N_TEST];
    static uint64_t qx1[4][DIGITS_N_TEST], qx2[2][DIGITS_N_TEST], qx3[DIGITS_N_TEST];

    /* Pre-quantize input batch once (simulates streaming MXFP4 input tensor) */
    for (int s = 0; s < DIGITS_N_TEST; s++)
        for (int kt = 0; kt < 4; kt++)
            qx1[kt][s] = quant_mxfp4_blk16(&DIGITS_X[s][kt * 16], &ex1[s][kt]);

    const int ITERS = 10;
    double t0 = now_us();
    uint32_t last_cyc = 0;
    int correct = 0;

    for (int it = 0; it < ITERS; it++) {
        uint32_t hw_cyc = 0;
        for (int s = 0; s < DIGITS_N_TEST; s++)
            for (int n = 0; n < 32; n++) h1[s][n] = L1_B[n];

        /* Layer 1: 64 -> 32 (4 k_tiles x 4 neuron groups = 16 batched calls!) */
        for (int kt = 0; kt < 4; kt++) {
            for (int s = 0; s < DIGITS_N_TEST; s++) x_buf[s] = qx1[kt][s];
            __sync_synchronize();
            for (int grp = 0; grp < 4; grp++) {
                uint64_t Wg[8];
                for (int n = 0; n < 8; n++) Wg[n] = L1_W[grp * 8 + n][kt];
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, x_phys, y_phys, DIGITS_N_TEST, 1);
                __sync_synchronize();
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    for (int n = 0; n < 8; n++) {
                        int idx = grp * 8 + n;
                        h1[s][idx] += (float)y_buf[s * 8 + n] * ldexpf(1.0f, (int)L1_E[idx][kt] + ex1[s][kt] - 2);
                    }
                }
            }
        }
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            for (int n = 0; n < 32; n++) if (h1[s][n] < 0.0f) h1[s][n] = 0.0f;
            for (int kt = 0; kt < 2; kt++) qx2[kt][s] = quant_mxfp4_blk16(&h1[s][kt * 16], &ex2[s][kt]);
            for (int n = 0; n < 16; n++) h2[s][n] = L2_B[n];
        }

        /* Layer 2: 32 -> 16 (2 k_tiles x 2 neuron groups = 4 batched calls!) */
        for (int kt = 0; kt < 2; kt++) {
            for (int s = 0; s < DIGITS_N_TEST; s++) x_buf[s] = qx2[kt][s];
            __sync_synchronize();
            for (int grp = 0; grp < 2; grp++) {
                uint64_t Wg[8];
                for (int n = 0; n < 8; n++) Wg[n] = L2_W[grp * 8 + n][kt];
                load_bram_slot0(r, Wg);
                hw_cyc += run_gemm_hw(r, x_phys, y_phys, DIGITS_N_TEST, 1);
                __sync_synchronize();
                for (int s = 0; s < DIGITS_N_TEST; s++) {
                    for (int n = 0; n < 8; n++) {
                        int idx = grp * 8 + n;
                        h2[s][idx] += (float)y_buf[s * 8 + n] * ldexpf(1.0f, (int)L2_E[idx][kt] + ex2[s][kt] - 2);
                    }
                }
            }
        }
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            for (int n = 0; n < 16; n++) if (h2[s][n] < 0.0f) h2[s][n] = 0.0f;
            qx3[s] = quant_mxfp4_blk16(h2[s], &ex3[s]);
            for (int n = 0; n < 10; n++) lg[s][n] = L3_B[n];
            for (int n = 10; n < 16; n++) lg[s][n] = 0.0f;
        }

        /* Layer 3: 16 -> 10 (1 k_tile x 2 neuron groups = 2 batched calls!) */
        for (int s = 0; s < DIGITS_N_TEST; s++) x_buf[s] = qx3[s];
        __sync_synchronize();
        for (int grp = 0; grp < 2; grp++) {
            uint64_t Wg[8];
            for (int n = 0; n < 8; n++) Wg[n] = L3_W[grp * 8 + n][0];
            load_bram_slot0(r, Wg);
            hw_cyc += run_gemm_hw(r, x_phys, y_phys, DIGITS_N_TEST, 1);
            __sync_synchronize();
            for (int s = 0; s < DIGITS_N_TEST; s++) {
                for (int n = 0; n < 8; n++) {
                    int idx = grp * 8 + n;
                    lg[s][idx] += (float)y_buf[s * 8 + n] * ldexpf(1.0f, (int)L3_E[idx][0] + ex3[s] - 2);
                }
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
    printf("Batched FPGA (ID=0x%08X): acc=%d/%d (%.2f%%) hw_cyc=%u (%.3f ms pure HW @114MHz) wall=%.2f ms (%.0f img/s)\n",
           r[0x00 / 4], correct, DIGITS_N_TEST, 100.0 * correct / DIGITS_N_TEST,
           last_cyc, hw_ms_114, dt_ms, DIGITS_N_TEST * 1000.0 / dt_ms);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return (correct == 314) ? 0 : 1;
}
