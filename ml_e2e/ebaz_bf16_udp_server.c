/*
 * Low-latency UDP offload server for EBAZ4205 Native BF16 overlays
 * (0xEBA200C6 digits 64->32->16->10 & 0xEBA200C9 full MNIST 784->64->32->10).
 *
 * Eliminates TCP handshake/ACK/Nagle overhead; single recvfrom/sendto per call.
 *   cmd=1 (PING):  [1, 0, 0, 0] -> replies [ID, 0, 0, 0]
 *   cmd=2 (LOAD):  [2, slot_start, slot_count, 0] + u16[slot_count * 16] (chunked <= 32 slots/pkt)
 *   cmd=4 (CFG):   [4, k_reg, g_reg, bpi_m1] + [l2_base, l3_base, anc_reg] + biases[112](i32)
 *   cmd=3 (INFER): [3, seq, n_imgs, K0] + u16[n_imgs * K0] (fits single UDP MTU for small b)
 *                  replies [hw_cyc, st, n_imgs, seq] + preds[n_imgs](u8)
 */
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static inline double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

#define GP0_BASE          0x40000000u
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)

int main(int argc, char **argv) {
    int port = (argc > 1) ? atoi(argv[1]) : 5557;

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("/dev/mem"); return 1; }
    volatile uint32_t *gp0 = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0 == MAP_FAILED) { perror("mmap gp0"); return 1; }

    int dfd = open("/dev/fpga_dma", O_RDWR | O_SYNC);
    if (dfd < 0) { perror("/dev/fpga_dma"); return 1; }
    uint64_t phys64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0) { perror("FPGA_DMA_GET_PHYS"); return 1; }
    uint32_t dma_phys = (uint32_t)phys64;
    uint8_t *dma = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (dma == MAP_FAILED) { perror("mmap dma"); return 1; }

    uint32_t id = gp0[0];
    if (id != 0xEBA200C6u && id != 0xEBA200C9u) {
        fprintf(stderr, "Unexpected overlay ID 0x%08X\n", id);
        return 1;
    }

    int srv = socket(AF_INET, SOCK_DGRAM, 0);
    int buf_sz = 1 << 20;
    setsockopt(srv, SOL_SOCKET, SO_RCVBUF, &buf_sz, sizeof(buf_sz));
    setsockopt(srv, SOL_SOCKET, SO_SNDBUF, &buf_sz, sizeof(buf_sz));
    struct sockaddr_in addr, cli;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons((uint16_t)port);
    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) < 0) { perror("bind"); return 1; }
    fprintf(stderr, "ebaz_bf16_udp_server ready on :%d (ID=0x%08X)\n", port, id);

    uint8_t rx[65536], tx[4128];
    for (;;) {
        socklen_t clen = sizeof(cli);
        ssize_t n = recvfrom(srv, rx, sizeof(rx), 0, (struct sockaddr *)&cli, &clen);
        if (n < 16) continue;
        uint32_t hdr[4];
        memcpy(hdr, rx, 16);
        uint32_t cmd = hdr[0], a0 = hdr[1], a1 = hdr[2], a2 = hdr[3];
        uint32_t rep[4] = {0, 0, 0, 0};

        if (cmd == 1) {
            rep[0] = gp0[0];
            sendto(srv, rep, 16, 0, (struct sockaddr *)&cli, clen);
        } else if (cmd == 4 && n >= 16 + 12 + 112 * 4) {
            uint32_t meta[3];
            int32_t biases[112];
            memcpy(meta, rx + 16, 12);
            memcpy(biases, rx + 28, sizeof(biases));
            gp0[0x28 / 4] = a0;
            gp0[0x2C / 4] = a1;
            gp0[0x38 / 4] = a2;
            gp0[0x3C / 4] = meta[0];
            gp0[0x40 / 4] = meta[1];
            gp0[0x44 / 4] = meta[2];
            gp0[0x30 / 4] = 0;
            for (int i = 0; i < 112; i++) gp0[0x34 / 4] = (uint32_t)biases[i];
            sendto(srv, rep, 16, 0, (struct sockaddr *)&cli, clen);
        } else if (cmd == 2 && n >= 16 + (ssize_t)a1 * 32) {
            const uint16_t *w = (const uint16_t *)(rx + 16);
            gp0[0x24 / 4] = a0;
            for (uint32_t s = 0; s < a1; s++)
                for (int l = 0; l < 16; l++)
                    gp0[(0x80 + l * 4) / 4] = w[s * 16 + l];
            rep[0] = a0; rep[1] = a1;
            sendto(srv, rep, 16, 0, (struct sockaddr *)&cli, clen);
        } else if (cmd == 3) {
            uint32_t seq = a0, n_imgs = a1, K0 = a2, bpi = K0 / 4;
            if (n_imgs > 64 || n < 16 + (ssize_t)n_imgs * K0 * 2) continue;
            uint32_t y_off = n_imgs * K0 * 2;
            memcpy(dma, rx + 16, y_off);
            gp0[0x04 / 4] = dma_phys;
            gp0[0x08 / 4] = dma_phys + y_off;
            gp0[0x1C / 4] = n_imgs;
            gp0[0x20 / 4] = n_imgs * bpi;
            gp0[0x0C / 4] = 1;
            uint32_t st = 0;
            for (int spin = 0; spin < 40000000; spin++) {
                st = gp0[0x10 / 4];
                if ((st & 2) && !(st & 1)) break;
            }
            rep[0] = gp0[0x14 / 4]; rep[1] = st; rep[2] = n_imgs; rep[3] = seq;
            memcpy(tx, rep, 16);
            volatile uint64_t *out = (volatile uint64_t *)(dma + y_off);
            for (uint32_t i = 0; i < n_imgs; i++) tx[16 + i] = (uint8_t)(out[i] & 0xF);
            sendto(srv, tx, 16 + n_imgs, 0, (struct sockaddr *)&cli, clen);
        } else if (cmd == 5) {
            // Resident run: a0=reps (b=1 inferences), a1=K0 (uses DMA buffer already loaded by cmd=3/6)
            uint32_t reps = a0, K0 = a1, bpi = K0 / 4;
            if (reps > 100000) reps = 100000;
            uint32_t y_off = 32 * K0 * 2;
            uint32_t tot_cyc = 0;
            double t0 = now_us();
            for (uint32_t r = 0; r < reps; r++) {
                gp0[0x04 / 4] = dma_phys;
                gp0[0x08 / 4] = dma_phys + y_off;
                gp0[0x1C / 4] = 1;
                gp0[0x20 / 4] = bpi;
                gp0[0x0C / 4] = 1;
                uint32_t st = 0;
                for (int spin = 0; spin < 1000000; spin++) {
                    st = gp0[0x10 / 4];
                    if ((st & 2) && !(st & 1)) break;
                }
                tot_cyc += gp0[0x14 / 4];
            }
            double e2e_us = now_us() - t0;
            rep[0] = tot_cyc;
            rep[1] = (uint32_t)(e2e_us + 0.5);
            rep[2] = reps;
            rep[3] = ((volatile uint64_t *)(dma + y_off))[0] & 0xF;
            sendto(srv, rep, 16, 0, (struct sockaddr *)&cli, clen);
        }
    }
    return 0;
}
