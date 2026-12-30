#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

#define GP0_BASE  0x40000000UL
#define GP0_SIZE  0x1000UL
#define EXPECT_ID 0xEBA200DEU

static uint32_t run_cmd(volatile uint32_t *gp0, uint32_t cmd) {
    gp0[0x04 / 4] = (cmd << 1) | 1U;
    for (int spin = 0; spin < 2000000; spin++) {
        if (gp0[0x08 / 4] & 2U) break;
    }
    return gp0[0x0C / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <ph_gl2_rhs_v4_test.bin> [fclk_mhz]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    int32_t h_half, m_inv[1296], r_init[36], r_res[36], z_in[18], k_exp[36], z_exp[18];
    uint32_t q_pos, px_pos, py_pos;
    int16_t l1[5632], l2[16384], sl[512], m0w[8 * 256], m0b[80], m1w[4 * 128], m1b[48], mi[4];
    uint8_t sh0, sh1, sh2;
    int16_t l1_e[22], l2_e[4], m0_e[12], m1_e[6];
    if (fread(&h_half, 4, 1, f) != 1 ||
        fread(m_inv, 4, 1296, f) != 1296 || fread(r_init, 4, 36, f) != 36 ||
        fread(r_res, 4, 36, f) != 36 || fread(z_in, 4, 18, f) != 18 ||
        fread(k_exp, 4, 36, f) != 36 || fread(z_exp, 4, 18, f) != 18 ||
        fread(&q_pos, 4, 1, f) != 1 || fread(&px_pos, 4, 1, f) != 1 || fread(&py_pos, 4, 1, f) != 1 ||
        fread(l1, 2, 5632, f) != 5632 || fread(l2, 2, 16384, f) != 16384 || fread(sl, 2, 512, f) != 512 ||
        fread(m0w, 2, 8 * 256, f) != 8 * 256 || fread(m0b, 2, 80, f) != 80 ||
        fread(m1w, 2, 4 * 128, f) != 4 * 128 || fread(m1b, 2, 48, f) != 48 ||
        fread(mi, 2, 4, f) != 4 ||
        fread(&sh0, 1, 1, f) != 1 || fread(&sh1, 1, 1, f) != 1 || fread(&sh2, 1, 1, f) != 1 ||
        fread(l1_e, 2, 22, f) != 22 || fread(l2_e, 2, 4, f) != 4 ||
        fread(m0_e, 2, 12, f) != 12 || fread(m1_e, 2, 6, f) != 6) {
        fprintf(stderr, "short read\n"); return 1;
    }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    for (int l = 0; l < 6; l++) {
        gp0[0x14 / 4] = ((uint32_t)l << 16);
        for (int g = 0; g < 6; g++)
            for (int j = 0; j < 36; j++)
                gp0[0x18 / 4] = (uint32_t)m_inv[(g * 6 + l) * 36 + j];
    }
    gp0[0x10 / 4] = (uint32_t)h_half;
    gp0[0x24 / 4] = 0; for (int i = 0; i < 18; i++) gp0[0x28 / 4] = (uint32_t)z_in[i];
    gp0[0x38 / 4] = 0; for (int i = 0; i < 5632; i++) gp0[0x3C / 4] = (uint32_t)(uint16_t)l1[i];
    gp0[0x40 / 4] = 0; for (int i = 0; i < 16384; i++) gp0[0x44 / 4] = (uint32_t)(uint16_t)l2[i];
    gp0[0x58 / 4] = 0; for (int i = 0; i < 512; i++) gp0[0x5C / 4] = (uint32_t)(uint16_t)sl[i];
    for (int l = 0; l < 8; l++) {
        gp0[0x48 / 4] = ((uint32_t)l << 16);
        for (int i = 0; i < 256; i++) gp0[0x4C / 4] = (uint32_t)(uint16_t)m0w[l * 256 + i];
    }
    gp0[0x50 / 4] = 0; for (int i = 0; i < 80; i++) gp0[0x54 / 4] = (uint32_t)(uint16_t)m0b[i];
    for (int l = 0; l < 4; l++) {
        gp0[0x80 / 4] = ((uint32_t)l << 16);
        for (int i = 0; i < 128; i++) gp0[0x84 / 4] = (uint32_t)(uint16_t)m1w[l * 128 + i];
    }
    gp0[0x88 / 4] = 0; for (int i = 0; i < 48; i++) gp0[0x8C / 4] = (uint32_t)(uint16_t)m1b[i];
    gp0[0x60 / 4] = q_pos; gp0[0x64 / 4] = px_pos; gp0[0x68 / 4] = py_pos;
    gp0[0x6C / 4] = ((uint32_t)sh2 << 10) | ((uint32_t)sh1 << 5) | (uint32_t)sh0;
    gp0[0x70 / 4] = 0; for (int i = 0; i < 4; i++) gp0[0x74 / 4] = (uint32_t)(uint16_t)mi[i];

    /* GL2 */
    gp0[0x1C / 4] = 0; for (int i = 0; i < 36; i++) gp0[0x20 / 4] = (uint32_t)r_init[i];
    uint32_t c_init = run_cmd(gp0, 2);
    gp0[0x1C / 4] = 0; for (int i = 0; i < 36; i++) gp0[0x20 / 4] = (uint32_t)r_res[i];
    uint32_t c_chord = run_cmd(gp0, 0);
    int k_err = 0;
    for (int i = 0; i < 36; i++) { gp0[0x30 / 4] = i; if ((int32_t)gp0[0x34 / 4] != k_exp[i]) k_err++; }
    uint32_t c_step = run_cmd(gp0, 1);
    int z_err = 0;
    for (int i = 0; i < 18; i++) { gp0[0x24 / 4] = i; if ((int32_t)gp0[0x2C / 4] != z_exp[i]) z_err++; }

    /* Concurrent FULL_RHS_PAR (cmd=6): LUT1D + LUT2D + 16-lane MLP0 + 8-lane MLP1 ALL AT ONCE! */
    uint32_t c_par = run_cmd(gp0, 6);
    int l1_err = 0, l2_err = 0, m0_err = 0, m1_err = 0;
    for (int i = 0; i < 22; i++) { gp0[0x78 / 4] = (0U << 8) | i; if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != l1_e[i]) l1_err++; }
    for (int i = 0; i < 4;  i++) { gp0[0x78 / 4] = (1U << 8) | i; if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != l2_e[i]) l2_err++; }
    for (int i = 0; i < 12; i++) { gp0[0x78 / 4] = (2U << 8) | i; if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != m0_e[i]) m0_err++; }
    for (int i = 0; i < 6;  i++) { gp0[0x78 / 4] = (3U << 8) | i; if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != m1_e[i]) m1_err++; }

    double gl2_us = (4.0 * c_chord + 2.0 * c_step + 2.0 * c_init) / fclk_mhz;
    double rhs_us = c_par / fclk_mhz;
    double smp10_us = 10.0 * rhs_us + gl2_us;
    printf("ID=0x%08X fclk=%.2fMHz | init=%u chord=%u step=%u | FULL_RHS_PAR=%u cyc (%.2f us, %.1f kHz!)\n",
           gp0[0], fclk_mhz, c_init, c_chord, c_step, c_par, rhs_us, 1e3 / rhs_us);
    printf("FULL 10xRHS+GL2: %.2f us/smp (%.2f kHz RT! vs 8.00 kHz target)\n", smp10_us, 1e3 / smp10_us);
    int ok = (k_err == 0 && z_err == 0 && l1_err == 0 && l2_err == 0 && m0_err == 0 && m1_err == 0);
    printf("VERIFY: K=%d/36 Z=%d/18 L1=%d/22 L2=%d/4 M0=%d/12 M1=%d/6 -> %s\n",
           k_err, z_err, l1_err, l2_err, m0_err, m1_err, ok ? "PASS (0 LSB DIFF!)" : "FAIL");
    return ok ? 0 : 2;
}
