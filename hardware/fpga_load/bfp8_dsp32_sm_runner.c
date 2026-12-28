#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE          0x40000000u
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static uint32_t run_chunk(volatile uint32_t *gp0, uint32_t x_phys, uint32_t y_phys,
                          uint32_t n_imgs, uint32_t total_beats, uint32_t *out_cyc) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = y_phys;
    gp0[0x1C / 4] = n_imgs;
    gp0[0x20 / 4] = total_beats;
    gp0[0x0C / 4] = 1;
    uint32_t st = 0;
    int guard = 0;
    while (guard++ < 50000000) {
        st = gp0[0x10 / 4];
        if ((st & 0x2) && !(st & 0x1)) break;
    }
    if (out_cyc) *out_cyc = gp0[0x14 / 4];
    return st;
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebfp8d64>\n", argv[0]); return 1; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("open model"); return 1; }
    char magic[8];
    uint32_t h[8];
    if (fread(magic, 1, 8, f) != 8 || fread(h, 4, 8, f) != 8) { fprintf(stderr, "short header\n"); return 1; }
    if (memcmp(magic, "EBAZBF83", 8) != 0) { fprintf(stderr, "bad magic\n"); return 1; }
    uint32_t n_slots = h[0], l2_base = h[1], k_reg = h[2], g_reg = h[3];
    uint32_t bpi_m1 = h[4], n_imgs = h[5], bpi = h[6], x_bytes = h[7];

    int32_t biases[272];
    uint32_t *weights = malloc(n_slots * 16 * 4);
    uint8_t *x_all = malloc(x_bytes);
    uint8_t *y_all = malloc(n_imgs);
    if (!weights || !x_all || !y_all) { fprintf(stderr, "oom\n"); return 1; }
    if (fread(biases, 4, 272, f) != 272 ||
        fread(weights, 4, n_slots * 16, f) != n_slots * 16 ||
        fread(x_all, 1, x_bytes, f) != x_bytes ||
        fread(y_all, 1, n_imgs, f) != n_imgs) { fprintf(stderr, "short read\n"); return 1; }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("/dev/mem"); return 1; }
    volatile uint32_t *gp0 = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0 == MAP_FAILED) { perror("mmap gp0"); return 1; }

    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("/dev/fpga_dma"); return 1; }
    uint64_t phys64 = 0, sz64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz64) < 0) {
        perror("ioctl fpga_dma"); return 1;
    }
    uint32_t dma_phys = (uint32_t)phys64;
    uint32_t dma_sz   = (uint32_t)sz64;
    uint8_t *dma = mmap(NULL, sz64, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (dma == MAP_FAILED) { perror("mmap dma"); return 1; }

    uint32_t id = gp0[0];
    if (id != 0xEBA200B4u) { fprintf(stderr, "unexpected ID=0x%08X (expected 0xEBA200B4)\n", id); return 1; }

    double t0 = now_us();
    gp0[0x28 / 4] = k_reg;
    gp0[0x2C / 4] = g_reg;
    gp0[0x38 / 4] = bpi_m1;
    gp0[0x3C / 4] = l2_base;
    gp0[0x30 / 4] = 0;
    for (int i = 0; i < 272; i++) gp0[0x34 / 4] = (uint32_t)biases[i];
    gp0[0x24 / 4] = 0;
    for (uint32_t s = 0; s < n_slots; s++) {
        for (int w = 0; w < 16; w++) gp0[(0x40 + w * 4) / 4] = weights[s * 16 + w];
    }
    double load_us = now_us() - t0;

    uint32_t img_bytes = bpi * 8;
    uint32_t max_chunk = (dma_sz / (img_bytes + 8));
    if (max_chunk > n_imgs) max_chunk = n_imgs;
    uint32_t y_off = ((max_chunk * img_bytes) + 63u) & ~63u;
    if (y_off + max_chunk * 8 > dma_sz) max_chunk--;

    uint32_t ok = 0, last_st = 0;
    for (uint32_t off = 0; off < n_imgs; off += max_chunk) {
        uint32_t cnt = (off + max_chunk <= n_imgs) ? max_chunk : (n_imgs - off);
        memcpy(dma, x_all + off * img_bytes, cnt * img_bytes);
        __sync_synchronize();
        uint32_t cyc = 0;
        last_st = run_chunk(gp0, dma_phys, dma_phys + y_off, cnt, cnt * bpi, &cyc);
        volatile uint64_t *res = (volatile uint64_t *)(dma + y_off);
        for (uint32_t i = 0; i < cnt; i++) {
            if ((uint8_t)(res[i] & 0xFu) == y_all[off + i]) ok++;
        }
    }

    printf("[%s] ID=0x%08X load=%.1f us st=0x%x acc=%u/%u (%.2f%%)",
           argv[1], id, load_us, last_st, ok, n_imgs, 100.0 * ok / n_imgs);

    uint32_t bs[] = {1, 2, 4, 8, 16, 32, 64, 128};
    for (int bi = 0; bi < 8; bi++) {
        uint32_t b = bs[bi];
        if (b * img_bytes + 64 + b * 8 <= dma_sz) {
            uint32_t byo = ((b * img_bytes) + 63u) & ~63u;
            memcpy(dma, x_all, b * img_bytes);
            __sync_synchronize();
            uint32_t cyc = 0;
            run_chunk(gp0, dma_phys, dma_phys + byo, b, b * bpi, &cyc);
            double best_us = 1e9;
            uint32_t best_cyc = 0;
            for (int r = 0; r < 10; r++) {
                double s = now_us();
                run_chunk(gp0, dma_phys, dma_phys + byo, b, b * bpi, &cyc);
                double dt = now_us() - s;
                if (dt < best_us) { best_us = dt; best_cyc = cyc; }
            }
            printf(" | b=%u:%.2f us(%u)", b, best_us, best_cyc);
        } else {
            uint32_t csz = max_chunk;
            if (csz > b) csz = b;
            uint32_t best_cyc_sum = 0;
            double best_us = 1e9;
            for (int r = 0; r < 5; r++) {
                uint32_t cyc_sum = 0;
                double s = now_us();
                for (uint32_t off = 0; off < b; off += csz) {
                    uint32_t cnt = (off + csz <= b) ? csz : (b - off);
                    uint32_t byo = ((cnt * img_bytes) + 63u) & ~63u;
                    memcpy(dma, x_all + off * img_bytes, cnt * img_bytes);
                    __sync_synchronize();
                    uint32_t cyc = 0;
                    run_chunk(gp0, dma_phys, dma_phys + byo, cnt, cnt * bpi, &cyc);
                    cyc_sum += cyc;
                }
                double dt = now_us() - s;
                if (dt < best_us) { best_us = dt; best_cyc_sum = cyc_sum; }
            }
            printf(" | b=%u:%.2f us(%u*)", b, best_us, best_cyc_sum);
        }
    }
    printf("\n");
    return 0;
}
