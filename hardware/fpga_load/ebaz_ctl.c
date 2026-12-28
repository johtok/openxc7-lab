#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <linux/watchdog.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define FPGA_LOAD_COMMIT _IO('F', 1)
#define GP0_BASE 0x40000000UL
#define MAP_LEN  4096UL

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}

static int cmd_load(const char *path) {
    int in_fd = open(path, O_RDONLY);
    if (in_fd < 0) {
        perror("open bin");
        return 1;
    }
    struct stat st;
    if (fstat(in_fd, &st) < 0 || st.st_size <= 0) {
        perror("fstat bin");
        close(in_fd);
        return 1;
    }
    size_t len = (size_t)st.st_size;
    uint8_t *buf = malloc(len);
    if (!buf) {
        close(in_fd);
        return 1;
    }
    size_t got = 0;
    while (got < len) {
        ssize_t n = read(in_fd, buf + got, len - got);
        if (n <= 0) {
            perror("read bin");
            free(buf);
            close(in_fd);
            return 1;
        }
        got += (size_t)n;
    }
    close(in_fd);

    double t0 = now_ms();
    int dev_fd = open("/dev/fpga_load", O_WRONLY);
    if (dev_fd < 0) {
        perror("open /dev/fpga_load");
        free(buf);
        return 1;
    }
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = write(dev_fd, buf + sent, len - sent);
        if (n <= 0) {
            perror("write /dev/fpga_load");
            close(dev_fd);
            free(buf);
            return 1;
        }
        sent += (size_t)n;
    }
    if (ioctl(dev_fd, FPGA_LOAD_COMMIT) < 0) {
        perror("ioctl FPGA_LOAD_COMMIT");
        close(dev_fd);
        free(buf);
        return 1;
    }
    close(dev_fd);
    free(buf);
    printf("loaded %zu bytes in %.2f ms\n", len, now_ms() - t0);
    return 0;
}

static void wdt_set_rsten(int enable) {
    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) {
        perror("open /dev/mem for wdt");
        return;
    }
    volatile uint32_t *w = mmap(NULL, MAP_LEN, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, 0xF8005000UL);
    if (w == MAP_FAILED) {
        perror("mmap wdt");
        close(mfd);
        return;
    }
    if (enable) {
        /* ZKEY=0xABC<<12 | RSTLEN=16 | RSTEN=1 | WDEN=1 (hardware reset on timeout!) */
        w[0x00 / 4] = 0x00ABC033U;
        w[0x08 / 4] = 0x00001999U; /* kick/restart counter */
    } else {
        w[0x00 / 4] = 0x00ABC000U; /* stop WDT and disable reset output */
    }
    munmap((void *)w, MAP_LEN);
    close(mfd);
}

static int wdt_arm(int timeout_s) {
    int wfd = open("/dev/watchdog", O_WRONLY);
    if (wfd < 0) {
        perror("open /dev/watchdog");
        return -1;
    }
    if (ioctl(wfd, WDIOC_SETTIMEOUT, &timeout_s) < 0) {
        perror("WDIOC_SETTIMEOUT");
    }
    wdt_set_rsten(1);
    return wfd;
}

static void wdt_disarm(int wfd) {
    if (wfd >= 0) {
        wdt_set_rsten(0);
        /* Magic close character 'V' stops the watchdog when NOWAYOUT is off */
        if (write(wfd, "V", 1) < 0)
            perror("wdt disarm write");
        close(wfd);
    }
}

static int cmd_wdt_info(void) {
    int wfd = open("/dev/watchdog", O_WRONLY);
    if (wfd < 0) {
        perror("open /dev/watchdog");
        return 1;
    }
    int t = 0;
    if (ioctl(wfd, WDIOC_GETTIMEOUT, &t) == 0)
        printf("watchdog timeout=%ds\n", t);
    else
        perror("WDIOC_GETTIMEOUT");
    wdt_disarm(wfd);
    return 0;
}

static int cmd_wdt_stop(void) {
    wdt_set_rsten(0);
    printf("watchdog stopped (RSTEN=0, WDEN=0)\n");
    return 0;
}

static int cmd_wdt_reboot(int sec) {
    int wfd = wdt_arm(sec);
    if (wfd < 0)
        return 1;
    printf("watchdog armed for %ds (no disarm -> hardware reset)\n", sec);
    fflush(stdout);
    /* Do NOT write 'V'; closing keeps timer running only if NOWAYOUT, so sleep here */
    sleep((unsigned int)(sec + 5));
    return 0;
}

static int cmd_test(uint32_t seed, uint32_t items) {
    int wfd = wdt_arm(8);
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) {
        perror("open /dev/mem");
        wdt_disarm(wfd);
        return 1;
    }
    volatile uint32_t *r = mmap(NULL, MAP_LEN, PROT_READ | PROT_WRITE, MAP_SHARED, fd, GP0_BASE);
    if (r == MAP_FAILED) {
        perror("mmap /dev/mem");
        close(fd);
        wdt_disarm(wfd);
        return 1;
    }
    uint32_t id = r[0x00 / 4];
    uint32_t ver = r[0x04 / 4];

    r[0x08 / 4] = 0x2; /* soft_rst */
    r[0x18 / 4] = seed;
    r[0x24 / 4] = items;
    double t0 = now_ms();
    r[0x08 / 4] = 0x1; /* start */

    uint32_t status = 0;
    for (;;) {
        status = r[0x0c / 4];
        if (status & 0x2)
            break;
        if (now_ms() - t0 > 2000.0) {
            fprintf(stderr, "TIMEOUT status=0x%08x\n", status);
            munmap((void *)r, MAP_LEN);
            close(fd);
            wdt_disarm(wfd);
            return 2;
        }
    }
    double dt = now_ms() - t0;
    uint64_t cycles = ((uint64_t)r[0x14 / 4] << 32) | r[0x10 / 4];
    uint32_t errs = r[0x1c / 4];
    uint32_t csum = r[0x20 / 4];
    printf("design_id=0x%08x version=0x%08x status=0x%08x cycles=%llu errors=%u checksum=0x%08x wall_ms=%.3f\n",
           id, ver, status, (unsigned long long)cycles, errs, csum, dt);
    munmap((void *)r, MAP_LEN);
    close(fd);
    wdt_disarm(wfd);
    return errs == 0 ? 0 : 1;
}

static int cmd_slcr(int do_enable) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) {
        perror("open /dev/mem");
        return 1;
    }
    volatile uint32_t *s = mmap(NULL, MAP_LEN, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0xF8000000UL);
    if (s == MAP_FAILED) {
        perror("mmap slcr");
        close(fd);
        return 1;
    }
    printf("BEFORE: FPGA0_CLK_CTRL=0x%08x FPGA0_THR_CTRL=0x%08x FPGA0_THR_CNT=0x%08x FPGA_RST_CTRL=0x%08x LVL_SHFTR_EN=0x%08x\n",
           s[0x170 / 4], s[0x174 / 4], s[0x178 / 4], s[0x240 / 4], s[0x900 / 4]);
    printf("        IO_PLL=0x%08x TZ_FPGA_M=0x%08x REBOOT_STATUS=0x%08x\n",
           s[0x108 / 4], s[0x484 / 4], s[0x258 / 4]);
    if (do_enable) {
        s[0x008 / 4] = 0x0000DF0DU; /* SLCR_UNLOCK */
        s[0x178 / 4] = 0x00000000U; /* FPGA0_THR_CNT bit0=0: ENABLE FCLK0! */
        s[0x900 / 4] = 0x0000000FU; /* LVL_SHFTR_EN: enable PS-PL level shifters */
        s[0x240 / 4] = 0x00000000U; /* FPGA_RST_CTRL: release PL resets */
        s[0x004 / 4] = 0x0000767BU; /* SLCR_LOCK */
        printf("AFTER:  FPGA0_CLK_CTRL=0x%08x FPGA0_THR_CNT=0x%08x FPGA_RST_CTRL=0x%08x LVL_SHFTR_EN=0x%08x\n",
               s[0x170 / 4], s[0x178 / 4], s[0x240 / 4], s[0x900 / 4]);
    }
    munmap((void *)s, MAP_LEN);
    close(fd);
    return 0;
}

static int cmd_reset_pl(void) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) {
        perror("open /dev/mem");
        return 1;
    }
    volatile uint32_t *s = mmap(NULL, MAP_LEN, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0xF8000000UL);
    if (s == MAP_FAILED) {
        perror("mmap slcr");
        close(fd);
        return 1;
    }
    s[0x008 / 4] = 0x0000DF0DU; /* SLCR_UNLOCK */
    s[0x900 / 4] = 0x0000000FU; /* LVL_SHFTR_EN */
    s[0x240 / 4] = 0x0000000FU; /* assert FCLK_RESET0..3 */
    usleep(1000);
    s[0x240 / 4] = 0x00000000U; /* release FCLK_RESET0..3 */
    usleep(1000);
    s[0x004 / 4] = 0x0000767BU; /* SLCR_LOCK */
    printf("PL reset pulse done: FPGA_RST_CTRL=0x%08x LVL_SHFTR_EN=0x%08x\n",
           s[0x240 / 4], s[0x900 / 4]);
    munmap((void *)s, MAP_LEN);
    close(fd);
    return 0;
}

int main(int argc, char **argv) {
    if (argc >= 3 && strcmp(argv[1], "load") == 0)
        return cmd_load(argv[2]);
    if (argc >= 2 && strcmp(argv[1], "slcr") == 0)
        return cmd_slcr(0);
    if (argc >= 2 && strcmp(argv[1], "slcr-enable") == 0)
        return cmd_slcr(1);
    if (argc >= 2 && strcmp(argv[1], "reset-pl") == 0)
        return cmd_reset_pl();
    if (argc >= 2 && strcmp(argv[1], "wdt-info") == 0)
        return cmd_wdt_info();
    if (argc >= 2 && strcmp(argv[1], "wdt-stop") == 0)
        return cmd_wdt_stop();
    if (argc >= 2 && strcmp(argv[1], "wdt-reboot") == 0)
        return cmd_wdt_reboot(argc >= 3 ? atoi(argv[2]) : 3);
    if (argc >= 2 && strcmp(argv[1], "test") == 0) {
        uint32_t seed = argc >= 3 ? (uint32_t)strtoul(argv[2], NULL, 0) : 0xACE1BEEFU;
        uint32_t items = argc >= 4 ? (uint32_t)strtoul(argv[3], NULL, 0) : 1024U;
        return cmd_test(seed, items);
    }
    fprintf(stderr, "Usage: %s load <file.bin> | test [seed] [items]\n", argv[0]);
    return 1;
}
