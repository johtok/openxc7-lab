#define _GNU_SOURCE
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE     0x40000000UL
#define GP0_SIZE     0x1000UL
#define EXPECT_ID_V1 0xEBA200E0U
#define EXPECT_ID_V2 0xEBA200E1U

static inline double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec * 1e-6;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <ph_auto_bundle.bin> [fclk_mhz=50.0] [max_samples=40000] [out_y.bin]\n", argv[0]);
        return 1;
    }
    const char *bundle_path = argv[1];
    double fclk_mhz = (argc >= 3) ? atof(argv[2]) : 50.0;
    uint32_t max_smp = (argc >= 4) ? (uint32_t)atoi(argv[3]) : 40000U;
    const char *out_path = (argc >= 5) ? argv[4] : NULL;

    FILE *f = fopen(bundle_path, "rb");
    if (!f) { perror("fopen bundle"); return 1; }

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    if (mfd < 0) { perror("open /dev/mem"); return 1; }
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0 == MAP_FAILED) { perror("mmap"); return 1; }

    uint32_t id = gp0[0];
    int is_v2 = (id == EXPECT_ID_V2);
    if (id != EXPECT_ID_V1 && id != EXPECT_ID_V2) {
        fprintf(stderr, "ID mismatch: 0x%08X (expected 0x%08X or 0x%08X)\n",
                id, EXPECT_ID_V1, EXPECT_ID_V2);
        return 1;
    }

    int32_t h_half, a11 = 0, a12 = 0, a21 = 0, a22 = 0;
    uint32_t n_inst, n_total;
    if (fread(&h_half, 4, 1, f) != 1) { fprintf(stderr, "short header\n"); return 1; }
    if (is_v2) {
        if (fread(&a11, 4, 1, f) != 1 || fread(&a12, 4, 1, f) != 1 ||
            fread(&a21, 4, 1, f) != 1 || fread(&a22, 4, 1, f) != 1) {
            fprintf(stderr, "short v2 header\n"); return 1;
        }
    }
    if (fread(&n_inst, 4, 1, f) != 1 ||
        fread(&n_total, 4, 1, f) != 1) {
        fprintf(stderr, "short header\n"); return 1;
    }
    if (n_inst > 1024U) { fprintf(stderr, "n_inst=%u > 1024\n", n_inst); return 1; }
    uint32_t n_samples = (max_smp < n_total) ? max_smp : n_total;

    int32_t *m_inv = malloc(36 * 36 * sizeof(int32_t));
    int16_t *l1    = malloc(5632 * sizeof(int16_t));
    int16_t *l2    = malloc(16384 * sizeof(int16_t));
    int16_t *silu  = malloc(512 * sizeof(int16_t));
    int16_t *m0w   = malloc(8 * 256 * sizeof(int16_t));
    int16_t *m0b   = malloc(80 * sizeof(int16_t));
    int16_t *m1w   = malloc(2 * 256 * sizeof(int16_t));
    int16_t *m1b   = malloc(48 * sizeof(int16_t));
    uint32_t *code = malloc(n_inst * sizeof(uint32_t));
    int32_t *regs  = malloc(256 * sizeof(int32_t));
    int32_t *acts  = malloc(4 * 256 * sizeof(int32_t));
    int32_t *u_in  = malloc((size_t)n_total * 4U * sizeof(int32_t));
    int32_t *y_exp = malloc(1024U * 3U * sizeof(int32_t));
    int32_t *y_out = malloc((size_t)n_samples * 3U * sizeof(int32_t));

    if (!m_inv || !l1 || !l2 || !silu || !m0w || !m0b || !m1w || !m1b ||
        !code || !regs || !acts || !u_in || !y_exp || !y_out) {
        fprintf(stderr, "malloc failed\n"); return 1;
    }

    size_t ok = 1;
    ok &= (fread(m_inv, 4, 1296, f) == 1296);
    ok &= (fread(l1, 2, 5632, f) == 5632);
    ok &= (fread(l2, 2, 16384, f) == 16384);
    ok &= (fread(silu, 2, 512, f) == 512);
    ok &= (fread(m0w, 2, 8 * 256, f) == 8 * 256);
    ok &= (fread(m0b, 2, 80, f) == 80);
    ok &= (fread(m1w, 2, 2 * 256, f) == 2 * 256);
    ok &= (fread(m1b, 2, 48, f) == 48);
    ok &= (fread(code, 4, n_inst, f) == n_inst);
    ok &= (fread(regs, 4, 256, f) == 256);
    ok &= (fread(acts, 4, 4 * 256, f) == 4 * 256);
    ok &= (fread(u_in, 4, (size_t)n_total * 4U, f) == (size_t)n_total * 4U);
    ok &= (fread(y_exp, 4, 1024U * 3U, f) == 1024U * 3U);
    fclose(f);
    if (!ok) { fprintf(stderr, "short bundle read\n"); return 1; }

    double t_load0 = now_ms();
    /* 1. Load GL2 M_inv (6 lanes x 216 = 6 groups x 36 cols), h_half, and v2 A11..A22 */
    gp0[0x10 / 4] = (uint32_t)h_half;
    if (is_v2) {
        gp0[0x84 / 4] = (uint32_t)a11;
        gp0[0x88 / 4] = (uint32_t)a12;
        gp0[0x8C / 4] = (uint32_t)a21;
        gp0[0x90 / 4] = (uint32_t)a22;
    }
    for (int l = 0; l < 6; l++) {
        gp0[0x18 / 4] = ((uint32_t)l << 16);
        for (int g = 0; g < 6; g++) {
            for (int j = 0; j < 36; j++) {
                gp0[0x1C / 4] = (uint32_t)m_inv[(g * 6 + l) * 36 + j];
            }
        }
    }
    /* 2. Load LUT1D, LUT2D, SiLU, MLP0 (8L), MLP1 (2L) */
    gp0[0x20 / 4] = 0;
    for (int i = 0; i < 5632; i++) gp0[0x24 / 4] = (uint32_t)(uint16_t)l1[i];
    gp0[0x28 / 4] = 0;
    for (int i = 0; i < 16384; i++) gp0[0x2C / 4] = (uint32_t)(uint16_t)l2[i];
    gp0[0x30 / 4] = 0;
    for (int i = 0; i < 512; i++) gp0[0x34 / 4] = (uint32_t)(uint16_t)silu[i];
    for (int l = 0; l < 8; l++) {
        gp0[0x38 / 4] = ((uint32_t)l << 16);
        for (int i = 0; i < 256; i++) gp0[0x3C / 4] = (uint32_t)(uint16_t)m0w[l * 256 + i];
    }
    gp0[0x40 / 4] = 0;
    for (int i = 0; i < 80; i++) gp0[0x44 / 4] = (uint32_t)(uint16_t)m0b[i];
    for (int l = 0; l < 2; l++) {
        gp0[0x48 / 4] = ((uint32_t)l << 16);
        for (int i = 0; i < 256; i++) gp0[0x4C / 4] = (uint32_t)(uint16_t)m1w[l * 256 + i];
    }
    gp0[0x50 / 4] = 0;
    for (int i = 0; i < 48; i++) gp0[0x54 / 4] = (uint32_t)(uint16_t)m1b[i];

    /* 3. Load microcode, initial register file (state + constants), and 4x256 activation LUTs */
    gp0[0x58 / 4] = 0;
    for (uint32_t i = 0; i < n_inst; i++) gp0[0x5C / 4] = code[i];
    gp0[0x60 / 4] = 0;
    for (int i = 0; i < 256; i++) gp0[0x64 / 4] = (uint32_t)regs[i];
    for (int sel = 0; sel < 4; sel++) {
        gp0[0x68 / 4] = ((uint32_t)sel << 16);
        for (int i = 0; i < 256; i++) gp0[0x6C / 4] = (uint32_t)acts[sel * 256 + i];
    }
    double load_ms = now_ms() - t_load0;

    /* 4. Autonomous multi-block replay: 1024-sample bursts over all n_samples! */
    uint64_t total_cyc = 0;
    double t_run0 = now_ms();
    int n_blocks = 0;
    for (uint32_t off = 0; off < n_samples; off += 1024U) {
        uint32_t blk = n_samples - off;
        if (blk > 1024U) blk = 1024U;

        gp0[0x70 / 4] = 0;
        const int32_t *up = &u_in[off * 4U];
        for (uint32_t i = 0; i < blk * 4U; i++) {
            gp0[0x74 / 4] = (uint32_t)up[i];
        }

        gp0[0x14 / 4] = blk;
        gp0[0x04 / 4] = 1U; /* run_mode=0 (RUN_BLOCK), start=1 */

        double t_wait = now_ms();
        while (!(gp0[0x10 / 4] & 2U)) {
            if (now_ms() - t_wait > 15000.0) {
                uint32_t st = gp0[0x08 / 4];
                fprintf(stderr, "TIMEOUT at off=%u smp=%u pc=%u cyc=%u\n",
                        off, (st >> 10) & 0x7FFU, st & 0x3FFU, gp0[0x0C / 4]);
                return 3;
            }
        }
        total_cyc += gp0[0x0C / 4];

        int32_t *yp = &y_out[off * 3U];
        for (uint32_t i = 0; i < blk * 3U; i++) {
            gp0[0x78 / 4] = i;
            yp[i] = (int32_t)gp0[0x7C / 4];
        }
        n_blocks++;
    }
    double run_ms = now_ms() - t_run0;

    /* 5. Bit-exact 0-LSB verification on first min(1024, n_samples) samples vs PhAutoEmu */
    uint32_t chk_n = (n_samples < 1024U) ? n_samples : 1024U;
    int mismatches = 0;
    int32_t max_lsb = 0;
    for (uint32_t s = 0; s < chk_n; s++) {
        for (int k = 0; k < 3; k++) {
            int32_t got = y_out[s * 3U + k];
            int32_t exp = y_exp[s * 3U + k];
            int32_t diff = got - exp;
            if (diff < 0) diff = -diff;
            if (diff > max_lsb) max_lsb = diff;
            if (got != exp) {
                if (mismatches < 6) {
                    fprintf(stderr, "DIFF s=%u ch=%d got=%d exp=%d (diff=%d)\n",
                            s, k, got, exp, got - exp);
                }
                mismatches++;
            }
        }
    }

    /* Read final thermal state regs: R_TV (reg 77, *20K) and R_TM (reg 78, *10K) */
    gp0[0x60 / 4] = 77;
    int32_t r77_final = (int32_t)gp0[0x80 / 4];
    gp0[0x60 / 4] = 78;
    int32_t r78_final = (int32_t)gp0[0x80 / 4];

    if (out_path) {
        FILE *of = fopen(out_path, "wb");
        if (of) {
            fwrite(y_out, sizeof(int32_t), (size_t)n_samples * 3U, of);
            fclose(of);
        }
    }

    double cyc_per_smp = (double)total_cyc / (double)n_samples;
    double pl_us_smp   = cyc_per_smp / fclk_mhz;
    double pl_khz      = 1e3 / pl_us_smp;
    double e2e_khz     = (double)n_samples / run_ms;
    printf("ID=0x%08X fclk=%.2fMHz n_inst=%u n_smp=%u (%d blks) load=%.1fms\n",
           id, fclk_mhz, n_inst, n_samples, n_blocks, load_ms);
    printf("PL:  cyc=%llu (%.1f cyc/smp, %.2f us/smp, %.3f kHz) | reg77=%.5f (Tv=%.2fK) reg78=%.5f (Tm=%.2fK)\n",
           (unsigned long long)total_cyc, cyc_per_smp, pl_us_smp, pl_khz,
           (double)r77_final / 134217728.0, 20.0 * (double)r77_final / 134217728.0,
           (double)r78_final / 134217728.0, 10.0 * (double)r78_final / 134217728.0);
    printf("E2E: wall=%.1fms (%.2f us/smp, %.3f kHz) | VERIFY[0..%u]: errs=%d/%u max_lsb=%d -> %s\n",
           run_ms, (run_ms * 1e3) / n_samples, e2e_khz, chk_n, mismatches, chk_n * 3U, max_lsb,
           mismatches == 0 ? "PASS (0 LSB DIFF!)" : "FAIL");
    return mismatches == 0 ? 0 : 2;
}
