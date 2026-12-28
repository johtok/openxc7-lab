#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE 0x40000000UL
#define GP0_SIZE 0x1000UL
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define EXPECT_ID 0xEBA200C5U

static inline double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static uint32_t run_chunk(volatile uint32_t *gp0, uint32_t x_phys, uint32_t n, int train,
                          uint32_t *out_cyc, uint32_t *out_ok) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x1C / 4] = n;
    gp0[0x20 / 4] = n * 9U;
    gp0[0x0C / 4] = train ? 3U : 1U;
    uint32_t st = 0;
    for (int spin = 0; spin < 60000000; spin++) {
        st = gp0[0x10 / 4];
        if (st & 2) break;
    }
    *out_cyc = gp0[0x14 / 4];
    *out_ok = gp0[0x24 / 4];
    return gp0[0x18 / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <digits_train.bin> [fclk_mhz] [epochs]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    int epochs = (argc >= 4) ? atoi(argv[3]) : 20;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    uint32_t hdr[2];
    if (fread(hdr, 4, 2, f) != 2) { fprintf(stderr, "bad header\n"); return 1; }
    uint32_t N_tr = hdr[0], N_te = hdr[1];
    uint8_t *tr = malloc((size_t)N_tr * 72);
    uint8_t *te = malloc((size_t)N_te * 72);
    if (fread(tr, 1, (size_t)N_tr * 72, f) != (size_t)N_tr * 72 ||
        fread(te, 1, (size_t)N_te * 72, f) != (size_t)N_te * 72) {
        fprintf(stderr, "short read\n"); return 1;
    }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    int dfd = open("/dev/fpga_dma", O_RDWR | O_SYNC);
    uint64_t phys64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0) { perror("FPGA_DMA_GET_PHYS"); return 1; }
    uint32_t dma_phys = (uint32_t)phys64;
    uint8_t *dma = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);

    // Initialize weights autonomously inside the FPGA via LFSR!
    gp0[0x0C / 4] = 4U;
    for (int i = 0; i < 10000; i++) if (gp0[0x10 / 4] & 2) break;

    uint32_t max_chunk = 65536 / 72; // 910 samples
    uint32_t cyc, ok;
    // Eval random init
    memcpy(dma, te, (size_t)N_te * 72);
    run_chunk(gp0, dma_phys, N_te, 0, &cyc, &ok);
    printf("ID=0x%08X fclk=%.2fMHz ep= 0 (LFSR init): test_acc=%u/%u (%.2f%%)\n",
           gp0[0], fclk_mhz, ok, N_te, 100.0 * ok / N_te);

    double t_tot = now_us();
    uint32_t tot_tr_cyc = 0;
    uint8_t *shuf = malloc((size_t)N_tr * 72);
    uint32_t *perm = malloc(sizeof(uint32_t) * N_tr);
    for (uint32_t i = 0; i < N_tr; i++) perm[i] = i;
    uint32_t rng = 0x12345678U;
    for (int ep = 1; ep <= epochs; ep++) {
        for (uint32_t i = N_tr - 1; i > 0; i--) {
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            uint32_t j = rng % (i + 1), t = perm[i]; perm[i] = perm[j]; perm[j] = t;
        }
        for (uint32_t i = 0; i < N_tr; i++) memcpy(shuf + (size_t)i * 72, tr + (size_t)perm[i] * 72, 72);
        uint32_t ep_cyc = 0, ep_ok = 0;
        for (uint32_t off = 0; off < N_tr; off += max_chunk) {
            uint32_t cnt = (N_tr - off < max_chunk) ? (N_tr - off) : max_chunk;
            memcpy(dma, shuf + (size_t)off * 72, (size_t)cnt * 72);
            run_chunk(gp0, dma_phys, cnt, 1, &cyc, &ok);
            ep_cyc += cyc;
            ep_ok += ok;
        }
        tot_tr_cyc += ep_cyc;
        if (ep == 1 || ep == 2 || ep == 5 || ep == 10 || ep == 15 || ep == epochs) {
            memcpy(dma, te, (size_t)N_te * 72);
            run_chunk(gp0, dma_phys, N_te, 0, &cyc, &ok);
            printf("  ep=%2d: train_acc=%5.2f%%  test_acc=%3u/%u (%5.2f%%)  ep_kernel=%5.2f ms (%.2f us/smp)\n",
                   ep, 100.0 * ep_ok / N_tr, ok, N_te, 100.0 * ok / N_te,
                   ep_cyc / (fclk_mhz * 1e3), ep_cyc / (fclk_mhz * N_tr));
        }
    }
    double e2e_ms = (now_us() - t_tot) * 1e-3;
    double ker_ms = tot_tr_cyc / (fclk_mhz * 1e3);
    printf("TOTAL %d epochs (%u samples): kernel=%.2f ms (%.0f smp/s)  e2e=%.2f ms\n",
           epochs, (uint32_t)epochs * N_tr, ker_ms, (epochs * N_tr * 1e3) / ker_ms, e2e_ms);
    return 0;
}
