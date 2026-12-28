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
#define EXPECT_ID 0xEBA200CDU

static inline double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static uint32_t run_imgs(volatile uint32_t *gp0, uint32_t x_phys, uint32_t y_phys,
                         uint32_t n_imgs, uint32_t *out_cyc, uint32_t *out_st) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = y_phys;
    gp0[0x1C / 4] = n_imgs;
    gp0[0x20 / 4] = n_imgs * 64U;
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
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebfp8vit> [fclk_mhz] [reps]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    int reps = (argc >= 4) ? atoi(argv[3]) : 10;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    char magic[8];
    uint32_t hdr[7];
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "EBAZVIT1", 8) != 0 || fread(hdr, 4, 7, f) != 7) {
        fprintf(stderr, "bad header\n"); return 1;
    }
    uint32_t N = hdr[0];
    uint32_t sh_q = hdr[1], sh_k = hdr[2], sh_v = hdr[3], sh_s = hdr[4], sh_o = hdr[5], sh_res = hdr[6];

    uint32_t weights[72 * 16];
    uint32_t pos_words[128];
    int32_t ibc[10];
    uint8_t exp_lut[256];
    uint8_t *qX = malloc((size_t)N * 512);
    uint8_t *y  = malloc((size_t)N);
    if (!qX || !y ||
        fread(weights, 4, 72 * 16, f) != 72 * 16 ||
        fread(pos_words, 4, 128, f) != 128 ||
        fread(ibc, 4, 10, f) != 10 ||
        fread(exp_lut, 1, 256, f) != 256 ||
        fread(qX, 1, (size_t)N * 512, f) != (size_t)N * 512 ||
        fread(y, 1, (size_t)N, f) != (size_t)N) {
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

    uint32_t sh_word = (sh_q << 0) | (sh_k << 4) | (sh_v << 8) | (sh_s << 12) | (sh_o << 16) | (sh_res << 20);
    gp0[0x2C / 4] = sh_word;
    gp0[0x24 / 4] = 0;
    for (uint32_t s = 0; s < 72; s++)
        for (int l = 0; l < 16; l++)
            gp0[(0x80 + l * 4) / 4] = weights[s * 16 + l];
    gp0[0x30 / 4] = 0;
    for (int i = 0; i < 10; i++) gp0[0x34 / 4] = (uint32_t)ibc[i];
    gp0[0x38 / 4] = 0;
    for (int i = 0; i < 256; i++) gp0[0x3C / 4] = (uint32_t)exp_lut[i];
    gp0[0x40 / 4] = 0;
    for (int i = 0; i < 128; i++) gp0[0x44 / 4] = pos_words[i];

    // Full accuracy verify in chunks of 32 images (16 KB X, 256 B Y)
    uint32_t y_off = 32 * 1024;
    uint32_t correct = 0, tot_cyc = 0;
    for (uint32_t off = 0; off < N; off += 32) {
        uint32_t b = (N - off < 32) ? (N - off) : 32;
        memcpy(dma, qX + (size_t)off * 512, (size_t)b * 512);
        uint32_t cyc = 0, st = 0;
        uint32_t done_n = run_imgs(gp0, dma_phys, dma_phys + y_off, b, &cyc, &st);
        if (done_n != b || !(st & 2) || (st & 4)) {
            fprintf(stderr, "FAIL off=%u b=%u done=%u st=0x%x cyc=%u\n", off, b, done_n, st, cyc); return 2;
        }
        tot_cyc += cyc;
        uint64_t *out = (uint64_t *)(dma + y_off);
        for (uint32_t i = 0; i < b; i++) {
            uint8_t pred = (uint8_t)(out[i] & 0xF);
            if (pred == y[off + i]) correct++;
        }
    }
    double cyc_per_img = (double)tot_cyc / N;
    printf("ID=0x%08X fclk=%.2fMHz acc=%u/%u (%.2f%%) cyc/img=%.1f (%.2f us/img, %.0f img/s)\n",
           gp0[0], fclk_mhz, correct, N, 100.0 * correct / N,
           cyc_per_img, cyc_per_img / fclk_mhz, 1e6 / (cyc_per_img / fclk_mhz));

    // Benchmark batch=1..32 images
    int bs[] = {1, 2, 4, 8, 16, 32};
    memcpy(dma, qX, 32 * 512);
    for (int bi = 0; bi < 6; bi++) {
        uint32_t b = bs[bi], c_min = 0xFFFFFFFFU, cyc = 0, st = 0;
        double e2e_min = 1e18;
        for (int r = 0; r < reps; r++) {
            double t0 = now_us();
            run_imgs(gp0, dma_phys, dma_phys + y_off, b, &cyc, &st);
            double dt = now_us() - t0;
            if (cyc < c_min) c_min = cyc;
            if (dt < e2e_min) e2e_min = dt;
        }
        printf("  b=%2u  kernel=%7.2f us (%5.2f us/img)  e2e=%7.2f us  [%u cyc]\n",
               b, c_min / fclk_mhz, c_min / (fclk_mhz * b), e2e_min, c_min);
    }
    return 0;
}
