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
 * Runner for ebaz_hp01_mxfp4_mlp_mnist (0xEBA20060)
 * Automatically chunks any dataset larger than /dev/fpga_dma into max_imgs-per-call,
 * and measures BOTH full-dataset throughput AND batch=1 single-image latency!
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
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebaz> [iters] [max_imgs]\n", argv[0]); return 1; }
    int ITERS = (argc >= 3) ? atoi(argv[2]) : 10;
    uint32_t MAX_IMGS = (argc >= 4) ? (uint32_t)atoi(argv[3]) : 0u;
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

    uint32_t bytes_per_img = k0_tiles * 8u + 8u;
    uint32_t chunk = (uint32_t)((sz - 4096ULL) / bytes_per_img);
    if (chunk > n_imgs) chunk = n_imgs;
    if (MAX_IMGS > 0 && chunk > MAX_IMGS) chunk = MAX_IMGS;
    if (chunk == 0) { fprintf(stderr, "DMA buf too small for even 1 image\n"); return 1; }
    size_t y_off = (((size_t)chunk * k0_tiles * 8u) + 4095UL) & ~4095UL;
    if (y_off + (size_t)chunk * 8u > sz) chunk = (uint32_t)((sz - y_off) / 8u);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) return 1;

    /* 1. Upload weights (w_slot auto-increments on 0x7C!), biases, and layer shape */
    double tl0 = now_us();
    r[0x28 / 4] = (k2_m << 16) | (k1_m << 8) | k0_m;
    r[0x2C / 4] = (sh2 << 20) | (sh1 << 16) | (g1_m << 8) | g0_m;
    r[0x24 / 4] = 0u;
    for (uint32_t s = 0; s < n_steps; s++) {
        for (int lane = 0; lane < 8; lane++) {
            uint64_t w = w_rows[s * 8 + lane];
            r[(0x40 + lane * 8) / 4] = (uint32_t)(w & 0xFFFFFFFFu);
            r[(0x44 + lane * 8) / 4] = (uint32_t)(w >> 32);
        }
    }
    r[0x30 / 4] = 0u;
    for (uint32_t i = 0; i < nb0; i++) r[0x34 / 4] = (uint32_t)(int32_t)b0[i];
    r[0x30 / 4] = 128u;
    for (uint32_t i = 0; i < nb1; i++) r[0x34 / 4] = (uint32_t)(int32_t)b1[i];
    r[0x30 / 4] = 256u;
    for (uint32_t i = 0; i < nb2; i++) r[0x34 / 4] = (uint32_t)(int32_t)b2[i];
    double dt_load_us = now_us() - tl0;

    uint64_t *x_buf = (uint64_t *)(base + 0x0000);
    uint64_t *y_buf = (uint64_t *)(base + y_off);

    /* 2. Full dataset accuracy + chunked HW cycle total */
    int correct = 0;
    uint32_t total_cyc = 0, total_done = 0, st = 0;
    double t_all = 0.0;
    for (uint32_t off = 0; off < n_imgs; off += chunk) {
        uint32_t cnt = (off + chunk <= n_imgs) ? chunk : (n_imgs - off);
        memcpy(x_buf, x_in + (size_t)off * k0_tiles, (size_t)cnt * k0_tiles * 8u);
        memset(y_buf, 0, (size_t)cnt * 8u);
        __sync_synchronize();
        double tc0 = now_us();
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = cnt;
        r[0x20 / 4] = cnt * k0_tiles;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 50000000u) {}
        t_all += now_us() - tc0;
        st = r[0x10 / 4];
        total_cyc += r[0x14 / 4];
        total_done += r[0x18 / 4];
        __sync_synchronize();
        for (uint32_t i = 0; i < cnt; i++)
            if ((int)(y_buf[i] & 0xFu) == y_gt[off + i]) correct++;
    }

    /* 3. Timed single-chunk throughput (no memcpy) + batch=1 latency */
    uint32_t tcnt = (chunk < n_imgs) ? chunk : n_imgs;
    memcpy(x_buf, x_in, (size_t)tcnt * k0_tiles * 8u);
    __sync_synchronize();
    double t0 = now_us();
    uint32_t last_cyc = 0;
    for (int it = 0; it < ITERS; it++) {
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = tcnt;
        r[0x20 / 4] = tcnt * k0_tiles;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 50000000u) {}
        last_cyc = r[0x14 / 4];
    }
    double dt_chunk = (now_us() - t0) / ITERS;

    double tb0 = now_us();
    uint32_t b1_cyc = 0;
    for (int it = 0; it < 50; it++) {
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = 1u;
        r[0x20 / 4] = k0_tiles;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
        b1_cyc = r[0x14 / 4];
    }
    double dt_b1 = (now_us() - tb0) / 50.0;

    printf("[%s] ID=0x%08X load=%.1f us st=0x%X imgs=%u/%u chunk=%u acc=%d/%u (%.2f%%) hw_cyc=%u b=%u:%.1f us (%.0f img/s) b=1:%.2f us (%u cyc)\n",
           argv[1], r[0x00 / 4], dt_load_us, st, total_done, n_imgs, tcnt, correct, n_imgs,
           100.0 * correct / n_imgs, last_cyc, tcnt, dt_chunk, tcnt * 1e6 / dt_chunk, dt_b1, b1_cyc);
    free(blob);
    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return 0;
}
