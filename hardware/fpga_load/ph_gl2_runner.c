#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE 0x40000000UL
#define GP0_SIZE 0x1000UL
#define EXPECT_ID 0xEBA200DAU

static uint32_t run_cmd(volatile uint32_t *gp0, uint32_t cmd) {
    gp0[0x04 / 4] = (cmd << 1) | 1U;
    for (int spin = 0; spin < 1000000; spin++) {
        uint32_t st = gp0[0x08 / 4];
        if (st & 2U) break;
    }
    return gp0[0x0C / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <ph_gl2_test.bin> [fclk_mhz]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 100.0;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    int32_t h_half = 0;
    int32_t m_inv[36 * 36], r_init[36], r_res[36], z_in[18], k_exp[36], z_exp[18];
    if (fread(&h_half, 4, 1, f) != 1 ||
        fread(m_inv, 4, 36 * 36, f) != 36 * 36 ||
        fread(r_init, 4, 36, f) != 36 ||
        fread(r_res, 4, 36, f) != 36 ||
        fread(z_in, 4, 18, f) != 18 ||
        fread(k_exp, 4, 36, f) != 36 ||
        fread(z_exp, 4, 18, f) != 18) { fprintf(stderr, "short read\n"); return 1; }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    /* Load M_inv_36 (6 row lanes x 216 Q5.27 words) */
    for (int l = 0; l < 6; l++) {
        gp0[0x14 / 4] = ((uint32_t)l << 16) | 0;
        for (int g = 0; g < 6; g++)
            for (int j = 0; j < 36; j++)
                gp0[0x18 / 4] = (uint32_t)m_inv[(g * 6 + l) * 36 + j];
    }
    gp0[0x10 / 4] = (uint32_t)h_half;
    gp0[0x24 / 4] = 0;
    for (int i = 0; i < 18; i++) gp0[0x28 / 4] = (uint32_t)z_in[i];

    /* cmd=2: init K = [f0, f0] */
    gp0[0x1C / 4] = 0;
    for (int i = 0; i < 36; i++) gp0[0x20 / 4] = (uint32_t)r_init[i];
    uint32_t cyc_init = run_cmd(gp0, 2);

    /* cmd=0: K <- K - M_inv_36 @ r_res */
    gp0[0x1C / 4] = 0;
    for (int i = 0; i < 36; i++) gp0[0x20 / 4] = (uint32_t)r_res[i];
    uint32_t cyc_chord = run_cmd(gp0, 0);

    /* Verify K bit-exact */
    int k_errs = 0;
    for (int i = 0; i < 36; i++) {
        gp0[0x30 / 4] = (uint32_t)i;
        int32_t got = (int32_t)gp0[0x34 / 4];
        if (got != k_exp[i]) {
            if (k_errs < 4) fprintf(stderr, "K[%d] mismatch: got=%d exp=%d\n", i, got, k_exp[i]);
            k_errs++;
        }
    }

    /* cmd=1: z <- z + (h/2)*(k1 + k2) */
    uint32_t cyc_step = run_cmd(gp0, 1);

    /* Verify z bit-exact */
    int z_errs = 0;
    for (int i = 0; i < 18; i++) {
        gp0[0x24 / 4] = (uint32_t)i;
        int32_t got = (int32_t)gp0[0x2C / 4];
        if (got != z_exp[i]) {
            if (z_errs < 4) fprintf(stderr, "Z[%d] mismatch: got=%d exp=%d\n", i, got, z_exp[i]);
            z_errs++;
        }
    }

    printf("ID=0x%08X fclk=%.2fMHz cyc: init=%u chord=%u (%.2f us) step=%u | 4x_chord+2x_step=%.2f us/smp (%.1f kHz RT!)\n",
           gp0[0], fclk_mhz, cyc_init, cyc_chord, cyc_chord / fclk_mhz, cyc_step,
           (4.0 * cyc_chord + 2.0 * cyc_step) / fclk_mhz,
           1e3 / ((4.0 * cyc_chord + 2.0 * cyc_step) / fclk_mhz));
    printf("VERIFY: K_errs=%d/36 Z_errs=%d/18 -> %s\n", k_errs, z_errs, (k_errs == 0 && z_errs == 0) ? "PASS (0 LSB DIFF!)" : "FAIL");
    return (k_errs == 0 && z_errs == 0) ? 0 : 2;
}
