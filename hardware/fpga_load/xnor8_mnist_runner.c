#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <mnist_xnor8.exnor> [iters]\n", argv[0]); return 1; }
    int ITERS = (argc >= 3) ? atoi(argv[2]) : 20;
    setvbuf(stdout, NULL, _IONBF, 0);

    FILE *fp = fopen(argv[1], "rb");
    if (!fp) { perror("fopen"); return 1; }
    fseek(fp, 0, SEEK_END);
    long fsz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    uint8_t *blob = malloc((size_t)fsz);
    if (fread(blob, 1, (size_t)fsz, fp) != (size_t)fsz) { perror("fread"); return 1; }
    fclose(fp);
    if (memcmp(blob, "EBAZXNR8", 8) != 0) { fprintf(stderr, "Bad magic\n"); return 1; }

    const uint32_t *hdr = (const uint32_t *)(blob + 8);
    uint32_t n_steps = hdr[0], n_imgs = hdr[1], k_words = hdr[2];
    const uint8_t *p = blob + 8 + 16;
    const uint64_t *w_rows = (const uint64_t *)p; p += (size_t)n_steps * 8 * 8;
    const int16_t *pt1 = (const int16_t *)p; p += 128 * 2;
    const int16_t *pt2 = (const int16_t *)p; p += 64 * 2;
    const int16_t *b3  = (const int16_t *)p; p += 16 * 2;
    const uint64_t *x_in = (const uint64_t *)p; p += (size_t)n_imgs * k_words * 8;
    const uint8_t *y_gt = p;

    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) return 1;
    uint8_t *base = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (base == MAP_FAILED) return 1;

    uint32_t n_batches = n_imgs / 2u;
    uint32_t bytes_per_batch = 2u * k_words * 8u + 8u;
    uint32_t max_b = (uint32_t)((sz - 4096ULL) / bytes_per_batch);
    if (max_b > n_batches) max_b = n_batches;
    size_t y_off = (((size_t)max_b * 2u * k_words * 8u) + 4095UL) & ~4095UL;

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) return 1;

    /* 1. Upload weights (0x40..0x7C, auto-inc w_slot on 0x7C!) + thresholds */
    double tl0 = now_us();
    r[0x24 / 4] = 0u;
    for (uint32_t s = 0; s < n_steps; s++) {
        for (int lane = 0; lane < 8; lane++) {
            uint64_t w = w_rows[s * 8 + lane];
            r[(0x40 + lane * 8) / 4] = (uint32_t)(w & 0xFFFFFFFFu);
            r[(0x44 + lane * 8) / 4] = (uint32_t)(w >> 32);
        }
    }
    r[0x28 / 4] = 0u;
    for (int i = 0; i < 128; i++) r[0x2C / 4] = (uint32_t)(int32_t)pt1[i];
    for (int i = 0; i < 64; i++)  r[0x2C / 4] = (uint32_t)(int32_t)pt2[i];
    for (int i = 0; i < 16; i++)  r[0x2C / 4] = (uint32_t)(int32_t)b3[i];
    double dt_load_us = now_us() - tl0;

    uint64_t *x_buf = (uint64_t *)(base + 0x0000);
    uint64_t *y_buf = (uint64_t *)(base + y_off);

    int correct = 0;
    uint32_t st = 0;
    for (uint32_t boff = 0; boff < n_batches; boff += max_b) {
        uint32_t bc = (boff + max_b <= n_batches) ? max_b : (n_batches - boff);
        memcpy(x_buf, x_in + (size_t)boff * 2u * k_words, (size_t)bc * 2u * k_words * 8u);
        memset(y_buf, 0, (size_t)bc * 8u);
        __sync_synchronize();
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = bc;
        r[0x20 / 4] = bc * 2u * k_words;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
        st = r[0x10 / 4];
        __sync_synchronize();
        for (uint32_t b = 0; b < bc; b++) {
            uint64_t w = y_buf[b];
            for (int m = 0; m < 2; m++)
                if ((int)((w >> (m * 16)) & 0xFu) == y_gt[(boff + b) * 2u + m]) correct++;
        }
    }

    memcpy(x_buf, x_in, (size_t)max_b * 2u * k_words * 8u);
    __sync_synchronize();
    double t0 = now_us();
    uint32_t last_cyc = 0;
    for (int it = 0; it < ITERS; it++) {
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = max_b;
        r[0x20 / 4] = max_b * 2u * k_words;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
        last_cyc = r[0x14 / 4];
    }
    double dt_us = (now_us() - t0) / ITERS;

    double tb0 = now_us();
    uint32_t b1_cyc = 0;
    for (int it = 0; it < 50; it++) {
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = 1u;
        r[0x20 / 4] = 2u * k_words;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
        b1_cyc = r[0x14 / 4];
    }
    double dt_b1 = (now_us() - tb0) / 50.0;

    uint32_t t_imgs = max_b * 2u;
    printf("[%s] ID=0x%08X load=%.1f us st=0x%X acc=%d/%u (%.2f%%) hw_cyc=%u b=%u:%.2f us (%.0f img/s, eq_1000=%.2f us) b=2:%.2f us (%u cyc)\n",
           argv[1], r[0x00 / 4], dt_load_us, st, correct, n_imgs,
           100.0 * correct / n_imgs, last_cyc, t_imgs, dt_us, t_imgs * 1e6 / dt_us,
           dt_us * (1000.0 / t_imgs), dt_b1, b1_cyc);
    free(blob);
    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return 0;
}
