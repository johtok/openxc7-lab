#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE 0x40000000UL
#define MAP_SIZE 4096UL
#define N_INF    10000

static int32_t sw_infer(const int8_t x[8], int32_t out[4]) {
    static const int8_t W[4][8] = {
        { 12,  9, -7, -6, 10, -8,  5, -4},
        {-11, 13,  8, -5, -9,  7,  6, -3},
        {  6,-10, 14,  9, -7, -5, -8, 11},
        { -8, -7, -9, 12,  6, 10,-11,  9},
    };
    int32_t best = 0, bv = -1;
    for (int c = 0; c < 4; c++) {
        int32_t s = 0;
        for (int j = 0; j < 8; j++) s += (int32_t)x[j] * (int32_t)W[c][j];
        out[c] = (s < 0) ? 0 : s;
        if (out[c] > bv) { bv = out[c]; best = c; }
    }
    return best;
}

static uint32_t pack4(int8_t a, int8_t b, int8_t c, int8_t d) {
    return ((uint32_t)(uint8_t)a) | ((uint32_t)(uint8_t)b << 8) |
           ((uint32_t)(uint8_t)c << 16) | ((uint32_t)(uint8_t)d << 24);
}

int main(void) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) { perror("open"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, GP0_BASE);
    if (r == MAP_FAILED) { perror("mmap"); close(fd); return 1; }

    printf("Design ID : 0x%08X\n", r[0x00 / 4]);
    int match = 0;
    struct timespec t0, t1, t2;

    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (int i = 0; i < N_INF; i++) {
        int8_t x[8];
        for (int j = 0; j < 8; j++) x[j] = (int8_t)(((i * 13 + j * 7) & 0x3F) - 32);
        int32_t sw_y[4];
        int32_t sw_c = sw_infer(x, sw_y);
        r[0x04 / 4] = pack4(x[0], x[1], x[2], x[3]);
        r[0x08 / 4] = pack4(x[4], x[5], x[6], x[7]);
        r[0x0C / 4] = 1;
        while ((r[0x10 / 4] & 1) == 0) {}
        int32_t hw_c = (int32_t)r[0x14 / 4];
        int32_t hw_y0 = (int32_t)r[0x18 / 4];
        int32_t hw_y1 = (int32_t)r[0x1C / 4];
        int32_t hw_y2 = (int32_t)r[0x20 / 4];
        int32_t hw_y3 = (int32_t)r[0x24 / 4];
        if (hw_c == sw_c && hw_y0 == sw_y[0] && hw_y1 == sw_y[1] && hw_y2 == sw_y[2] && hw_y3 == sw_y[3])
            match++;
    }
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double hw_sec = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) * 1e-9;
    printf("Bit-exact : %d/%d\n", match, N_INF);
    printf("HW cyc    : %u\n", r[0x28 / 4]);
    printf("HW+GP0    : %.2f ms (%.0f inf/s, includes SW verify)\n", hw_sec * 1e3, N_INF / hw_sec);

    // Pure SW timing
    volatile int32_t sink = 0;
    clock_gettime(CLOCK_MONOTONIC, &t1);
    for (int i = 0; i < N_INF; i++) {
        int8_t x[8];
        for (int j = 0; j < 8; j++) x[j] = (int8_t)(((i * 13 + j * 7) & 0x3F) - 32);
        int32_t sw_y[4];
        sink += sw_infer(x, sw_y);
    }
    clock_gettime(CLOCK_MONOTONIC, &t2);
    double sw_sec = (t2.tv_sec - t1.tv_sec) + (t2.tv_nsec - t1.tv_nsec) * 1e-9;
    printf("SW A9     : %.2f ms (%.0f inf/s, sink=%d)\n", sw_sec * 1e3, N_INF / sw_sec, (int)sink);

    munmap((void *)r, MAP_SIZE);
    close(fd);
    return 0;
}
