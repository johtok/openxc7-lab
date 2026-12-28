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

/* Exact E2M1 x2 (signed Q.1 integer values: 0,1,2,3,4,6,8,12) */
static int32_t e2m1_x2(uint8_t code) {
    static const int32_t lut[8] = {0, 1, 2, 3, 4, 6, 8, 12};
    int32_t v = lut[code & 7];
    return (code & 8) ? -v : v;
}

int main(void) {
    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0) { perror("GET_PHYS"); return 1; }
    if (ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) { perror("GET_SIZE"); return 1; }
    uint32_t *buf = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (buf == MAP_FAILED) { perror("mmap dma"); return 1; }

    /* Fill 64 KiB coherent DDR3 buffer with deterministic E2M1 nibbles */
    uint32_t words = (uint32_t)(sz / 4);
    for (uint32_t i = 0; i < words; i += 2) {
        buf[i]     = 0xA5123456u + i * 2654435761u;
        buf[i + 1] = 0x5ACDEF01u ^ (i * 40503u);
    }
    __sync_synchronize();

    /* Compute exact software golden result matching HP0 (even 128B) x HP1 (odd 128B) */
    uint32_t bursts = (uint32_t)(sz / 128);
    uint32_t pair_bursts = bursts / 2;
    int32_t  sw_acc = 0;
    uint32_t sw_csum_a = 0, sw_csum_b = 0;
    for (uint32_t b = 0; b < pair_bursts; b++) {
        uint32_t off_a = (b * 2) * 32;       /* 128B = 32 uint32 words */
        uint32_t off_b = (b * 2 + 1) * 32;
        for (uint32_t beat = 0; beat < 16; beat++) {
            uint64_t av = (uint64_t)buf[off_a + beat * 2] | ((uint64_t)buf[off_a + beat * 2 + 1] << 32);
            uint64_t bv = (uint64_t)buf[off_b + beat * 2] | ((uint64_t)buf[off_b + beat * 2 + 1] << 32);
            sw_csum_a ^= (uint32_t)av;
            sw_csum_b ^= (uint32_t)bv;
            for (int k = 0; k < 16; k++) {
                sw_acc += e2m1_x2((uint8_t)((av >> (4 * k)) & 0xF))
                        * e2m1_x2((uint8_t)((bv >> (4 * k)) & 0xF));
            }
        }
    }

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) { perror("mmap gp0"); return 1; }

    setvbuf(stdout, NULL, _IONBF, 0);
    printf("Design ID : 0x%08X\n", r[0x00 / 4]);
    printf("DMA Phys  : 0x%08llX (%llu bytes, %u pairs)\n",
           (unsigned long long)phys, (unsigned long long)sz, pair_bursts * 16);

    r[0x04 / 4] = (uint32_t)phys;
    r[0x08 / 4] = bursts;
    r[0x0C / 4] = 1; /* start */
    uint32_t polls = 0;
    while ((r[0x10 / 4] & 2) == 0 && ++polls < 5000000u) {}

    uint32_t st     = r[0x10 / 4];
    uint32_t cyc    = r[0x14 / 4];
    uint32_t pairs  = r[0x18 / 4];
    int32_t  hw_acc = (int32_t)r[0x1C / 4];
    uint32_t hw_ca  = r[0x20 / 4];
    uint32_t hw_cb  = r[0x24 / 4];
    printf("Status    : 0x%08X (err=%u)\n", st, (st >> 2) & 1);
    printf("Pairs     : %u/%u (%u exact MXFP4 MACs)\n", pairs, pair_bursts * 16, pairs * 16);
    printf("Cycles    : %u (%.2f bytes/cyc, %.2f OP/cyc)\n",
           cyc, cyc ? (double)sz / cyc : 0.0, cyc ? (double)(pairs * 32) / cyc : 0.0);
    printf("CSum A    : hw=0x%08X sw=0x%08X (%s)\n", hw_ca, sw_csum_a, hw_ca == sw_csum_a ? "EXACT" : "DIFF");
    printf("CSum B    : hw=0x%08X sw=0x%08X (%s)\n", hw_cb, sw_csum_b, hw_cb == sw_csum_b ? "EXACT" : "DIFF");
    printf("ACC_OUT   : hw=%d sw=%d (%s)\n", hw_acc, sw_acc, hw_acc == sw_acc ? "EXACT" : "DIFF");

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(buf, sz); close(dfd);
    return (hw_acc == sw_acc && hw_ca == sw_csum_a && hw_cb == sw_csum_b) ? 0 : 2;
}
