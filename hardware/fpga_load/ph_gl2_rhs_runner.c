#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

#define GP0_BASE  0x40000000UL
#define GP0_SIZE  0x1000UL
#define EXPECT_ID 0xEBA200DBU

static uint32_t run_cmd(volatile uint32_t *gp0, uint32_t cmd) {
    gp0[0x04 / 4] = (cmd << 1) | 1U;
    for (int spin = 0; spin < 2000000; spin++) {
        if (gp0[0x08 / 4] & 2U) break;
    }
    return gp0[0x0C / 4];
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <ph_gl2_rhs_test.bin> [fclk_mhz]\n", argv[0]); return 1; }
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;

    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    int32_t h_half, m_inv[36 * 36], r_init[36], r_res[36], z_in[18], k_exp[36], z_exp[18];
    uint32_t q_pos, px_pos, py_pos;
    int16_t l1[22 * 256], l2[4 * 4096], mw[2048], mb[128], sl[256], mi[4];
    uint8_t sh0, sh1, sh2;
    int16_t l1_e[22], l2_e[4], m0_e[12], m1_e[6];
    if (fread(&h_half, 4, 1, f) != 1 ||
        fread(m_inv, 4, 1296, f) != 1296 || fread(r_init, 4, 36, f) != 36 ||
        fread(r_res, 4, 36, f) != 36 || fread(z_in, 4, 18, f) != 18 ||
        fread(k_exp, 4, 36, f) != 36 || fread(z_exp, 4, 18, f) != 18 ||
        fread(&q_pos, 4, 1, f) != 1 || fread(&px_pos, 4, 1, f) != 1 || fread(&py_pos, 4, 1, f) != 1 ||
        fread(l1, 2, 5632, f) != 5632 || fread(l2, 2, 16384, f) != 16384 ||
        fread(mw, 2, 2048, f) != 2048 || fread(mb, 2, 128, f) != 128 ||
        fread(sl, 2, 256, f) != 256 || fread(mi, 2, 4, f) != 4 ||
        fread(&sh0, 1, 1, f) != 1 || fread(&sh1, 1, 1, f) != 1 || fread(&sh2, 1, 1, f) != 1 ||
        fread(l1_e, 2, 22, f) != 22 || fread(l2_e, 2, 4, f) != 4 ||
        fread(m0_e, 2, 12, f) != 12 || fread(m1_e, 2, 6, f) != 6) {
        fprintf(stderr, "short read\n"); return 1;
    }
    fclose(f);

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X != 0x%08X\n", gp0[0], EXPECT_ID); return 1; }

    /* Load GL2 */
    for (int l = 0; l < 6; l++) {
        gp0[0x14 / 4] = ((uint32_t)l << 16);
        for (int g = 0; g < 6; g++)
            for (int j = 0; j < 36; j++)
                gp0[0x18 / 4] = (uint32_t)m_inv[(g * 6 + l) * 36 + j];
    }
    gp0[0x10 / 4] = (uint32_t)h_half;
    gp0[0x24 / 4] = 0;
    for (int i = 0; i < 18; i++) gp0[0x28 / 4] = (uint32_t)z_in[i];

    /* Load LUT1D, LUT2D, MLP, SiLU */
    gp0[0x38 / 4] = 0; for (int i = 0; i < 5632; i++) gp0[0x3C / 4] = (uint32_t)(uint16_t)l1[i];
    gp0[0x40 / 4] = 0; for (int i = 0; i < 16384; i++) gp0[0x44 / 4] = (uint32_t)(uint16_t)l2[i];
    gp0[0x48 / 4] = 0; for (int i = 0; i < 2048; i++) gp0[0x4C / 4] = (uint32_t)(uint16_t)mw[i];
    gp0[0x50 / 4] = 0; for (int i = 0; i < 128; i++) gp0[0x54 / 4] = (uint32_t)(uint16_t)mb[i];
    gp0[0x58 / 4] = 0; for (int i = 0; i < 256; i++) gp0[0x5C / 4] = (uint32_t)(uint16_t)sl[i];
    gp0[0x60 / 4] = q_pos;
    gp0[0x64 / 4] = px_pos;
    gp0[0x68 / 4] = py_pos;
    gp0[0x70 / 4] = 0; for (int i = 0; i < 4; i++) gp0[0x74 / 4] = (uint32_t)(uint16_t)mi[i];

    /* GL2: init_k, chord, step */
    gp0[0x1C / 4] = 0; for (int i = 0; i < 36; i++) gp0[0x20 / 4] = (uint32_t)r_init[i];
    uint32_t c_init = run_cmd(gp0, 2);
    gp0[0x1C / 4] = 0; for (int i = 0; i < 36; i++) gp0[0x20 / 4] = (uint32_t)r_res[i];
    uint32_t c_chord = run_cmd(gp0, 0);
    int k_err = 0;
    for (int i = 0; i < 36; i++) {
        gp0[0x30 / 4] = i;
        if ((int32_t)gp0[0x34 / 4] != k_exp[i]) k_err++;
    }
    uint32_t c_step = run_cmd(gp0, 1);
    int z_err = 0;
    for (int i = 0; i < 18; i++) {
        gp0[0x24 / 4] = i;
        if ((int32_t)gp0[0x2C / 4] != z_exp[i]) z_err++;
    }

    /* LUT1D */
    uint32_t c_l1 = run_cmd(gp0, 3);
    int l1_err = 0;
    for (int i = 0; i < 22; i++) {
        gp0[0x78 / 4] = i;
        if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != l1_e[i]) l1_err++;
    }

    /* LUT2D */
    uint32_t c_l2 = run_cmd(gp0, 4);
    int l2_err = 0;
    for (int i = 0; i < 4; i++) {
        gp0[0x78 / 4] = i;
        if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != l2_e[i]) l2_err++;
    }

    /* MLP 0: lat_port_net (4->32->32->12) */
    uint32_t cfg = ((uint32_t)sh2 << 11) | ((uint32_t)sh1 << 6) | ((uint32_t)sh0 << 1);
    gp0[0x6C / 4] = cfg | 0;
    uint32_t c_m0 = run_cmd(gp0, 5);
    int m0_err = 0;
    for (int i = 0; i < 12; i++) {
        gp0[0x78 / 4] = i;
        if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != m0_e[i]) m0_err++;
    }

    /* MLP 1: lat_nl_damp_net (4->16->16->6) */
    gp0[0x6C / 4] = cfg | 1;
    uint32_t c_m1 = run_cmd(gp0, 5);
    int m1_err = 0;
    for (int i = 0; i < 6; i++) {
        gp0[0x78 / 4] = i;
        if ((int16_t)(gp0[0x7C / 4] & 0xFFFF) != m1_e[i]) m1_err++;
    }

    double gl2_us = (4.0 * c_chord + 2.0 * c_step) / fclk_mhz;
    double rhs_us = (c_l1 + c_l2 + c_m0 + c_m1) / fclk_mhz;
    printf("ID=0x%08X fclk=%.2fMHz | init=%u chord=%u step=%u | lut1d=%u lut2d=%u mlp0=%u mlp1=%u\n",
           gp0[0], fclk_mhz, c_init, c_chord, c_step, c_l1, c_l2, c_m0, c_m1);
    printf("TIMING: 4x_chord+2x_step=%.2f us (%.1f kHz) | full_rhs=%.2f us (%.1f kHz)\n",
           gl2_us, 1e3 / gl2_us, rhs_us, 1e3 / rhs_us);
    int ok = (k_err == 0 && z_err == 0 && l1_err == 0 && l2_err == 0 && m0_err == 0 && m1_err == 0);
    printf("VERIFY: K=%d/36 Z=%d/18 L1=%d/22 L2=%d/4 M0=%d/12 M1=%d/6 -> %s\n",
           k_err, z_err, l1_err, l2_err, m0_err, m1_err, ok ? "PASS (0 LSB DIFF!)" : "FAIL");
    return ok ? 0 : 2;
}
