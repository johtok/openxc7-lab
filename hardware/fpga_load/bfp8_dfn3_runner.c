#define _GNU_SOURCE
#include <fcntl.h>
#include <math.h>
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
#define EXPECT_ID 0xEBA200C4U

static inline double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static uint32_t run_seqs(volatile uint32_t *gp0, uint32_t x_phys, uint32_t y_phys,
                         uint32_t n_seqs, uint32_t *out_cyc, uint32_t *out_st) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = y_phys;
    gp0[0x1C / 4] = n_seqs;
    gp0[0x20 / 4] = n_seqs * 128U;
    gp0[0x0C / 4] = 1;
    uint32_t st = 0;
    for (int spin = 0; spin < 60000000; spin++) {
        st = gp0[0x10 / 4];
        if (st & 2) break;
    }
    *out_st = st;
    *out_cyc = gp0[0x14 / 4];
    return gp0[0x18 / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebfp8dfn3> [fclk_mhz] [reps]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    int reps = (argc >= 4) ? atoi(argv[3]) : 20;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    char magic[8];
    uint32_t hdr[5];
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "EBAZDFN3", 8) != 0 || fread(hdr, 4, 5, f) != 5) {
        fprintf(stderr, "bad header\n"); return 1;
    }
    uint32_t N = hdr[0], sh_enc = hdr[1], sh_rz = hdr[2], sh_n = hdr[3], sh_g = hdr[4];
    uint32_t weights[128 * 16];
    int32_t biases[192];
    uint32_t luts[256];
    uint8_t *qX = malloc((size_t)N * 1024);
    float *X_f = malloc((size_t)N * 1024 * sizeof(float));
    float *C_f = malloc((size_t)N * 1024 * sizeof(float));
    if (fread(weights, 4, 128 * 16, f) != 128 * 16 ||
        fread(biases, 4, 192, f) != 192 ||
        fread(luts, 4, 256, f) != 256 ||
        fread(qX, 1, (size_t)N * 1024, f) != (size_t)N * 1024 ||
        fread(X_f, 4, (size_t)N * 1024, f) != (size_t)N * 1024 ||
        fread(C_f, 4, (size_t)N * 1024, f) != (size_t)N * 1024) {
        fprintf(stderr, "short read\n"); return 1;
    }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    int dfd = open("/dev/fpga_dma", O_RDWR | O_SYNC);
    uint64_t phys64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0) { perror("FPGA_DMA_GET_PHYS"); return 1; }
    uint32_t dma_phys = (uint32_t)phys64;
    uint8_t *dma = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);

    gp0[0x2C / 4] = (sh_g << 12) | (sh_n << 8) | (sh_rz << 4) | sh_enc;
    gp0[0x24 / 4] = 0;
    for (uint32_t s = 0; s < 128; s++)
        for (int l = 0; l < 16; l++)
            gp0[(0x80 + l * 4) / 4] = weights[s * 16 + l];
    gp0[0x30 / 4] = 0;
    for (int i = 0; i < 192; i++) gp0[0x34 / 4] = (uint32_t)biases[i];
    gp0[0x38 / 4] = 0;
    for (int i = 0; i < 256; i++) gp0[0x3C / 4] = luts[i];

    uint32_t y_off = 32 * 1024;
    double sig_pow = 0, in_err = 0, out_err = 0;
    uint32_t tot_cyc = 0;
    for (uint32_t s = 0; s < N; s++) {
        memcpy(dma, qX + (size_t)s * 1024, 1024);
        uint32_t cyc = 0, st = 0;
        uint32_t fd = run_seqs(gp0, dma_phys, dma_phys + y_off, 1, &cyc, &st);
        if (fd != 32 || !(st & 2) || (st & 4)) {
            fprintf(stderr, "FAIL seq=%u fd=%u st=0x%x cyc=%u\n", s, fd, st, cyc); return 2;
        }
        tot_cyc += cyc;
        uint8_t *m = dma + y_off;
        for (int i = 0; i < 1024; i++) {
            float c = C_f[s * 1024 + i];
            float x = X_f[s * 1024 + i];
            float est = x * ((float)m[i] / 127.0f);
            sig_pow += c * c;
            in_err  += (c - x) * (c - x);
            out_err += (c - est) * (c - est);
        }
    }
    double in_snr = 10.0 * log10(sig_pow / (in_err + 1e-9));
    double out_snr = 10.0 * log10(sig_pow / (out_err + 1e-9));
    double cyc_per_frm = (double)tot_cyc / (N * 32.0);
    printf("ID=0x%08X fclk=%.2fMHz in_snr=%.2f dB -> out_snr=%.2f dB (+%.2f dB) cyc/frm=%.1f (%.2f us/frm, %.0fx RT@10ms)\n",
           gp0[0], fclk_mhz, in_snr, out_snr, out_snr - in_snr, cyc_per_frm,
           cyc_per_frm / fclk_mhz, 10000.0 / (cyc_per_frm / fclk_mhz));

    // Benchmark batch=1..16 sequences (32..512 audio frames)
    int bs[] = {1, 2, 4, 8, 16};
    memcpy(dma, qX, 16 * 1024);
    for (int bi = 0; bi < 5; bi++) {
        uint32_t b = bs[bi], c_min = 0xFFFFFFFFU, cyc = 0, st = 0;
        double e2e_min = 1e18;
        for (int r = 0; r < reps; r++) {
            double t0 = now_us();
            run_seqs(gp0, dma_phys, dma_phys + y_off, b, &cyc, &st);
            double dt = now_us() - t0;
            if (cyc < c_min) c_min = cyc;
            if (dt < e2e_min) e2e_min = dt;
        }
        double frm_us = c_min / (fclk_mhz * b * 32.0);
        printf("  seqs=%2u (%3u frms)  kernel=%6.2f us (%5.2f us/frm)  e2e=%6.2f us  [%u cyc]\n",
               b, b * 32, c_min / fclk_mhz, frm_us, e2e_min, c_min);
    }
    return 0;
}
