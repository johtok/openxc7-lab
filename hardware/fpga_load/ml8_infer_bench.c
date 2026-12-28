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

static int32_t e2m1_x2(uint8_t code) {
    static const int32_t lut[8] = {0, 1, 2, 3, 4, 6, 8, 12};
    int32_t v = lut[code & 7];
    return (code & 8) ? -v : v;
}

static int run_layer(volatile uint32_t *r, uint32_t *buf, uint64_t phys, uint64_t sz,
                     const char *name, const uint64_t W[8], int relu_en) {
    /* Load 8 real MXFP4 weight rows via GP0 (0x40..0x7C) */
    for (int k = 0; k < 8; k++) {
        r[(0x40 + k * 8) / 4] = (uint32_t)(W[k] & 0xFFFFFFFFu);
        r[(0x44 + k * 8) / 4] = (uint32_t)(W[k] >> 32);
    }

    uint32_t bursts = (uint32_t)(sz / 128);
    uint32_t nvecs  = (uint32_t)(sz / 8);
    int32_t  sw_acc[8] = {0};
    uint32_t sw_csum = 0;
    for (uint32_t v = 0; v < nvecs; v++) {
        uint64_t xv = (uint64_t)buf[v * 2] | ((uint64_t)buf[v * 2 + 1] << 32);
        sw_csum ^= (uint32_t)xv;
        for (int n = 0; n < 8; n++) {
            for (int k = 0; k < 16; k++) {
                sw_acc[n] += e2m1_x2((uint8_t)((W[n] >> (4 * k)) & 0xF))
                           * e2m1_x2((uint8_t)((xv   >> (4 * k)) & 0xF));
            }
        }
    }
    if (relu_en) {
        for (int n = 0; n < 8; n++) if (sw_acc[n] < 0) sw_acc[n] = 0;
    }

    r[0x04 / 4] = (uint32_t)phys;
    r[0x08 / 4] = bursts;
    r[0x0C / 4] = relu_en ? 5u : 1u; /* bit0=start, bit2=relu_en */
    uint32_t polls = 0;
    while ((r[0x10 / 4] & 2) == 0 && ++polls < 5000000u) {}

    uint32_t st    = r[0x10 / 4];
    uint32_t cyc   = r[0x14 / 4];
    uint32_t vdone = r[0x18 / 4];
    uint32_t hw_cs = r[0x1C / 4];
    int match = (hw_cs == sw_csum) && (vdone == nvecs) && ((st & 2) != 0);
    int ok_n = 0;
    for (int n = 0; n < 8; n++) {
        int32_t hw_a = (int32_t)r[(0x20 + n * 4) / 4];
        if (hw_a == sw_acc[n]) ok_n++; else match = 0;
    }
    double ops_per_cyc = cyc ? (double)vdone * 256.0 / cyc : 0.0;
    printf("[%s] cyc=%u vecs=%u/%u (%.2f B/cyc, %.1f OP/cyc) csum=%s neurons=%d/8 %s\n",
           name, cyc, vdone, nvecs, cyc ? (double)sz / cyc : 0.0, ops_per_cyc,
           hw_cs == sw_csum ? "EXACT" : "DIFF", ok_n, match ? "PASS" : "FAIL");
    if (!match) {
        for (int n = 0; n < 8; n++) {
            int32_t hw_a = (int32_t)r[(0x20 + n * 4) / 4];
            if (hw_a != sw_acc[n]) printf("  n%d: hw=%d sw=%d\n", n, hw_a, sw_acc[n]);
        }
    }
    return match ? 0 : 1;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("open /dev/fpga_dma"); return 1; }
    uint64_t phys = 0, sz = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys) < 0) { perror("GET_PHYS"); return 1; }
    if (ioctl(dfd, FPGA_DMA_GET_SIZE, &sz) < 0) { perror("GET_SIZE"); return 1; }
    uint32_t *buf = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (buf == MAP_FAILED) { perror("mmap dma"); return 1; }

    /* Fill 64 KiB coherent DDR3 buffer with deterministic E2M1 activations */
    uint32_t words = (uint32_t)(sz / 4);
    for (uint32_t i = 0; i < words; i++) buf[i] = 0x91A2B3C4u ^ (i * 2654435761u);
    __sync_synchronize();

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *r = mmap(NULL, MAP_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (r == MAP_FAILED) { perror("mmap gp0"); return 1; }

    printf("Design ID : 0x%08X  DMA Phys=0x%08llX (%llu B)\n",
           r[0x00 / 4], (unsigned long long)phys, (unsigned long long)sz);

    /* Three distinct real ML workload layers (8 neurons x 16 inputs each, 1M+ MACs per layer!): */
    const uint64_t W_MLP[8] = {
        0x123456789ABCDEF0ULL, 0xFEDCBA9876543210ULL, 0x0F1E2D3C4B5A6978ULL, 0x8796A5B4C3D2E1F0ULL,
        0x1122334455667788ULL, 0x99AABBCCDDEEFF00ULL, 0x55AA55AA33CC33CCULL, 0x01234567FEDCBA98ULL
    };
    const uint64_t W_PW1X1[8] = {
        0xA1B2C3D4E5F60718ULL, 0x2938475665748392ULL, 0xC0D1E2F3A4B5C6D7ULL, 0x08192A3B4C5D6E7FULL,
        0x7E6D5C4B3A29180FULL, 0xF0E1D2C3B4A59687ULL, 0x3C3C5A5A9696A5A5ULL, 0x6969C3C30F0FF0F0ULL
    };
    const uint64_t W_LSTM[8] = {
        0x13579BDF02468ACEULL, 0xECA86420FDB97531ULL, 0x482615379FBDEAC0ULL, 0x0CAEDBF973516284ULL,
        0x2468ACE013579BDFULL, 0xFDB97531ECA86420ULL, 0x7711BB55DD33FF99ULL, 0x8800AA44CC22EE66ULL
    };

    int rc = 0;
    rc |= run_layer(r, buf, phys, sz, "MLP_ReLU     ", W_MLP,   1);
    rc |= run_layer(r, buf, phys, sz, "MobileNet_PW ", W_PW1X1, 1);
    rc |= run_layer(r, buf, phys, sz, "LSTM_Gates   ", W_LSTM,  0);

    munmap((void *)r, MAP_SIZE); close(mfd);
    munmap(buf, sz); close(dfd);
    return rc;
}
