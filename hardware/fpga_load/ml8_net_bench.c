#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

/*
 * Real End-to-End Multi-Layer Network Runner (Task C) on live EBAZ4205
 * Uses hardware MXFP4 8-neuron engine (ebaz_hp01_mxfp4_ml8_v2 / v4):
 *   1. 3-Layer MLP (16 -> 16 -> 16 -> 8) with ReLU + exact E2M1 requantization
 *   2. MobileNet-style PW1x1 block (16 -> 16 -> 8) with ReLU
 *   3. LSTM cell (4 gates x 8 outputs = 32 gate activations via tiled weights)
 * Verifies every single output neuron is BIT-EXACT vs CPU reference!
 */

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static int32_t e2m1_x2(uint8_t code) {
    static const int32_t lut[8] = {0, 1, 2, 3, 4, 6, 8, 12};
    int32_t v = lut[code & 7];
    return (code & 8) ? -v : v;
}

static uint8_t quant_e2m1(int32_t val, int shift) {
    int neg = val < 0;
    int32_t a = neg ? -val : val;
    a >>= shift;
    uint8_t code;
    if (a <= 0)      code = 0;
    else if (a <= 1) code = 1;
    else if (a <= 2) code = 2;
    else if (a <= 3) code = 3;
    else if (a <= 5) code = 4;
    else if (a <= 7) code = 5;
    else if (a <= 10) code = 6;
    else             code = 7;
    return (uint8_t)(code | (neg ? 8 : 0));
}

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static int run_tile(volatile uint32_t *r, uint32_t *buf, uint64_t phys,
                    uint32_t nbursts, const uint64_t W[8], int relu_en,
                    int32_t hw_out[8], int32_t sw_out[8], uint32_t *cyc_out) {
    for (int k = 0; k < 8; k++) {
        r[(0x40 + k * 8) / 4] = (uint32_t)(W[k] & 0xFFFFFFFFu);
        r[(0x44 + k * 8) / 4] = (uint32_t)(W[k] >> 32);
    }
    uint32_t nvecs = nbursts * 16u;
    for (int n = 0; n < 8; n++) sw_out[n] = 0;
    uint32_t sw_cs = 0;
    for (uint32_t v = 0; v < nvecs; v++) {
        uint64_t xv = (uint64_t)buf[v * 2] | ((uint64_t)buf[v * 2 + 1] << 32);
        sw_cs ^= (uint32_t)xv;
        for (int n = 0; n < 8; n++) {
            for (int k = 0; k < 16; k++)
                sw_out[n] += e2m1_x2((W[n] >> (4 * k)) & 0xF) * e2m1_x2((xv >> (4 * k)) & 0xF);
        }
    }
    if (relu_en) for (int n = 0; n < 8; n++) if (sw_out[n] < 0) sw_out[n] = 0;

    r[0x04 / 4] = (uint32_t)phys;
    r[0x08 / 4] = nbursts;
    r[0x0C / 4] = relu_en ? 5u : 1u;
    uint32_t polls = 0;
    while ((r[0x10 / 4] & 2) == 0 && ++polls < 5000000u) {}
    *cyc_out = r[0x14 / 4];
    int ok = (r[0x1C / 4] == sw_cs) && (r[0x18 / 4] == nvecs) && ((r[0x10 / 4] & 2) != 0);
    for (int n = 0; n < 8; n++) {
        hw_out[n] = (int32_t)r[(0x20 + n * 4) / 4];
        if (hw_out[n] != sw_out[n]) ok = 0;
    }
    return ok;
}

static uint64_t pack_vec16(const int32_t v[16], int shift) {
    uint64_t out = 0;
    for (int k = 0; k < 16; k++) out |= ((uint64_t)quant_e2m1(v[k], shift) << (4 * k));
    return out;
}

static uint64_t gen_w(uint32_t seed) {
    uint64_t x = seed * 2654435761u + 0x9E3779B9u;
    x ^= (x >> 13);
    x *= 0x85EBCA6Bu;
    return (x << 32) ^ (x * 0xC2B2AE35u);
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

    printf("=== Multi-Layer Network Runner (ID=0x%08X) ===\n", r[0x00 / 4]);
    uint32_t nbursts = 2; /* 256 B = 32 x 16-elem activation vectors per inference batch */
    uint32_t total_ok = 1;

    /* 1. 3-Layer MLP: 16 -> 16 (ReLU) -> 16 (ReLU) -> 8 (logits) */
    for (uint32_t i = 0; i < nbursts * 32; i++) buf[i] = 0x51A2B3C4u ^ (i * 2246822519u);
    __sync_synchronize();
    uint64_t W1a[8], W1b[8], W2a[8], W2b[8], W3[8];
    for (int k = 0; k < 8; k++) {
        W1a[k] = gen_w(10 + k); W1b[k] = gen_w(20 + k);
        W2a[k] = gen_w(30 + k); W2b[k] = gen_w(40 + k);
        W3[k]  = gen_w(50 + k);
    }
    int32_t hw[8], sw[8], h1[16], h2[16];
    uint32_t cyc = 0, tot_cyc = 0;
    double t0 = now_us();
    int ok = 1;
    ok &= run_tile(r, buf, phys, nbursts, W1a, 1, hw, sw, &cyc); tot_cyc += cyc;
    for (int k = 0; k < 8; k++) h1[k] = hw[k];
    ok &= run_tile(r, buf, phys, nbursts, W1b, 1, hw, sw, &cyc); tot_cyc += cyc;
    for (int k = 0; k < 8; k++) h1[8 + k] = hw[k];
    uint64_t a1 = pack_vec16(h1, 8);
    for (uint32_t v = 0; v < nbursts * 16; v++) { buf[v*2] = (uint32_t)a1; buf[v*2+1] = (uint32_t)(a1 >> 32); }
    __sync_synchronize();

    ok &= run_tile(r, buf, phys, nbursts, W2a, 1, hw, sw, &cyc); tot_cyc += cyc;
    for (int k = 0; k < 8; k++) h2[k] = hw[k];
    ok &= run_tile(r, buf, phys, nbursts, W2b, 1, hw, sw, &cyc); tot_cyc += cyc;
    for (int k = 0; k < 8; k++) h2[8 + k] = hw[k];
    uint64_t a2 = pack_vec16(h2, 8);
    for (uint32_t v = 0; v < nbursts * 16; v++) { buf[v*2] = (uint32_t)a2; buf[v*2+1] = (uint32_t)(a2 >> 32); }
    __sync_synchronize();

    ok &= run_tile(r, buf, phys, nbursts, W3, 0, hw, sw, &cyc); tot_cyc += cyc;
    double dt_mlp = now_us() - t0;
    printf("[MLP 16->16->16->8] %s  hw_cyc=%u  wall=%.1f us  (%.0f inf/s)  logits=[%d,%d,%d,%d]\n",
           ok ? "EXACT" : "FAIL", tot_cyc, dt_mlp, 1e6 / dt_mlp, hw[0], hw[1], hw[2], hw[3]);
    total_ok &= ok;

    /* 2. MobileNet PW1x1 block: 16 -> 16 (ReLU) -> 8 */
    for (uint32_t i = 0; i < nbursts * 32; i++) buf[i] = 0x3377AA55u ^ (i * 3266489917u);
    __sync_synchronize();
    uint64_t PW1[8], PW2[8], PW3[8];
    for (int k = 0; k < 8; k++) { PW1[k] = gen_w(100 + k); PW2[k] = gen_w(110 + k); PW3[k] = gen_w(120 + k); }
    tot_cyc = 0; ok = 1; t0 = now_us();
    ok &= run_tile(r, buf, phys, nbursts, PW1, 1, hw, sw, &cyc); tot_cyc += cyc;
    for (int k = 0; k < 8; k++) h1[k] = hw[k];
    ok &= run_tile(r, buf, phys, nbursts, PW2, 1, hw, sw, &cyc); tot_cyc += cyc;
    for (int k = 0; k < 8; k++) h1[8 + k] = hw[k];
    uint64_t apw = pack_vec16(h1, 8);
    for (uint32_t v = 0; v < nbursts * 16; v++) { buf[v*2] = (uint32_t)apw; buf[v*2+1] = (uint32_t)(apw >> 32); }
    __sync_synchronize();
    ok &= run_tile(r, buf, phys, nbursts, PW3, 1, hw, sw, &cyc); tot_cyc += cyc;
    double dt_pw = now_us() - t0;
    printf("[MobileNet PW1x1  ] %s  hw_cyc=%u  wall=%.1f us  (%.0f inf/s)  out=[%d,%d,%d,%d]\n",
           ok ? "EXACT" : "FAIL", tot_cyc, dt_pw, 1e6 / dt_pw, hw[0], hw[1], hw[2], hw[3]);
    total_ok &= ok;

    /* 3. LSTM Cell (4 gates i, f, g, o x 8 units = 32 gate outputs) */
    uint64_t WG[4][8];
    for (int g = 0; g < 4; g++) for (int k = 0; k < 8; k++) WG[g][k] = gen_w(200 + g * 10 + k);
    tot_cyc = 0; ok = 1; t0 = now_us();
    int32_t gate_out[4][8];
    for (int g = 0; g < 4; g++) {
        ok &= run_tile(r, buf, phys, nbursts, WG[g], 0, hw, sw, &cyc);
        tot_cyc += cyc;
        for (int k = 0; k < 8; k++) gate_out[g][k] = hw[k];
    }
    double c_next = 0.0, h_next = 0.0;
    for (int k = 0; k < 8; k++) {
        double gi = 1.0 / (1.0 + exp(-(double)gate_out[0][k] / 2000.0));
        double gf = 1.0 / (1.0 + exp(-(double)gate_out[1][k] / 2000.0));
        double gg = tanh((double)gate_out[2][k] / 2000.0);
        double go = 1.0 / (1.0 + exp(-(double)gate_out[3][k] / 2000.0));
        double c = gf * 0.5 + gi * gg;
        c_next += c;
        h_next += go * tanh(c);
    }
    double dt_lstm = now_us() - t0;
    printf("[LSTM Cell (ifgo) ] %s  hw_cyc=%u  wall=%.1f us  (%.0f steps/s)  sum_c=%.4f sum_h=%.4f\n",
           ok ? "EXACT" : "FAIL", tot_cyc, dt_lstm, 1e6 / dt_lstm, c_next, h_next);
    total_ok &= ok;

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(buf, sz); close(dfd);
    return total_ok ? 0 : 1;
}
