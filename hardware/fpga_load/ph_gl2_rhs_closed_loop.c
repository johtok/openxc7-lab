#define _GNU_SOURCE
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define GP0_BASE  0x40000000UL
#define GP0_SIZE  0x1000UL
#define EXPECT_ID 0xEBA200DBU

static const double A11 = 0.25;
static const double A12 = 0.25 - 0.2886751345948129; /* sqrt(3)/6 */
static const double A21 = 0.25 + 0.2886751345948129;
static const double A22 = 0.25;
static const double Q27 = 134217728.0; /* 2^27 */
static const double K_DIV = 8192.0;
static const double ACT_S = 2048.0;

static inline double now_s(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static inline uint32_t run_cmd(volatile uint32_t *gp0, uint32_t cmd) {
    gp0[0x04 / 4] = (cmd << 1) | 1U;
    for (int spin = 0; spin < 2000000; spin++) {
        if (gp0[0x08 / 4] & 2U) break;
    }
    return gp0[0x0C / 4];
}

static inline double clampd(double x, double lo, double hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

static inline double sigmoid(double x) {
    x = clampd(x, -40.0, 40.0);
    return 1.0 / (1.0 + exp(-x));
}

static inline double softplus(double x) {
    if (x > 20.0) return x;
    return log1p(exp(clampd(x, -40.0, 20.0)));
}

static inline int32_t to_q27(double x) {
    double v = x * Q27;
    if (v >= 2147483647.0) return 2147483647;
    if (v <= -2147483648.0) return -2147483648;
    return (int32_t)llround(v);
}

static inline double nrmse_pct(const double *p, const double *r, int n) {
    double mr = 0.0, se = 0.0, vr = 0.0;
    for (int i = 0; i < n; i++) mr += r[i];
    mr /= n;
    for (int i = 0; i < n; i++) {
        double e = p[i] - r[i];
        double d = r[i] - mr;
        se += e * e; vr += d * d;
    }
    return 100.0 * sqrt(se / n) / (sqrt(vr / n) + 1e-12);
}

/* Global model params loaded from binary */
static double dt, h_step, q_min, q_max, si, sq, sv, su, sphi, sphi2, alpha_K, alpha_Rm, alpha_Bl;
static double Re0, L0, Bl0, Mm, Rm0, K0, K2, Rc2, K3, Rc3, L2, R2_0, L3, R3_0, L4, R4;
static double Mm1, Km1, Rm1, Mm2, Km2, Rm2, k_th, tau_th;
static double mv[2], mx_g[2], sat_a1[8], sat_a2[8], sat_b[8], sp_b[8], sig_b[8];
static double scales[19], inv_scales[19], z0[19], S_skew[36], damp_base[6], l1_sc[22], l2_sc[4];

static void fpga_lut1d(volatile uint32_t *gp0, double qn, double out[22]) {
    double pos = (qn - q_min) * (255.0 / (q_max - q_min));
    if (pos < 0.0) pos = 0.0;
    if (pos > 254.999) pos = 254.999;
    uint32_t qp = (uint32_t)(pos * 65536.0);
    gp0[0x60 / 4] = qp;
    run_cmd(gp0, 3);
    for (int c = 0; c < 22; c++) {
        gp0[0x78 / 4] = c;
        out[c] = (double)(int16_t)(gp0[0x7C / 4] & 0xFFFF) * l1_sc[c];
    }
}

static void fpga_lut2d(volatile uint32_t *gp0, double x, double y, double out[4]) {
    double inv = 63.0 / (q_max - q_min);
    double px = clampd((x - q_min) * inv, 0.0, 62.999);
    double py = clampd((y - q_min) * inv, 0.0, 62.999);
    gp0[0x64 / 4] = (uint32_t)(px * 65536.0);
    gp0[0x68 / 4] = (uint32_t)(py * 65536.0);
    run_cmd(gp0, 4);
    for (int c = 0; c < 4; c++) {
        gp0[0x78 / 4] = c;
        out[c] = (double)(int16_t)(gp0[0x7C / 4] & 0xFFFF) * l2_sc[c];
    }
}

static void fpga_mlps(volatile uint32_t *gp0, const double feat[4], double m0[12], double m1[6]) {
    gp0[0x70 / 4] = 0;
    for (int i = 0; i < 4; i++) {
        int32_t qv = (int32_t)llround(feat[i] * ACT_S);
        if (qv > 32767) qv = 32767;
        if (qv < -32768) qv = -32768;
        gp0[0x74 / 4] = (uint32_t)(uint16_t)qv;
    }
    uint32_t cfg = (12U << 11) | (12U << 6) | (12U << 1);
    gp0[0x6C / 4] = cfg | 0U;
    run_cmd(gp0, 5);
    for (int i = 0; i < 12; i++) {
        gp0[0x78 / 4] = i;
        m0[i] = (double)(int16_t)(gp0[0x7C / 4] & 0xFFFF) / ACT_S;
    }
    gp0[0x6C / 4] = cfg | 1U;
    run_cmd(gp0, 5);
    for (int i = 0; i < 6; i++) {
        gp0[0x78 / 4] = i;
        m1[i] = (double)(int16_t)(gp0[0x7C / 4] & 0xFFFF) / ACT_S;
    }
}

static void rhs_18_fpga(volatile uint32_t *gp0, const double z18[18], double theta, double u,
                        double dz_out[18], double *i_out, double *re_out) {
    double z[18];
    for (int k = 0; k < 18; k++) z[k] = z18[k] * scales[k];
    double phi = z[0], phi2 = z[1], phi3 = z[2], phi4 = z[3];
    double q = z[4], qc1 = z[5], qc2 = z[6], p_ = z[7];
    double qm1 = z[8], pm1 = z[9], qm2 = z[10], pm2 = z[11];
    double qn = q / sq;

    double l1[22];
    fpga_lut1d(gp0, qn, l1);
    double fk = l1[0], e0 = l1[2], da0 = l1[3], ee = l1[4], dae = l1[5];

    double dot_w1 = 0.0, dot_w2 = 0.0, dot_dw = 0.0;
    for (int s = 0; s < 8; s++) {
        double lin = sat_a1[s] * (phi / sphi) + sat_a2[s] * (phi2 / sphi2);
        double zb = lin + sat_b[s];
        double delta = sigmoid(zb) - sig_b[s];
        double sp_term = softplus(zb) - sp_b[s] - sig_b[s] * lin;
        double wm = l1[6 + s], dwm = l1[14 + s];
        dot_w1 += wm * sat_a1[s] * delta;
        dot_w2 += wm * sat_a2[s] * delta;
        dot_dw += dwm * sp_term;
    }
    double i = (phi / L0) * e0 + (sphi / L0) * dot_w1;
    double i2 = (phi2 / L2) * ee + (sphi * sphi / (L0 * sphi2)) * dot_w2;
    double i3 = (phi3 / L3) * ee;
    double i4 = (phi4 / L4) * ee;
    double dH_dq = 0.5 * (phi * phi / L0) * e0 * da0
                 + (0.5 * phi2 * phi2 / L2 + 0.5 * phi3 * phi3 / L3 + 0.5 * phi4 * phi4 / L4) * ee * dae
                 + (sphi * sphi / L0) * dot_dw;

    double v = p_ / Mm, vm1 = pm1 / Mm1, vm2 = pm2 / Mm2;
    double l2i[4], l2v[4];
    fpga_lut2d(gp0, qn, i / si, l2i);
    fpga_lut2d(gp0, qn, v / sv, l2v);
    double bl = Bl0 * exp(clampd(alpha_Bl * theta, -0.25, 0.25)) * l2i[0];
    double rm = Rm0 * exp(clampd(alpha_Rm * theta, -0.4, 0.4)) * l2v[1];
    double r2 = R2_0 * l2i[2];
    double r3 = R3_0 * l2i[3];
    double re = Re0 * (1.0 + clampd(theta, -0.1, 0.5));

    double fc_arr[22];
    fpga_lut1d(gp0, qc1 / sq, fc_arr);
    double f_susp = (K0 * exp(clampd(alpha_K * theta, -0.35, 0.35))) * (q + sq * fk);
    double f_c1 = K2 * (qc1 + sq * fc_arr[1]);
    double f_c2 = K3 * qc2;

    double fm1 = Km1 * qm1, fd1 = Rm1 * (vm1 - v);
    double fm2 = Km2 * qm2, fd2 = Rm2 * (vm2 - v);
    double v2 = r2 * (i - i2), v3 = r3 * (i - i3), v4 = R4 * (i - i4);

    double dphi = u - re * i - v2 - v3 - v4 - bl * v;
    double dp = bl * i - dH_dq - f_susp - f_c1 - f_c2 - rm * v + fm1 + fd1 + fm2 + fd2;

    double feat[4] = { qn, v / sv, i / si, u / su };
    double ports[12], dmps[6];
    fpga_mlps(gp0, feat, ports, dmps);
    double c_i[6], c_v[6];
    for (int k = 0; k < 6; k++) {
        c_i[k] = 25.0 * tanh(ports[k] * 0.4);
        c_v[k] = 25.0 * tanh(ports[6 + k] * 0.4);
        dphi -= c_i[k] * z[12 + k];
        dp   -= c_v[k] * z[12 + k];
    }
    double dz[18];
    dz[0] = dphi; dz[1] = v2; dz[2] = v3; dz[3] = v4;
    dz[4] = v; dz[5] = v - f_c1 / Rc2; dz[6] = v - f_c2 / Rc3; dz[7] = dp;
    dz[8] = vm1 - v; dz[9] = -fm1 - fd1; dz[10] = vm2 - v; dz[11] = -fm2 - fd2;
    for (int r = 0; r < 6; r++) {
        double s_acc = 0.0;
        for (int c = 0; c < 6; c++) s_acc += S_skew[r * 6 + c] * z[12 + c];
        double dv = clampd(damp_base[r] * exp(1.2 * tanh(dmps[r])), 20.0, 20000.0);
        dz[12 + r] = s_acc - dv * z[12 + r] + c_i[r] * i + c_v[r] * v;
    }
    for (int k = 0; k < 18; k++) dz_out[k] = dz[k] * inv_scales[k];
    *i_out = i; *re_out = re;
}

static void observe_fpga(volatile uint32_t *gp0, const double z18[18], double y[3]) {
    double phi = z18[0] * scales[0], phi2 = z18[1] * scales[1];
    double q = z18[4] * scales[4], p_ = z18[7] * scales[7];
    double qm1 = z18[8] * scales[8], pm1 = z18[9] * scales[9];
    double qm2 = z18[10] * scales[10], pm2 = z18[11] * scales[11];
    double l1[22];
    fpga_lut1d(gp0, q / sq, l1);
    double dot = 0.0;
    for (int s = 0; s < 8; s++) {
        double lin = sat_a1[s] * (phi / sphi) + sat_a2[s] * (phi2 / sphi2);
        dot += l1[6 + s] * sat_a1[s] * (sigmoid(lin + sat_b[s]) - sig_b[s]);
    }
    y[0] = (phi / L0) * l1[2] + (sphi / L0) * dot;
    y[1] = q + mx_g[0] * qm1 + mx_g[1] * qm2;
    y[2] = p_ / Mm + mv[0] * (pm1 / Mm1) + mv[1] * (pm2 / Mm2);
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "Usage: %s <ph_closed_loop_40k.bin> [n_samples]\n", argv[0]); return 1; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    int32_t n_smp = 0, h_half_q27 = 0, n_sc = 0;
    if (fread(&n_smp, 4, 1, f) != 1 || fread(&h_half_q27, 4, 1, f) != 1 || fread(&n_sc, 4, 1, f) != 1) return 1;
    double *sc = malloc(n_sc * sizeof(double));
    int32_t m_inv[36 * 36];
    int16_t l1[22 * 256], l2[4 * 4096], mw[2048], mb[128], sl[256];
    float *u_gl = malloc((size_t)n_smp * 4 * sizeof(float));
    float *y_fp = malloc((size_t)n_smp * 3 * sizeof(float));
    float *y_ms = malloc((size_t)n_smp * 3 * sizeof(float));
    if (fread(sc, 8, n_sc, f) != (size_t)n_sc ||
        fread(m_inv, 4, 1296, f) != 1296 ||
        fread(l1, 2, 5632, f) != 5632 || fread(l2, 2, 16384, f) != 16384 ||
        fread(mw, 2, 2048, f) != 2048 || fread(mb, 2, 128, f) != 128 ||
        fread(sl, 2, 256, f) != 256 ||
        fread(u_gl, 4, (size_t)n_smp * 4, f) != (size_t)n_smp * 4 ||
        fread(y_fp, 4, (size_t)n_smp * 3, f) != (size_t)n_smp * 3 ||
        fread(y_ms, 4, (size_t)n_smp * 3, f) != (size_t)n_smp * 3) { fprintf(stderr, "short read\n"); return 1; }
    fclose(f);

    int run_n = (argc >= 3) ? atoi(argv[2]) : n_smp;
    if (run_n > n_smp) run_n = n_smp;

    int p = 0;
    dt=sc[p++]; h_step=sc[p++]; q_min=sc[p++]; q_max=sc[p++];
    si=sc[p++]; sq=sc[p++]; sv=sc[p++]; su=sc[p++]; sphi=sc[p++]; sphi2=sc[p++];
    alpha_K=sc[p++]; alpha_Rm=sc[p++]; alpha_Bl=sc[p++];
    Re0=sc[p++]; L0=sc[p++]; Bl0=sc[p++]; Mm=sc[p++]; Rm0=sc[p++]; K0=sc[p++];
    K2=sc[p++]; Rc2=sc[p++]; K3=sc[p++]; Rc3=sc[p++];
    L2=sc[p++]; R2_0=sc[p++]; L3=sc[p++]; R3_0=sc[p++]; L4=sc[p++]; R4=sc[p++];
    Mm1=sc[p++]; Km1=sc[p++]; Rm1=sc[p++]; Mm2=sc[p++]; Km2=sc[p++]; Rm2=sc[p++];
    k_th=sc[p++]; tau_th=sc[p++];
    for (int i=0;i<2;i++) mv[i]=sc[p++];
    for (int i=0;i<2;i++) mx_g[i]=sc[p++];
    for (int i=0;i<8;i++) sat_a1[i]=sc[p++];
    for (int i=0;i<8;i++) sat_a2[i]=sc[p++];
    for (int i=0;i<8;i++) { sat_b[i]=sc[p++]; sp_b[i]=softplus(sat_b[i]); sig_b[i]=sigmoid(sat_b[i]); }
    for (int i=0;i<19;i++) { scales[i]=sc[p++]; inv_scales[i]=1.0/scales[i]; }
    for (int i=0;i<19;i++) z0[i]=sc[p++];
    for (int i=0;i<36;i++) S_skew[i]=sc[p++];
    for (int i=0;i<6;i++) damp_base[i]=sc[p++];
    for (int i=0;i<22;i++) l1_sc[i]=sc[p++];
    for (int i=0;i<4;i++) l2_sc[i]=sc[p++];

    int mfd = open("/dev/mem", O_RDWR | O_SYNC);
    volatile uint32_t *gp0 = mmap(NULL, GP0_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, GP0_BASE);
    if (gp0[0] != EXPECT_ID) { fprintf(stderr, "ID mismatch: 0x%08X\n", gp0[0]); return 1; }

    /* Program 0xEBA200DB once */
    for (int l = 0; l < 6; l++) {
        gp0[0x14 / 4] = ((uint32_t)l << 16);
        for (int g = 0; g < 6; g++)
            for (int j = 0; j < 36; j++)
                gp0[0x18 / 4] = (uint32_t)m_inv[(g * 6 + l) * 36 + j];
    }
    gp0[0x10 / 4] = (uint32_t)h_half_q27;
    gp0[0x38 / 4] = 0; for (int i = 0; i < 5632; i++) gp0[0x3C / 4] = (uint32_t)(uint16_t)l1[i];
    gp0[0x40 / 4] = 0; for (int i = 0; i < 16384; i++) gp0[0x44 / 4] = (uint32_t)(uint16_t)l2[i];
    gp0[0x48 / 4] = 0; for (int i = 0; i < 2048; i++) gp0[0x4C / 4] = (uint32_t)(uint16_t)mw[i];
    gp0[0x50 / 4] = 0; for (int i = 0; i < 128; i++) gp0[0x54 / 4] = (uint32_t)(uint16_t)mb[i];
    gp0[0x58 / 4] = 0; for (int i = 0; i < 256; i++) gp0[0x5C / 4] = (uint32_t)(uint16_t)sl[i];

    double *yi = malloc(run_n * 8), *yx = malloc(run_n * 8), *yv = malloc(run_n * 8);
    double *rfi = malloc(run_n * 8), *rfx = malloc(run_n * 8), *rfv = malloc(run_n * 8);
    double *rmi = malloc(run_n * 8), *rmx = malloc(run_n * 8), *rmv = malloc(run_n * 8);
    for (int t = 0; t < run_n; t++) {
        rfi[t] = y_fp[t * 3 + 0]; rfx[t] = y_fp[t * 3 + 1]; rfv[t] = y_fp[t * 3 + 2];
        rmi[t] = y_ms[t * 3 + 0]; rmx[t] = y_ms[t * 3 + 1]; rmv[t] = y_ms[t * 3 + 2];
    }

    double z18[18];
    for (int k = 0; k < 18; k++) z18[k] = z0[k];
    double theta = z0[18] * scales[18];

    double t0 = now_s();
    for (int t = 0; t < run_n; t++) {
        double y[3];
        observe_fpga(gp0, z18, y);
        yi[t] = y[0]; yx[t] = y[1]; yv[t] = y[2];

        double i_cur = 0.0, re_cur = 0.0;
        for (int s = 0; s < 2; s++) {
            double u1 = u_gl[t * 4 + s * 2 + 0], u2 = u_gl[t * 4 + s * 2 + 1];
            double f0[18], k1[18], k2[18];
            rhs_18_fpga(gp0, z18, theta, u1, f0, &i_cur, &re_cur);

            /* Load z18 and init K = [f0, f0] on FPGA */
            gp0[0x24 / 4] = 0;
            for (int k = 0; k < 18; k++) gp0[0x28 / 4] = (uint32_t)to_q27(z18[k]);
            gp0[0x1C / 4] = 0;
            for (int k = 0; k < 18; k++) gp0[0x20 / 4] = (uint32_t)to_q27(f0[k] / K_DIV);
            for (int k = 0; k < 18; k++) gp0[0x20 / 4] = 0;
            run_cmd(gp0, 2);
            for (int k = 0; k < 18; k++) { k1[k] = f0[k]; k2[k] = f0[k]; }

            for (int it = 0; it < 2; it++) {
                double z1[18], z2[18], r1[18], r2[18], di = 0.0, dr = 0.0;
                for (int k = 0; k < 18; k++) {
                    z1[k] = z18[k] + h_step * (A11 * k1[k] + A12 * k2[k]);
                    z2[k] = z18[k] + h_step * (A21 * k1[k] + A22 * k2[k]);
                }
                rhs_18_fpga(gp0, z1, theta, u1, r1, &di, &dr);
                rhs_18_fpga(gp0, z2, theta, u2, r2, &di, &dr);
                /* Run chord update K <- K - M_inv_36 @ [k1-r1, k2-r2] on FPGA */
                gp0[0x1C / 4] = 0;
                for (int k = 0; k < 18; k++) gp0[0x20 / 4] = (uint32_t)to_q27((k1[k] - r1[k]) / K_DIV);
                for (int k = 0; k < 18; k++) gp0[0x20 / 4] = (uint32_t)to_q27((k2[k] - r2[k]) / K_DIV);
                run_cmd(gp0, 0);
                for (int k = 0; k < 18; k++) {
                    gp0[0x30 / 4] = k;      k1[k] = ((double)(int32_t)gp0[0x34 / 4] / Q27) * K_DIV;
                    gp0[0x30 / 4] = k + 18; k2[k] = ((double)(int32_t)gp0[0x34 / 4] / Q27) * K_DIV;
                }
            }
            /* Run GL2 step z <- z + (h/2)*(k1+k2) on FPGA */
            run_cmd(gp0, 1);
            for (int k = 0; k < 18; k++) {
                gp0[0x24 / 4] = k;
                z18[k] = (double)(int32_t)gp0[0x2C / 4] / Q27;
            }
        }
        if ((t & 15) == 0) theta += (16.0 * dt) * (k_th * re_cur * i_cur * i_cur - theta) / tau_th;
    }
    double el = now_s() - t0;

    double ei = nrmse_pct(yi, rfi, run_n), ex = nrmse_pct(yx, rfx, run_n), ev = nrmse_pct(yv, rfv, run_n);
    double mi = nrmse_pct(yi, rmi, run_n), mx = nrmse_pct(yx, rmx, run_n), mv_ = nrmse_pct(yv, rmv, run_n);
    printf("CLOSED_LOOP n=%d elapsed=%.2fs (%.1f smp/s, %.2f ms/smp)\n", run_n, el, run_n / el, 1e3 * el / run_n);
    printf("  vs FP64 : i=%.4f%% x=%.4f%% v=%.4f%% avg=%.4f%%\n", ei, ex, ev, (ei + ex + ev) / 3.0);
    printf("  vs MEAS : i=%.4f%% x=%.4f%% v=%.4f%% avg=%.4f%%\n", mi, mx, mv_, (mi + mx + mv_) / 3.0);
    return 0;
}
