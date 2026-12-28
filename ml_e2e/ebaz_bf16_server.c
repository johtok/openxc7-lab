/*
 * Persistent TCP offload server for EBAZ4205 Native BF16 overlays
 * (0xEBA200C6 digits 64->32->16->10 & 0xEBA200C9 full MNIST 784->64->32->10).
 *
 * Protocol (little-endian):
 *   Request header: uint32 cmd, uint32 a0, uint32 a1, uint32 a2
 *   cmd=1 (PING):  replies [ID, 0, 0, 0]
 *   cmd=2 (LOAD):  a0=total_slots, a1=bpi_m1, a2=0
 *                  body: k_reg(u32), g_reg(u32), l2_base(u32), l3_base(u32), anc_reg(u32),
 *                        biases[112](i32), weights[total_slots*16](u16)
 *                  replies [0, 0, 0, 0]
 *   cmd=3 (INFER): a0=n_imgs, a1=K0, a2=0
 *                  body: x_bf16[n_imgs * K0](u16)
 *                  replies [hw_cyc, st, n_imgs, 0] + preds[n_imgs](u8)
 */
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>

#define GP0_BASE          0x40000000u
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)

static int read_all(int fd, void *buf, size_t n) {
    uint8_t *p = buf;
    while (n > 0) {
        ssize_t r = recv(fd, p, n, 0);
        if (r <= 0) return -1;
        p += r;
        n -= (size_t)r;
    }
    return 0;
}

static int write_all(int fd, const void *buf, size_t n) {
    const uint8_t *p = buf;
    while (n > 0) {
        ssize_t r = send(fd, p, n, 0);
        if (r <= 0) return -1;
        p += r;
        n -= (size_t)r;
    }
    return 0;
}

int main(int argc, char **argv) {
    int port = (argc > 1) ? atoi(argv[1]) : 5556;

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
        fprintf(stderr, "Unexpected overlay ID 0x%08X (need 0xEBA200C6 or 0xEBA200C9)\n", id);
        return 1;
    }

    int srv = socket(AF_INET, SOCK_STREAM, 0);
    int opt = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons((uint16_t)port);
    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) < 0 || listen(srv, 4) < 0) {
        perror("bind/listen"); return 1;
    }
    fprintf(stderr, "ebaz_bf16_server ready on :%d (ID=0x%08X, phys=0x%08X)\n", port, id, dma_phys);

    uint16_t *wbuf = malloc(4096 * 16 * sizeof(uint16_t));
    uint16_t *xbuf = malloc(64 * 1024 * sizeof(uint16_t));
    uint8_t  *pbuf = malloc(4096);

    for (;;) {
        int cli = accept(srv, NULL, NULL);
        if (cli < 0) continue;
        int nd = 1;
        setsockopt(cli, IPPROTO_TCP, TCP_NODELAY, &nd, sizeof(nd));
        for (;;) {
            uint32_t hdr[4];
            if (read_all(cli, hdr, sizeof(hdr)) < 0) break;
            uint32_t cmd = hdr[0], a0 = hdr[1], a1 = hdr[2];
            uint32_t rep[4] = {0, 0, 0, 0};
            if (cmd == 1) {
                rep[0] = gp0[0];
                if (write_all(cli, rep, sizeof(rep)) < 0) break;
            } else if (cmd == 2) {
                uint32_t meta[5];
                int32_t biases[112];
                if (read_all(cli, meta, sizeof(meta)) < 0 ||
                    read_all(cli, biases, sizeof(biases)) < 0 ||
                    read_all(cli, wbuf, (size_t)a0 * 16 * 2) < 0) break;
                gp0[0x28 / 4] = meta[0];
                gp0[0x2C / 4] = meta[1];
                gp0[0x38 / 4] = a1;
                gp0[0x3C / 4] = meta[2];
                gp0[0x40 / 4] = meta[3];
                gp0[0x44 / 4] = meta[4];
                gp0[0x24 / 4] = 0;
                for (uint32_t s = 0; s < a0; s++)
                    for (int l = 0; l < 16; l++)
                        gp0[(0x80 + l * 4) / 4] = wbuf[s * 16 + l];
                gp0[0x30 / 4] = 0;
                for (int i = 0; i < 112; i++) gp0[0x34 / 4] = (uint32_t)biases[i];
                if (write_all(cli, rep, sizeof(rep)) < 0) break;
            } else if (cmd == 3) {
                uint32_t n_imgs = a0, K0 = a1, bpi = K0 / 4;
                if (n_imgs > 64) n_imgs = 64;
                if (read_all(cli, xbuf, (size_t)n_imgs * K0 * 2) < 0) break;
                uint32_t max_chunk = 60000 / (K0 * 2);
                if (max_chunk > 32) max_chunk = 32;
                uint32_t tot_cyc = 0, last_st = 0;
                for (uint32_t off = 0; off < n_imgs; off += max_chunk) {
                    uint32_t cnt = (n_imgs - off < max_chunk) ? (n_imgs - off) : max_chunk;
                    uint32_t y_off = cnt * K0 * 2;
                    memcpy(dma, xbuf + (size_t)off * K0, y_off);
                    gp0[0x04 / 4] = dma_phys;
                    gp0[0x08 / 4] = dma_phys + y_off;
                    gp0[0x1C / 4] = cnt;
                    gp0[0x20 / 4] = cnt * bpi;
                    gp0[0x0C / 4] = 1;
                    uint32_t st = 0;
                    for (int spin = 0; spin < 40000000; spin++) {
                        st = gp0[0x10 / 4];
                        if ((st & 2) && !(st & 1)) break;
                    }
                    last_st = st;
                    tot_cyc += gp0[0x14 / 4];
                    volatile uint64_t *out = (volatile uint64_t *)(dma + y_off);
                    for (uint32_t i = 0; i < cnt; i++) pbuf[off + i] = (uint8_t)(out[i] & 0xF);
                }
                // Single coalesced response write (eliminates TCP delayed-ACK RTT!)
                uint8_t out_pkt[16 + 4096];
                rep[0] = tot_cyc; rep[1] = last_st; rep[2] = n_imgs; rep[3] = 0;
                memcpy(out_pkt, rep, 16);
                memcpy(out_pkt + 16, pbuf, n_imgs);
                if (write_all(cli, out_pkt, 16 + n_imgs) < 0) break;
            } else {
                rep[0] = 0xFFFFFFFFu;
                if (write_all(cli, rep, sizeof(rep)) < 0) break;
            }
        }
        close(cli);
    }
    return 0;
}
