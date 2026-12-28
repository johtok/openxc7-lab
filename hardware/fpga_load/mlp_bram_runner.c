#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

/*
 * Fast BRAM-Overlay Runner for ebaz_hp01_mxfp4_mlp_bram (0xEBA20052)
 * Loads ANY compiled `.ebaz` payload (weights + biases + shape + inputs) in <100 us
 * and executes all images autonomously at full speed — ZERO bitstream rebuilds!
 */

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
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebaz>\n", argv[0]); return 1; }
    setvbuf(stdout, NULL, _IONBF, 0);

    FILE *fp = fopen(argv[1], "rb");
    if (!fp) { perror("fopen"); return 1; }
    fseek(fp, 0, SEEK_END);
    long fsz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    uint8_t *blob = malloc((size_t)fsz);
    if (fread(blob, 1, (size_t)fsz, fp) != (size_t)fsz) { perror("fread"); return 1; }
    fclose(fp);
    if (memcmp(blob, "EBAZMLP1", 8) != 0) { fprintf(stderr, "Bad magic\n"); return 1; }

    const uint32_t *hdr = (const uint32_t *)(blob + 8);
    uint32_t k0_m = hdr[0], k1_m = hdr[1], k2_m = hdr[2];
    uint32_t g0_m = hdr[3], g1_m = hdr[4];
    uint32_t sh1  = hdr[5], sh2  = hdr[6], n_steps = hdr[7];
    uint32_t nb0  = hdr[8], nb1  = hdr[9], nb2 = hdr[10];
    uint32_t n_imgs = hdr[11], k0_tiles = hdr[12];
    const uint8_t *p = blob + 8 + 13 * 4;
    const uint64_t *w_rows = (const uint64_t *)p; p += (size_t)n_steps * 8 * 8;
    const int16_t *b0 = (const int16_t *)p; p += (size_t)nb0 * 2;
    const int16_t *b1 = (const int16_t *)p; p += (size_t)nb1 * 2;
    const int16_t *b2 = (const int16_t *)p; p += (size_t)nb2 * 2;
    const uint64_t *x_in = (const uint64_t *)p; p += (size_t)n_imgs * k0_tiles * 8;
    const uint8_t *y_gt = p;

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

    /* 1. Upload weights + biases + layer shape over GP0 (<100 us!) */
    double tl0 = now_us();
    r[0x28 / 4] = (k2_m << 16) | (k1_m << 8) | k0_m;
    r[0x2C / 4] = (sh2 << 20) | (sh1 << 16) | (g1_m << 8) | g0_m;
    for (uint32_t s = 0; s < n_steps; s++) {
        r[0x24 / 4] = s;
        for (int lane = 0; lane < 8; lane++) {
            uint64_t w = w_rows[s * 8 + lane];
            r[(0x40 + lane * 8) / 4] = (uint32_t)(w & 0xFFFFFFFFu);
            r[(0x44 + lane * 8) / 4] = (uint32_t)(w >> 32);
        }
    }
    for (uint32_t i = 0; i < nb0; i++) { r[0x30 / 4] = i;       r[0x34 / 4] = (uint32_t)(int32_t)b0[i]; }
    for (uint32_t i = 0; i < nb1; i++) { r[0x30 / 4] = 64u + i; r[0x34 / 4] = (uint32_t)(int32_t)b1[i]; }
    for (uint32_t i = 0; i < nb2; i++) { r[0x30 / 4] = 128u + i; r[0x34 / 4] = (uint32_t)(int32_t)b2[i]; }
    double dt_load_us = now_us() - tl0;

    uint64_t *x_buf = (uint64_t *)(base + 0x0000);
    uint64_t *y_buf = (uint64_t *)(base + 0x8000);
    memcpy(x_buf, x_in, (size_t)n_imgs * k0_tiles * 8);
    memset(y_buf, 0, (size_t)n_imgs * 8);
    __sync_synchronize();

    /* 2. Run 50 timed inferences back-to-back */
    const int ITERS = 50;
    double t0 = now_us();
    uint32_t last_cyc = 0, last_done = 0, st = 0;
    for (int it = 0; it < ITERS; it++) {
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + 0x8000);
        r[0x1C / 4] = n_imgs;
        r[0x20 / 4] = n_imgs * k0_tiles;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
        st = r[0x10 / 4];
        last_cyc = r[0x14 / 4];
        last_done = r[0x18 / 4];
    }
    double dt_us = (now_us() - t0) / ITERS;
    __sync_synchronize();

    uint64_t *y_loc = malloc((size_t)n_imgs * 8);
    memcpy(y_loc, y_buf, (size_t)n_imgs * 8);
    int correct = 0;
    for (uint32_t i = 0; i < n_imgs; i++)
        if ((int)(y_loc[i] & 0xFu) == y_gt[i]) correct++;

    printf("[%s] ID=0x%08X load=%.1f us st=0x%X imgs=%u/%u acc=%d/%u (%.2f%%) hw_cyc=%u wall=%.1f us (%.0f img/s)\n",
           argv[1], r[0x00 / 4], dt_load_us, st, last_done, n_imgs, correct, n_imgs,
           100.0 * correct / n_imgs, last_cyc, dt_us, n_imgs * 1e6 / dt_us);
    free(y_loc); free(blob);
    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return (last_done == n_imgs) ? 0 : 1;
}
