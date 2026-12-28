#define _GNU_SOURCE
#include <errno.h>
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
#define EXPECT_ID 0xEBA200C1U

static inline double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static uint32_t run_batch(volatile uint32_t *gp0, uint32_t x_phys, uint32_t y_phys,
                          uint32_t n_imgs, uint32_t beats_per_img,
                          uint32_t *out_cyc, uint32_t *out_st) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = y_phys;
    gp0[0x1C / 4] = n_imgs;
    gp0[0x20 / 4] = n_imgs * beats_per_img;
    gp0[0x0C / 4] = 1;
    uint32_t st;
    for (int spin = 0; spin < 20000000; spin++) {
        st = gp0[0x10 / 4];
        if (st & 2) break;
    }
    *out_st = st;
    *out_cyc = gp0[0x14 / 4];
    return gp0[0x18 / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <model.ebfp8d32z1> [fclk_mhz] [reps]\n", argv[0]);
        return 1;
    }
    const char *path = argv[1];
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    int reps = (argc >= 4) ? atoi(argv[3]) : 50;

    FILE *f = fopen(path, "rb");
    if (!f) { perror("fopen"); return 1; }
    char magic[8];
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "EBAZBF86", 8) != 0) {
        fprintf(stderr, "bad magic in %s\n", path);
        return 1;
    }
    uint32_t hdr[12], sh[2];
    if (fread(hdr, 4, 12, f) != 12 || fread(sh, 4, 2, f) != 2) {
        fprintf(stderr, "bad header\n"); return 1;
    }
    uint32_t N = hdr[0], K0 = hdr[1], H1 = hdr[2], H2 = hdr[3];
    uint32_t g0 = hdr[4], g1 = hdr[5], k0h = hdr[6], k1h = hdr[7], k2h = hdr[8];
    uint32_t l2_base = hdr[9], l3_base = hdr[10], total_slots = hdr[11];
    uint32_t sh1 = sh[0], sh2 = sh[1];

    uint32_t *weights = malloc((size_t)total_slots * 16 * 4);
    int32_t biases[272];
    uint8_t *X = malloc((size_t)N * K0);
    uint8_t *y = malloc(N);
    if (!weights || !X || !y) { fprintf(stderr, "oom\n"); return 1; }
    if (fread(weights, 4, (size_t)total_slots * 16, f) != (size_t)total_slots * 16 ||
        fread(biases, 4, 272, f) != 272 ||
        fread(X, 1, (size_t)N * K0, f) != (size_t)N * K0 ||
        fread(y, 1, N, f) != N) {
        fprintf(stderr, "short read\n"); return 1;
    }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("/dev/mem"); return 1; }
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0 == MAP_FAILED) { perror("mmap gp0"); return 1; }
    uint32_t id = gp0[0];
    if (id != EXPECT_ID) {
        fprintf(stderr, "ID mismatch: got 0x%08X expected 0x%08X\n", id, EXPECT_ID);
        return 1;
    }

    int dfd = open("/dev/fpga_dma", O_RDWR | O_SYNC);
    if (dfd < 0) { perror("/dev/fpga_dma"); return 1; }
    uint64_t phys64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0) { perror("FPGA_DMA_GET_PHYS"); return 1; }
    uint32_t dma_phys = (uint32_t)phys64;
    uint8_t *dma = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (dma == MAP_FAILED) { perror("mmap dma"); return 1; }

    // Program config + weights + biases
    uint32_t k0s = k0h;
    gp0[0x28 / 4] = ((k0s >> 8) << 24) | ((k2h - 1) << 16) | ((k1h - 1) << 8) | (k0s & 0xFF);
    gp0[0x2C / 4] = (sh2 << 20) | (sh1 << 16) | ((g1 - 1) << 8) | (g0 - 1);
    gp0[0x38 / 4] = (K0 / 8) - 1;
    gp0[0x3C / 4] = l2_base;
    gp0[0x40 / 4] = l3_base;

    gp0[0x24 / 4] = 0;
    for (uint32_t s = 0; s < total_slots; s++) {
        for (int l = 0; l < 16; l++) {
            gp0[(0x80 + l * 4) / 4] = weights[s * 16 + l];
        }
    }
    gp0[0x30 / 4] = 0;
    for (int i = 0; i < 272; i++) gp0[0x34 / 4] = (uint32_t)biases[i];

    // Accuracy check in chunks of 64 images
    uint32_t beats_per_img = K0 / 8;
    uint32_t y_off = 64 * K0;
    uint32_t ok = 0;
    uint32_t tot_cyc = 0;
    for (uint32_t off = 0; off < N; off += 64) {
        uint32_t cnt = (N - off < 64) ? (N - off) : 64;
        memcpy(dma, X + (size_t)off * K0, (size_t)cnt * K0);
        uint32_t cyc = 0, st = 0;
        uint32_t done = run_batch(gp0, dma_phys, dma_phys + y_off, cnt, beats_per_img, &cyc, &st);
        if (done != cnt || !(st & 2) || (st & 4)) {
            fprintf(stderr, "chunk off=%u FAIL done=%u/%u st=0x%x cyc=%u\n", off, done, cnt, st, cyc);
            return 2;
        }
        tot_cyc += cyc;
        volatile uint64_t *out = (volatile uint64_t *)(dma + y_off);
        for (uint32_t i = 0; i < cnt; i++) {
            if ((uint8_t)(out[i] & 0xF) == y[off + i]) ok++;
        }
    }
    double avg_cyc = (double)tot_cyc / N;
    printf("ID=0x%08X fclk=%.2fMHz model=%s acc=%u/%u (%.2f%%) avg_cyc=%.1f/img (%.2f us/img)\n",
           id, fclk_mhz, path, ok, N, 100.0 * ok / N, avg_cyc, avg_cyc / fclk_mhz);

    // Batch latency sweep (b = 1, 2, 4, 8, 16, 32, 64)
    int bs[] = {1, 2, 4, 8, 16, 32, 64};
    memcpy(dma, X, (size_t)64 * K0);
    for (int bi = 0; bi < 7; bi++) {
        uint32_t b = bs[bi];
        uint32_t c_min = 0xFFFFFFFFU, cyc = 0, st = 0;
        double sum_c = 0, e2e_min = 1e18;
        for (int r = 0; r < reps; r++) {
            double t0 = now_us();
            run_batch(gp0, dma_phys, dma_phys + y_off, b, beats_per_img, &cyc, &st);
            double dt = now_us() - t0;
            if (cyc < c_min) c_min = cyc;
            if (dt < e2e_min) e2e_min = dt;
            sum_c += cyc;
        }
        double mean_c = sum_c / reps;
        printf("  b=%2u  kernel=%6.2f us (mean %6.2f)  e2e=%6.2f us  [%u cyc]\n",
               b, c_min / fclk_mhz, mean_c / fclk_mhz, e2e_min, c_min);
    }
    return 0;
}
