/*
 * Persistent TCP accelerator daemon for EBAZ4205 (0xEBA200B9 / z4_v2).
 * Keeps /dev/mem (GP0) and /dev/fpga_dma mapped so PyTorch/Python can load
 * weights and execute live BFP8 inference batches over Ethernet.
 *
 * Protocol (little-endian):
 *   Request header: uint32 cmd, uint32 a0, uint32 a1, uint32 a2
 *   cmd=1 (PING):   replies [ID, 0, 0, 0]
 *   cmd=2 (LOAD):   a0=n_slots, a1=l2_base, a2=bpi_m1
 *                   body: k_reg(u32), g_reg(u32), biases[272](i32), weights[n_slots*16](u32)
 *                   replies [status=0, load_us_x10, 0, 0]
 *   cmd=3 (INFER):  a0=n_imgs, a1=bpi (beats per img), a2=0
 *                   body: x_sm[n_imgs * bpi * 8] (u8)
 *                   replies [hw_cyc, hw_us_x10, n_imgs, 0] + results[n_imgs](u64)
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
#include <time.h>
#include <unistd.h>

#define GP0_BASE          0x40000000u
#define FPGA_DMA_GET_PHYS _IOR('D', 1, uint64_t)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, uint64_t)

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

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

static uint32_t run_chunk(volatile uint32_t *gp0, uint32_t x_phys, uint32_t y_phys,
                          uint32_t n_imgs, uint32_t total_beats, uint32_t *out_cyc) {
    gp0[0x04 / 4] = x_phys;
    gp0[0x08 / 4] = y_phys;
    gp0[0x1C / 4] = n_imgs;
    gp0[0x20 / 4] = total_beats;
    gp0[0x0C / 4] = 1;
    uint32_t st = 0;
    int guard = 0;
    while (guard++ < 50000000) {
        st = gp0[0x10 / 4];
        if ((st & 0x2) && !(st & 0x1)) break;
    }
    if (out_cyc) *out_cyc = gp0[0x14 / 4];
    return st;
}

int main(int argc, char **argv) {
    int port = (argc > 1) ? atoi(argv[1]) : 5555;

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("/dev/mem"); return 1; }
    volatile uint32_t *gp0 = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0 == MAP_FAILED) { perror("mmap gp0"); return 1; }

    int dfd = open("/dev/fpga_dma", O_RDWR);
    if (dfd < 0) { perror("/dev/fpga_dma"); return 1; }
    uint64_t phys64 = 0, sz64 = 0;
    if (ioctl(dfd, FPGA_DMA_GET_PHYS, &phys64) < 0 || ioctl(dfd, FPGA_DMA_GET_SIZE, &sz64) < 0) {
        perror("ioctl fpga_dma"); return 1;
    }
    uint32_t dma_phys = (uint32_t)phys64;
    uint32_t dma_sz = (uint32_t)sz64;
    uint8_t *dma = mmap(NULL, sz64, PROT_READ | PROT_WRITE, MAP_SHARED, dfd, 0);
    if (dma == MAP_FAILED) { perror("mmap dma"); return 1; }

    int sfd = socket(AF_INET, SOCK_STREAM, 0);
    int yes = 1;
    setsockopt(sfd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons((uint16_t)port);
    if (bind(sfd, (struct sockaddr *)&addr, sizeof(addr)) < 0) { perror("bind"); return 1; }
    if (listen(sfd, 4) < 0) { perror("listen"); return 1; }
    fprintf(stderr, "ebaz_accel_server listening on :%d (ID=0x%08X, DMA=%u B)\n", port, gp0[0], dma_sz);

    uint32_t *wbuf = malloc(2048 * 16 * 4);
    int32_t biases[272];
    uint8_t *xbuf = NULL;
    size_t xbuf_cap = 0;
    uint64_t *ybuf = NULL;
    size_t ybuf_cap = 0;

    for (;;) {
        int cfd = accept(sfd, NULL, NULL);
        if (cfd < 0) continue;
        setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes));
        uint32_t hdr[4];
        while (read_all(cfd, hdr, sizeof(hdr)) == 0) {
            uint32_t cmd = hdr[0], a0 = hdr[1], a1 = hdr[2], a2 = hdr[3];
            uint32_t rep[4] = {0, 0, 0, 0};
            if (cmd == 1) {
                rep[0] = gp0[0];
                if (write_all(cfd, rep, sizeof(rep)) < 0) break;
            } else if (cmd == 2) {
                uint32_t n_slots = a0, l2_base = a1, bpi_m1 = a2;
                uint32_t kg[2];
                if (read_all(cfd, kg, sizeof(kg)) < 0 ||
                    read_all(cfd, biases, sizeof(biases)) < 0 ||
                    n_slots > 2048 ||
                    read_all(cfd, wbuf, (size_t)n_slots * 16 * 4) < 0) break;
                double t0 = now_us();
                gp0[0x28 / 4] = kg[0];
                gp0[0x2C / 4] = kg[1];
                gp0[0x38 / 4] = bpi_m1;
                gp0[0x3C / 4] = l2_base;
                gp0[0x30 / 4] = 0;
                for (int i = 0; i < 272; i++) gp0[0x34 / 4] = (uint32_t)biases[i];
                gp0[0x24 / 4] = 0;
                for (uint32_t s = 0; s < n_slots; s++) {
                    for (int w = 0; w < 16; w++) gp0[(0x40 + w * 4) / 4] = wbuf[s * 16 + w];
                }
                double dt = now_us() - t0;
                rep[0] = 0;
                rep[1] = (uint32_t)(dt * 10.0);
                if (write_all(cfd, rep, sizeof(rep)) < 0) break;
            } else if (cmd == 3) {
                uint32_t n_imgs = a0, bpi = a1;
                uint32_t img_bytes = bpi * 8;
                size_t xlen = (size_t)n_imgs * img_bytes;
                if (xlen > xbuf_cap) { free(xbuf); xbuf = malloc(xlen); xbuf_cap = xlen; }
                if (n_imgs > ybuf_cap) { free(ybuf); ybuf = malloc((size_t)n_imgs * 8); ybuf_cap = n_imgs; }
                if (read_all(cfd, xbuf, xlen) < 0) break;

                uint32_t max_chunk = dma_sz / (img_bytes + 8);
                if (max_chunk == 0) max_chunk = 1;
                uint32_t y_off = ((max_chunk * img_bytes) + 63u) & ~63u;
                if (y_off + max_chunk * 8 > dma_sz) max_chunk--;

                uint32_t cyc_sum = 0;
                double t_hw = 0.0;
                for (uint32_t off = 0; off < n_imgs; off += max_chunk) {
                    uint32_t cnt = (off + max_chunk <= n_imgs) ? max_chunk : (n_imgs - off);
                    uint32_t byo = ((cnt * img_bytes) + 63u) & ~63u;
                    memcpy(dma, xbuf + (size_t)off * img_bytes, (size_t)cnt * img_bytes);
                    __sync_synchronize();
                    uint32_t cyc = 0;
                    double s = now_us();
                    run_chunk(gp0, dma_phys, dma_phys + byo, cnt, cnt * bpi, &cyc);
                    t_hw += now_us() - s;
                    cyc_sum += cyc;
                    volatile uint64_t *res = (volatile uint64_t *)(dma + byo);
                    for (uint32_t i = 0; i < cnt; i++) ybuf[off + i] = res[i];
                }
                rep[0] = cyc_sum;
                rep[1] = (uint32_t)(t_hw * 10.0);
                rep[2] = n_imgs;
                if (write_all(cfd, rep, sizeof(rep)) < 0 ||
                    write_all(cfd, ybuf, (size_t)n_imgs * 8) < 0) break;
            } else {
                rep[0] = 0xFFFFFFFFu;
                if (write_all(cfd, rep, sizeof(rep)) < 0) break;
            }
        }
        close(cfd);
    }
    return 0;
}
