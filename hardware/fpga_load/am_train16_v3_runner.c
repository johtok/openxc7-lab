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
#define EXPECT_ID 0xEBA200D2U
#define N_IN 784
#define N_HID 32
#define N_OUT 10
#define N_GRP (N_HID / 16)
#define SMP_BYTES 792  /* 98 * 8 (pixels) + 8 (label) */

static inline double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec * 1e-6;
}

static uint32_t run_chunk(volatile uint32_t *gp0, uint32_t x_phys, uint32_t n_smp, int train_en,
                          uint32_t *out_cyc, uint32_t *out_st) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = n_smp;
    gp0[0x0C / 4] = (train_en ? 2U : 0U) | 1U;
    uint32_t st = 0;
    for (int spin = 0; spin < 60000000; spin++) {
        st = gp0[0x10 / 4];
        if (st & 2) break;
    }
    *out_st = st;
    *out_cyc = gp0[0x14 / 4];
    return gp0[0x18 / 4];
}

static void pack_samples(uint8_t *dst, const uint8_t *x, const uint8_t *y, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) {
        uint8_t *p = dst + (size_t)i * SMP_BYTES;
        memcpy(p, x + (size_t)i * N_IN, N_IN);
        memset(p + N_IN, 0, 8);
        p[N_IN] = y[i];
    }
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <mnist_train_am.bin> [fclk_mhz] [epochs]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    int epochs = (argc >= 4) ? atoi(argv[3]) : 5;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    char magic[8]; uint32_t hdr[2];
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "EBAZAMTR", 8) != 0 || fread(hdr, 4, 2, f) != 2) {
        fprintf(stderr, "bad header\n"); return 1;
    }
    uint32_t n_tr = hdr[0], n_te = hdr[1];
    int16_t *w1 = malloc((size_t)N_HID * N_IN * 2);
    int16_t *w2 = malloc((size_t)N_OUT * N_HID * 2);
    uint8_t *x_tr = malloc((size_t)n_tr * N_IN), *y_tr = malloc(n_tr);
    uint8_t *x_te = malloc((size_t)n_te * N_IN), *y_te = malloc(n_te);
    if (!w1 || !w2 || !x_tr || !y_tr || !x_te || !y_te ||
        fread(w1, 2, N_HID * N_IN, f) != N_HID * N_IN ||
        fread(w2, 2, N_OUT * N_HID, f) != N_OUT * N_HID ||
        fread(x_tr, 1, (size_t)n_tr * N_IN, f) != (size_t)n_tr * N_IN ||
        fread(y_tr, 1, n_tr, f) != n_tr ||
        fread(x_te, 1, (size_t)n_te * N_IN, f) != (size_t)n_te * N_IN ||
        fread(y_te, 1, n_te, f) != n_te) {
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
    const uint32_t CHUNK = 80; /* 80 * 792 = 63,360 B < 65,536 B DMA buffer */

    /* Load W1 (16 lanes) + W2 (addr==0 auto-clears b1 & b2!) */
    for (int l = 0; l < 16; l++) {
        gp0[0x20 / 4] = ((uint32_t)l << 16) | 0;
        for (int g = 0; g < N_GRP; g++) {
            const int16_t *row = w1 + (size_t)(g * 16 + l) * N_IN;
            for (int k = 0; k < N_IN; k++) gp0[0x24 / 4] = (uint16_t)row[k];
        }
    }
    gp0[0x28 / 4] = 0;
    for (int i = 0; i < N_OUT * N_HID; i++) gp0[0x2C / 4] = (uint16_t)w2[i];

    /* Eval init */
    uint32_t ok = 0, cyc = 0, st = 0, tot_inf_cyc = 0;
    for (uint32_t off = 0; off < n_te; off += CHUNK) {
        uint32_t b = (n_te - off < CHUNK) ? (n_te - off) : CHUNK;
        pack_samples(dma, x_te + (size_t)off * N_IN, y_te + off, b);
        ok += run_chunk(gp0, dma_phys, b, 0, &cyc, &st);
        if (!(st & 2) || (st & 4)) { fprintf(stderr, "EVAL FAIL st=0x%x\n", st); return 2; }
        tot_inf_cyc += cyc;
    }
    printf("ID=0x%08X fclk=%.2fMHz n_tr=%u n_te=%u init_acc=%u/%u (%.2f%%) inf=%.1f cyc/img (%.2f us/img)\n",
           gp0[0], fclk_mhz, n_tr, n_te, ok, n_te, 100.0 * ok / n_te,
           (double)tot_inf_cyc / n_te, ((double)tot_inf_cyc / n_te) / fclk_mhz);

    /* Autonomous DMA-streamed training epochs! */
    double t_all = now_ms();
    uint64_t tot_cyc = 0;
    for (int ep = 1; ep <= epochs; ep++) {
        double t0 = now_ms();
        uint64_t ep_cyc = 0;
        for (uint32_t off = 0; off < n_tr; off += CHUNK) {
            uint32_t b = (n_tr - off < CHUNK) ? (n_tr - off) : CHUNK;
            pack_samples(dma, x_tr + (size_t)off * N_IN, y_tr + off, b);
            run_chunk(gp0, dma_phys, b, 1, &cyc, &st);
            if (!(st & 2) || (st & 4)) { fprintf(stderr, "TRAIN FAIL ep=%d off=%u st=0x%x\n", ep, off, st); return 2; }
            ep_cyc += cyc;
        }
        double dt_ms = now_ms() - t0;
        tot_cyc += ep_cyc;
        ok = 0;
        for (uint32_t off = 0; off < n_te; off += CHUNK) {
            uint32_t b = (n_te - off < CHUNK) ? (n_te - off) : CHUNK;
            pack_samples(dma, x_te + (size_t)off * N_IN, y_te + off, b);
            ok += run_chunk(gp0, dma_phys, b, 0, &cyc, &st);
        }
        printf("  ep %d: test_acc=%u/%u (%.2f%%)  ep_kernel=%.1f ms  ep_e2e=%.1f ms  (%.0f smp/s e2e, %.0f smp/s k)\n",
               ep, ok, n_te, 100.0 * ok / n_te,
               (double)ep_cyc / (fclk_mhz * 1000.0), dt_ms,
               n_tr / (dt_ms * 1e-3), n_tr / ((double)ep_cyc / (fclk_mhz * 1e6)));
        fflush(stdout);
    }
    printf("DONE total_e2e=%.1f ms total_kernel=%.1f ms\n",
           now_ms() - t_all, (double)tot_cyc / (fclk_mhz * 1000.0));
    return 0;
}
