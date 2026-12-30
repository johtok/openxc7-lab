#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE  0x40000000UL
#define GP0_SIZE  0x1000UL
#define EXPECT_ID 0xEBA200E0U

static inline double now_ms(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec * 1e-6;
}

int main(int argc, char **argv) {
    double fclk_mhz = (argc >= 2) ? atof(argv[1]) : 50.0;
    uint32_t n_smp = (argc >= 3) ? (uint32_t)atoi(argv[2]) : 1024U;
    if (n_smp > 1024U) n_smp = 1024U;

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    /* Smoke test autonomous microcode engine:
     *   For each sample s in [0..N-1]:
     *     LDR r0, u_in[s,0] (port 105)
     *     LDR r1, u_in[s,1] (port 106)
     *     ADD r2, r0, r1
     *     CMD 6 (FULL_RHS_PAR — zero-bubble 8L+4L + LUT1D + LUT2D!)
     *     STR y_out[s,0], r2 (port 109)
     *     STR y_out[s,1], r0 (port 110)
     *     STR y_out[s,2], r1 (port 111)
     *     HALT
     */
    #define INS(op, dst, a, b, aux) (((uint32_t)(op)<<28)|((uint32_t)(dst)<<20)|((uint32_t)(a)<<12)|((uint32_t)(b)<<4)|((uint32_t)(aux)&0xF))
    uint32_t prog[] = {
        INS(8,  0, 0, 105, 0),   /* LDR r0, u0 */
        INS(8,  1, 0, 106, 0),   /* LDR r1, u1 */
        INS(1,  2, 0,   1, 0),   /* ADD r2, r0, r1 */
        INS(10, 0, 0,   0, 6),   /* CMD 6 (FULL_RHS_PAR!) */
        INS(9, 109, 2,  0, 0),   /* STR y0, r2 */
        INS(9, 110, 0,  0, 0),   /* STR y1, r0 */
        INS(9, 111, 1,  0, 0),   /* STR y2, r1 */
        INS(0,  0, 0,   0, 0),   /* HALT */
    };
    gp0[0x58 / 4] = 0;
    for (int i = 0; i < (int)(sizeof(prog) / 4); i++) gp0[0x5C / 4] = prog[i];

    gp0[0x70 / 4] = 0;
    for (uint32_t s = 0; s < n_smp; s++) {
        int32_t u0 = (int32_t)(s * 1000 + 123);
        int32_t u1 = (int32_t)(s * 777 - 456);
        gp0[0x74 / 4] = (uint32_t)u0;
        gp0[0x74 / 4] = (uint32_t)u1;
        gp0[0x74 / 4] = 0;
        gp0[0x74 / 4] = 0;
    }

    gp0[0x14 / 4] = n_smp;
    double t0 = now_ms();
    gp0[0x04 / 4] = 1U; /* run_mode=0 (RUN_BLOCK), start=1 */
    for (int spin = 0; spin < 200000000; spin++) {
        if (gp0[0x10 / 4] & 2U) break;
    }
    double e2e_ms = now_ms() - t0;
    uint32_t cyc = gp0[0x0C / 4];

    int errs = 0;
    for (uint32_t s = 0; s < n_smp; s++) {
        int32_t u0 = (int32_t)(s * 1000 + 123);
        int32_t u1 = (int32_t)(s * 777 - 456);
        gp0[0x78 / 4] = s * 3 + 0; int32_t y0 = (int32_t)gp0[0x7C / 4];
        gp0[0x78 / 4] = s * 3 + 1; int32_t y1 = (int32_t)gp0[0x7C / 4];
        gp0[0x78 / 4] = s * 3 + 2; int32_t y2 = (int32_t)gp0[0x7C / 4];
        if (y0 != u0 + u1 || y1 != u0 || y2 != u1) {
            if (errs < 4) fprintf(stderr, "s=%u got=[%d %d %d] exp=[%d %d %d]\n", s, y0, y1, y2, u0 + u1, u0, u1);
            errs++;
        }
    }

    printf("ID=0x%08X fclk=%.2fMHz AUTONOMOUS n=%u cyc=%u (%.1f cyc/smp, %.2f us/smp, %.2f kHz!) e2e=%.2fms | errs=%d/%u -> %s\n",
           gp0[0], fclk_mhz, n_smp, cyc, (double)cyc / n_smp, (double)cyc / (n_smp * fclk_mhz),
           (n_smp * fclk_mhz * 1e3) / cyc, e2e_ms, errs, n_smp, errs == 0 ? "PASS (0 LSB DIFF!)" : "FAIL");
    return errs == 0 ? 0 : 2;
}
