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
    if (argc < 2) { fprintf(stderr, "Usage: %s <model.ebfp8>\n", argv[0]); return 1; }
    setvbuf(stdout, NULL, _IONBF, 0);

    FILE *fp = fopen(argv[1], "rb");
    if (!fp) { perror("fopen"); return 1; }
    fseek(fp, 0, SEEK_END);
    long fsz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    uint8_t *blob = malloc((size_t)fsz);
    if (fread(blob, 1, (size_t)fsz, fp) != (size_t)fsz) { perror("fread"); return 1; }
    fclose(fp);
    if (memcmp(blob, "EBAZBF81", 8) != 0) { fprintf(stderr, "Bad magic\n"); return 1; }

    const uint32_t *hdr = (const uint32_t *)(blob + 8);
    uint32_t k0_m = hdr[0], k1_m = hdr[1], k2_m = hdr[2];
    uint32_t g0_m = hdr[3], g1_m = hdr[4];
    uint32_t sh1  = hdr[5], sh2  = hdr[6], n_steps = hdr[7];
    uint32_t n_imgs = hdr[8], bpi = hdr[9];
    uint32_t nb0 = hdr[10], nb1 = hdr[11], nb2 = hdr[12];
    const uint8_t *p = blob + 8 + 13 * 4;
    const uint32_t *w_rows = (const uint32_t *)p; p += (size_t)n_steps * 8 * 4;
    const int32_t *b0 = (const int32_t *)p; p += (size_t)nb0 * 4;
    const int32_t *b1 = (const int32_t *)p; p += (size_t)nb1 * 4;
    const int32_t *b2 = (const int32_t *)p; p += (size_t)nb2 * 4;
    const uint64_t *x_in = (const uint64_t *)p; p += (size_t)n_imgs * bpi * 8;
    const uint8_t *y_gt = p;

    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) return 1;
    uint8_t *base = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (base == MAP_FAILED) return 1;

    uint32_t bytes_per_img = bpi * 8u + 8u;
    uint32_t chunk = (uint32_t)((sz - 4096ULL) / bytes_per_img);
    if (chunk > n_imgs) chunk = n_imgs;
    size_t y_off = (((size_t)chunk * bpi * 8u) + 4095UL) & ~4095UL;

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) return 1;

    double tl0 = now_us();
    r[0x28 / 4] = (k2_m << 16) | (k1_m << 8) | k0_m;
    r[0x2C / 4] = (sh2 << 20) | (sh1 << 16) | (g1_m << 8) | g0_m;
    r[0x38 / 4] = bpi - 1u;
    r[0x24 / 4] = 0u;
    for (uint32_t s = 0; s < n_steps; s++)
        for (int lane = 0; lane < 8; lane++)
            r[(0x40 + lane * 4) / 4] = w_rows[s * 8 + lane];
    r[0x30 / 4] = 0u;   for (uint32_t i = 0; i < nb0; i++) r[0x34 / 4] = (uint32_t)b0[i];
    r[0x30 / 4] = 128u; for (uint32_t i = 0; i < nb1; i++) r[0x34 / 4] = (uint32_t)b1[i];
    r[0x30 / 4] = 256u; for (uint32_t i = 0; i < nb2; i++) r[0x34 / 4] = (uint32_t)b2[i];
    double dt_load = now_us() - tl0;

    uint64_t *x_buf = (uint64_t *)(base + 0x0000);
    uint64_t *y_buf = (uint64_t *)(base + y_off);

    int correct = 0;
    uint32_t st = 0;
    for (uint32_t off = 0; off < n_imgs; off += chunk) {
        uint32_t cnt = (off + chunk <= n_imgs) ? chunk : (n_imgs - off);
        memcpy(x_buf, x_in + (size_t)off * bpi, (size_t)cnt * bpi * 8u);
        memset(y_buf, 0, (size_t)cnt * 8u);
        __sync_synchronize();
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + y_off);
        r[0x1C / 4] = cnt;
        r[0x20 / 4] = cnt * bpi;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 50000000u) {}
        st = r[0x10 / 4];
        __sync_synchronize();
        for (uint32_t i = 0; i < cnt; i++)
            if ((int)(y_buf[i] & 0xFu) == y_gt[off + i]) correct++;
    }

    printf("[%s] ID=0x%08X load=%.1f us st=0x%X acc=%d/%u (%.2f%%)",
           argv[1], r[0x00 / 4], dt_load, st, correct, n_imgs, 100.0 * correct / n_imgs);

    const uint32_t batches[] = {1, 2, 4, 8, 16, 32};
    for (int bi = 0; bi < 6; bi++) {
        uint32_t b = batches[bi];
        if (b > chunk) continue;
        memcpy(x_buf, x_in, (size_t)b * bpi * 8u);
        __sync_synchronize();
        int ITERS = 50;
        double t0 = now_us();
        uint32_t cyc = 0;
        for (int it = 0; it < ITERS; it++) {
            r[0x04 / 4] = (uint32_t)(phys + 0x0000);
            r[0x08 / 4] = (uint32_t)(phys + y_off);
            r[0x1C / 4] = b;
            r[0x20 / 4] = b * bpi;
            r[0x0C / 4] = 1u;
            uint32_t polls = 0;
            while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
            cyc = r[0x14 / 4];
        }
        printf(" | b=%u:%.2f us(%u)", b, (now_us() - t0) / ITERS, cyc);
    }
    printf("\n");
    free(blob);
    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return 0;
}
