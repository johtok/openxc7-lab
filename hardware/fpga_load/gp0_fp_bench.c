#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE 0x40000000UL
#define MAP_SIZE 4096UL
#define N_BLK    2000

static const int8_t E2M1_X2[16] = {
    0, 1, 2, 3, 4, 6, 8, 12,
    0, -1, -2, -3, -4, -6, -8, -12
};

int main(void) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) { perror("open"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, GP0_BASE);
    if (r == MAP_FAILED) { perror("mmap"); close(fd); return 1; }

    printf("Design ID : 0x%08X\n", r[0x00 / 4]);
    int match = 0;
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);

    uint32_t state = 0x13579BDFu;
    for (int i = 0; i < N_BLK; i++) {
        state = state * 1664525u + 1013904223u;
        uint32_t alo = state;
        state = state * 1664525u + 1013904223u;
        uint32_t ahi = state;
        state = state * 1664525u + 1013904223u;
        uint32_t blo = state;
        state = state * 1664525u + 1013904223u;
        uint32_t bhi = state;
        uint8_t ea = (uint8_t)(120 + (i & 15));
        uint8_t eb = (uint8_t)(135 - (i & 15));

        int32_t sw_sum = 0;
        for (int k = 0; k < 8; k++) {
            sw_sum += E2M1_X2[(alo >> (4 * k)) & 0xF] * E2M1_X2[(blo >> (4 * k)) & 0xF];
            sw_sum += E2M1_X2[(ahi >> (4 * k)) & 0xF] * E2M1_X2[(bhi >> (4 * k)) & 0xF];
        }
        int32_t sw_exp = (int32_t)ea + (int32_t)eb - 256;

        r[0x04 / 4] = (uint32_t)ea | ((uint32_t)eb << 8);
        r[0x08 / 4] = alo;
        r[0x0C / 4] = ahi;
        r[0x10 / 4] = blo;
        r[0x14 / 4] = bhi;
        r[0x18 / 4] = 1;
        while ((r[0x1C / 4] & 1) == 0) {}
        int32_t hw_sum = (int32_t)r[0x20 / 4];
        int32_t hw_exp = (int32_t)r[0x24 / 4];
        if (hw_sum == sw_sum && hw_exp == sw_exp) match++;
        else if (i < 3)
            printf("  MISMATCH i=%d hw=(%d,%d) sw=(%d,%d)\n", i, hw_sum, hw_exp, sw_sum, sw_exp);
    }

    clock_gettime(CLOCK_MONOTONIC, &t1);
    double sec = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) * 1e-9;
    printf("Bit-exact : %d/%d (16 MAC/blk = %d MXFP4 MACs)\n", match, N_BLK, N_BLK * 16);
    printf("HW cycles : %u\n", r[0x28 / 4]);
    printf("Elapsed   : %.2f ms (%.0f blk/s = %.2f MMAC/s)\n",
           sec * 1e3, N_BLK / sec, (N_BLK * 16.0) / (sec * 1e6));

    munmap((void *)r, MAP_SIZE);
    close(fd);
    return 0;
}
