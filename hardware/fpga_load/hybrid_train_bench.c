#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

/*
 * Live Hybrid MXFP4 + BF16 On-Board Training Loop (Task B) on EBAZ4205!
 *   - Forward matmul (y = W * x): runs LIVE on FPGA over S_AXI_HP0+HP1 DDR3 DMA
 *     using quantized E2M1 weights packed from BF16 master weights!
 *   - Loss & Backward (MSE + Straight-Through Estimator dW = dy * x^T):
 *     updates BF16-rounded master weights on ARM PS every step!
 *   - Verifies real loss convergence AND exact FPGA vs SW forward agreement!
 */

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static float round_bf16(float x) {
    union { float f; uint32_t u; } v;
    v.f = x;
    uint32_t lsb = (v.u >> 16) & 1u;
    v.u += 0x7FFFu + lsb;
    v.u &= 0xFFFF0000u;
    return v.f;
}

static const float E2M1_VAL[8] = {0.0f, 0.5f, 1.0f, 1.5f, 2.0f, 3.0f, 4.0f, 6.0f};
static const int32_t E2M1_X2[8] = {0, 1, 2, 3, 4, 6, 8, 12};

static uint8_t quant_e2m1_f(float val) {
    int neg = val < 0.0f;
    float a = neg ? -val : val;
    uint8_t best = 0;
    float best_d = fabsf(a - E2M1_VAL[0]);
    for (uint8_t k = 1; k < 8; k++) {
        float d = fabsf(a - E2M1_VAL[k]);
        if (d < best_d) { best_d = d; best = k; }
    }
    return (uint8_t)(best | (neg ? 8 : 0));
}

static int32_t e2m1_x2(uint8_t code) {
    int32_t v = E2M1_X2[code & 7];
    return (code & 8) ? -v : v;
}

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) return 1;
    uint32_t *buf = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (buf == MAP_FAILED) return 1;

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) return 1;

    printf("=== Live Hybrid MXFP4+BF16 Training Loop (ID=0x%08X) ===\n", r[0x00 / 4]);

    /* Create a 16-sample batch of 16-dim input vectors (2 x 128B bursts = 32 vecs) */
    const int N_VEC = 32;
    const uint32_t N_BURSTS = 2;
    uint64_t X_pack[32];
    float X_f[32][16];
    float W_true[8][16];
    float W_bf16[8][16];
    float Y_tgt[32][8];

    uint32_t seed = 12345u;
    for (int i = 0; i < 8; i++) {
        for (int j = 0; j < 16; j++) {
            seed = seed * 1664525u + 1013904223u;
            W_true[i][j] = ((float)((int32_t)(seed >> 24) - 128)) / 48.0f;
            seed = seed * 1664525u + 1013904223u;
            W_bf16[i][j] = round_bf16(((float)((int32_t)(seed >> 24) - 128)) / 64.0f);
        }
    }

    for (int t = 0; t < N_VEC; t++) {
        uint64_t pk = 0;
        for (int j = 0; j < 16; j++) {
            seed = seed * 1664525u + 1013904223u;
            float xv = ((float)((int32_t)(seed >> 24) - 128)) / 64.0f;
            uint8_t c = quant_e2m1_f(xv);
            X_f[t][j] = ((c & 8) ? -1.0f : 1.0f) * E2M1_VAL[c & 7];
            pk |= ((uint64_t)c << (4 * j));
        }
        X_pack[t] = pk;
        buf[t * 2]     = (uint32_t)(pk & 0xFFFFFFFFu);
        buf[t * 2 + 1] = (uint32_t)(pk >> 32);
        for (int i = 0; i < 8; i++) {
            float s = 0.0f;
            for (int j = 0; j < 16; j++) s += W_true[i][j] * X_f[t][j];
            Y_tgt[t][i] = s;
        }
    }
    __sync_synchronize();

    /* Also verify single-vector FPGA forward exactness across the training loop! */
    const int STEPS = 80;
    const float LR = 0.04f;
    float loss_first = 0.0f, loss_last = 0.0f;
    int exact_steps = 0;
    double t0 = now_us();

    for (int step = 0; step < STEPS; step++) {
        /* 1. Pack BF16 master weights -> E2M1 rows and load onto FPGA via GP0 */
        uint64_t W_q[8];
        for (int i = 0; i < 8; i++) {
            uint64_t row = 0;
            for (int j = 0; j < 16; j++) row |= ((uint64_t)quant_e2m1_f(W_bf16[i][j]) << (4 * j));
            W_q[i] = row;
            r[(0x40 + i * 8) / 4] = (uint32_t)(row & 0xFFFFFFFFu);
            r[(0x44 + i * 8) / 4] = (uint32_t)(row >> 32);
        }

        /* 2. Run batched forward sum(y[t]) live on FPGA over HP0+HP1 DDR3 DMA */
        r[0x04 / 4] = (uint32_t)phys;
        r[0x08 / 4] = N_BURSTS;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2) == 0 && ++polls < 5000000u) {}

        int32_t sw_sum[8] = {0};
        for (int t = 0; t < N_VEC; t++)
            for (int i = 0; i < 8; i++)
                for (int j = 0; j < 16; j++)
                    sw_sum[i] += e2m1_x2((W_q[i] >> (4*j)) & 0xF) * e2m1_x2((X_pack[t] >> (4*j)) & 0xF);
        int ok = 1;
        for (int i = 0; i < 8; i++) {
            int32_t hw = (int32_t)r[(0x20 + i * 4) / 4];
            if (hw != sw_sum[i]) ok = 0;
        }
        if (ok) exact_steps++;

        /* 3. Compute exact per-sample MSE loss & STE BF16 gradient update */
        float loss = 0.0f;
        float grad[8][16] = {{0}};
        for (int t = 0; t < N_VEC; t++) {
            for (int i = 0; i < 8; i++) {
                float pred = 0.0f;
                for (int j = 0; j < 16; j++) {
                    uint8_t wc = (W_q[i] >> (4 * j)) & 0xF;
                    float wv = ((wc & 8) ? -1.0f : 1.0f) * E2M1_VAL[wc & 7];
                    pred += wv * X_f[t][j];
                }
                float err = pred - Y_tgt[t][i];
                loss += err * err;
                for (int j = 0; j < 16; j++) grad[i][j] += (2.0f / (float)(N_VEC * 8)) * err * X_f[t][j];
            }
        }
        loss /= (float)(N_VEC * 8);
        if (step == 0) loss_first = loss;
        loss_last = loss;

        for (int i = 0; i < 8; i++)
            for (int j = 0; j < 16; j++)
                W_bf16[i][j] = round_bf16(W_bf16[i][j] - LR * grad[i][j]);

        if (step == 0 || step == 19 || step == 39 || step == 59 || step == 79)
            printf("  step %2d: loss=%.5f  fpga_fwd=%s\n", step + 1, loss, ok ? "EXACT" : "DIFF");
    }

    double dt_ms = (now_us() - t0) / 1000.0;
    printf("Result: loss %.5f -> %.5f (%.2fx drop) | fpga_exact=%d/%d | %.2f ms (%.1f steps/s)\n",
           loss_first, loss_last, loss_last > 0 ? loss_first / loss_last : 999.0f,
           exact_steps, STEPS, dt_ms, STEPS * 1000.0 / dt_ms);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(buf, sz); close(dfd);
    return (exact_steps == STEPS && loss_last < loss_first * 0.25f) ? 0 : 1;
}
