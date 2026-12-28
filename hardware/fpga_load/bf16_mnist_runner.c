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
#define EXPECT_ID 0xEBA200C9U

static inline double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static uint32_t run_batch(volatile uint32_t *gp0, uint32_t x_phys, uint32_t y_phys,
                          uint32_t n_imgs, uint32_t bpi, uint32_t *out_cyc, uint32_t *out_st) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = y_phys;
    gp0[0x1C / 4] = n_imgs;
    gp0[0x20 / 4] = n_imgs * bpi;
    gp0[0x0C / 4] = 1;
    uint32_t st = 0;
    for (int spin = 0; spin < 40000000; spin++) {
        st = gp0[0x10 / 4];
        if (st & 2) break;
    }
    *out_st = st;
    *out_cyc = gp0[0x14 / 4];
    return gp0[0x18 / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebfp16> [fclk_mhz] [reps]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    int reps = (argc >= 4) ? atoi(argv[3]) : 30;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    char magic[8];
    uint32_t h[12];
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "EBAZBF16", 8) != 0 || fread(h, 4, 12, f) != 12) {
        fprintf(stderr, "bad header\n"); return 1;
    }
    uint32_t N = h[0], K0 = h[1], H1 = h[2], H2 = h[3], g0 = h[4], g1 = h[5];
    uint32_t l2_base = h[6], l3_base = h[7], total_slots = h[8], ea0 = h[9], ea1 = h[10], ea2 = h[11];

    uint16_t *weights = malloc((size_t)total_slots * 16 * 2);
    int32_t biases[112];
    uint16_t *X = malloc((size_t)N * K0 * 2);
    uint8_t *y = malloc(N);
    if (fread(weights, 2, (size_t)total_slots * 16, f) != (size_t)total_slots * 16 ||
        fread(biases, 4, 112, f) != 112 ||
        fread(X, 2, (size_t)N * K0, f) != (size_t)N * K0 ||
        fread(y, 1, N, f) != N) { fprintf(stderr, "short read\n"); return 1; }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    int dfd = open("/dev/fpga_dma", O_RDWR | O_SYNC);
    uint64_t phys64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0) { perror("FPGA_DMA_GET_PHYS"); return 1; }
    uint32_t dma_phys = (uint32_t)phys64;
    uint8_t *dma = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);

    gp0[0x28 / 4] = ((H2 - 1) << 20) | ((H1 - 1) << 10) | (K0 - 1);
    gp0[0x2C / 4] = ((g1 - 1) << 8) | (g0 - 1);
    gp0[0x38 / 4] = (K0 / 4) - 1;
    gp0[0x3C / 4] = l2_base;
    gp0[0x40 / 4] = l3_base;
    gp0[0x44 / 4] = (ea2 << 16) | (ea1 << 8) | ea0;

    gp0[0x24 / 4] = 0;
    for (uint32_t s = 0; s < total_slots; s++)
        for (int l = 0; l < 16; l++)
            gp0[(0x80 + l * 4) / 4] = weights[s * 16 + l];
    gp0[0x30 / 4] = 0;
    for (int i = 0; i < 112; i++) gp0[0x34 / 4] = (uint32_t)biases[i];

    uint32_t bpi = K0 / 4, y_off = 32 * K0 * 2, ok = 0, tot_cyc = 0;
    for (uint32_t off = 0; off < N; off += 32) {
        uint32_t cnt = (N - off < 32) ? (N - off) : 32;
        memcpy(dma, X + (size_t)off * K0, (size_t)cnt * K0 * 2);
        uint32_t cyc = 0, st = 0;
        uint32_t done = run_batch(gp0, dma_phys, dma_phys + y_off, cnt, bpi, &cyc, &st);
        if (done != cnt || !(st & 2) || (st & 4)) {
            fprintf(stderr, "FAIL off=%u done=%u/%u st=0x%x\n", off, done, cnt, st); return 2;
        }
        tot_cyc += cyc;
        volatile uint64_t *out = (volatile uint64_t *)(dma + y_off);
        for (uint32_t i = 0; i < cnt; i++) if ((uint8_t)(out[i] & 0xF) == y[off + i]) ok++;
    }
    double avg_cyc = (double)tot_cyc / N;
    printf("ID=0x%08X fclk=%.2fMHz acc=%u/%u (%.2f%%) avg_cyc=%.1f/img (%.2f us/img)\n",
           gp0[0], fclk_mhz, ok, N, 100.0 * ok / N, avg_cyc, avg_cyc / fclk_mhz);

    int bs[] = {1, 2, 4, 8, 16, 32};
    memcpy(dma, X, 32 * K0 * 2);
    for (int bi = 0; bi < 6; bi++) {
        uint32_t b = bs[bi], c_min = 0xFFFFFFFFU, cyc = 0, st = 0;
        double e2e_min = 1e18;
        for (int r = 0; r < reps; r++) {
            double t0 = now_us();
            run_batch(gp0, dma_phys, dma_phys + y_off, b, bpi, &cyc, &st);
            double dt = now_us() - t0;
            if (cyc < c_min) c_min = cyc;
            if (dt < e2e_min) e2e_min = dt;
        }
        printf("  b=%2u  kernel=%6.2f us  e2e=%6.2f us  [%u cyc]\n",
               b, c_min / fclk_mhz, e2e_min, c_min);
    }
    return 0;
}
