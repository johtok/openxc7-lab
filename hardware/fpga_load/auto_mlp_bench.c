#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "auto_mlp_test.h"

/*
 * Autonomous 3-Layer Digits MLP (64->32->16->10) Runner on EBAZ4205 (0xEBA2004B)
 *   - 1 single GP0 start write classifies ALL 360 handwritten digit images!
 *   - ZERO ARM CPU work between layers, ZERO floats, ZERO DSP48E1!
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

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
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

    uint64_t *x_buf = (uint64_t *)(base + 0x0000);
    uint64_t *y_buf = (uint64_t *)(base + 0x8000);
    memcpy(x_buf, AUTO_X, AUTO_N_TEST * 4 * sizeof(uint64_t));
    memset(y_buf, 0, AUTO_N_TEST * sizeof(uint64_t));
    __sync_synchronize();

    const int ITERS = 50;
    double t0 = now_us();
    uint32_t last_cyc = 0, last_done = 0, st = 0;
    for (int it = 0; it < ITERS; it++) {
        r[0x04 / 4] = (uint32_t)(phys + 0x0000);
        r[0x08 / 4] = (uint32_t)(phys + 0x8000);
        r[0x1C / 4] = AUTO_N_TEST;
        r[0x20 / 4] = AUTO_N_TEST * 4;
        r[0x0C / 4] = 1u;
        uint32_t polls = 0;
        while ((r[0x10 / 4] & 2u) == 0 && ++polls < 5000000u) {}
        st = r[0x10 / 4];
        last_cyc = r[0x14 / 4];
        last_done = r[0x18 / 4];
    }
    double dt_us = (now_us() - t0) / ITERS;
    __sync_synchronize();

    uint64_t y_local[AUTO_N_TEST];
    memcpy(y_local, y_buf, AUTO_N_TEST * sizeof(uint64_t));
    int correct = 0;
    for (int i = 0; i < AUTO_N_TEST; i++) {
        int pred = (int)(y_local[i] & 0xFu);
        if (pred == AUTO_Y[i]) correct++;
    }
    printf("AUTO 3-Layer MLP (ID=0x%08X): st=0x%X imgs=%u/%d acc=%d/%d (%.2f%%) hw_cyc=%u wall=%.1f us (%.0f img/s)\n",
           r[0x00 / 4], st, last_done, AUTO_N_TEST, correct, AUTO_N_TEST,
           100.0 * correct / AUTO_N_TEST, last_cyc, dt_us, AUTO_N_TEST * 1e6 / dt_us);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(base, sz); close(dfd);
    return (last_done == AUTO_N_TEST && correct >= 340) ? 0 : 1;
}
