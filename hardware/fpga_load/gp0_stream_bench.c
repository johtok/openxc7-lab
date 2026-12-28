// Tier 1 #9: Minimal ARMv7 Linux /dev/mem benchmark for M_AXI_GP0 -> bram_stream_harness.
// Cross-compile with: arm-linux-gnueabihf-gcc -O2 -static -o gp0_stream_bench gp0_stream_bench.c
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE 0x40000000UL
#define MAP_SIZE 4096UL
#define DEPTH    256

int main(void) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *regs = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, GP0_BASE);
    if (regs == MAP_FAILED) { perror("mmap"); close(fd); return 1; }

    printf("Design ID : 0x%08X\n", regs[0x00 / 4]);
    printf("Version   : 0x%08X\n", regs[0x04 / 4]);

    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    regs[0x08 / 4] = 0x2; // reset
    regs[0x08 / 4] = 0x0;
    for (int i = 0; i < DEPTH; i++)
        regs[0x18 / 4] = 0x10000001u + (uint32_t)(i * 7);
    regs[0x08 / 4] = 0x1; // start stream
    while ((regs[0x0C / 4] & 0x2) == 0) {}
    clock_gettime(CLOCK_MONOTONIC, &t1);

    double sec = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) * 1e-9;
    double mbps = ((DEPTH * 4.0) / (1024.0 * 1024.0)) / sec;
    printf("Cycles    : %u\n", regs[0x10 / 4]);
    printf("Checksum  : 0x%08X\n", regs[0x1C / 4]);
    printf("Elapsed   : %.3f ms (%.2f MiB/s)\n", sec * 1e3, mbps);
    munmap((void *)regs, MAP_SIZE);
    close(fd);
    return 0;
}
