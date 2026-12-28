#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#define GP0_BASE          0x40000000UL
#define MAP_SIZE          4096UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

int main(void) {
    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0) { perror("GET_PHYS"); return 1; }
    if (ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) { perror("GET_SIZE"); return 1; }
    uint32_t *buf = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (buf == MAP_FAILED) { perror("mmap dma"); return 1; }

    /* Fill 64 KiB coherent DDR3 buffer with deterministic pattern + SW checksum */
    uint32_t words = (uint32_t)(sz / 4);
    uint32_t sw_lo = 0, sw_hi = 0;
    for (uint32_t i = 0; i < words; i += 2) {
        uint32_t lo = 0xA5000001u + i * 2654435761u;
        uint32_t hi = 0x5A000003u ^ (i * 40503u);
        buf[i]     = lo;
        buf[i + 1] = hi;
        sw_lo = ((sw_lo << 1) | (sw_lo >> 31)) ^ lo;
        sw_hi ^= hi;
    }
    __sync_synchronize();

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) { perror("mmap gp0"); return 1; }

    printf("Design ID : 0x%08X\n", r[0x00 / 4]);
    printf("DMA Phys  : 0x%08llX (%llu bytes)\n", (unsigned long long)phys, (unsigned long long)sz);

    uint32_t bursts = (uint32_t)(sz / 128);
    r[0x04 / 4] = (uint32_t)phys;
    r[0x08 / 4] = bursts;
    r[0x0C / 4] = 1; /* start */
    while ((r[0x10 / 4] & 2) == 0) {}

    uint32_t st    = r[0x10 / 4];
    uint32_t cyc   = r[0x14 / 4];
    uint32_t beats = r[0x18 / 4];
    uint32_t hw_lo = r[0x1C / 4];
    uint32_t hw_hi = r[0x20 / 4];
    printf("Status    : 0x%08X (err=%u)\n", st, (st >> 2) & 1);
    printf("Beats     : %u/%u (expected %u)\n", beats, bursts * 16, bursts * 16);
    printf("Cycles    : %u (%.2f bytes/cyc)\n", cyc, cyc ? (double)sz / cyc : 0.0);
    printf("CSum LO   : hw=0x%08X sw=0x%08X (%s)\n", hw_lo, sw_lo, hw_lo == sw_lo ? "EXACT" : "DIFF");
    printf("CSum HI   : hw=0x%08X sw=0x%08X (%s)\n", hw_hi, sw_hi, hw_hi == sw_hi ? "EXACT" : "DIFF");

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(buf, sz); close(dfd);
    return 0;
}
