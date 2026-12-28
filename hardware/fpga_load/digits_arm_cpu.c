#include <stdio.h>
#include <time.h>
#include "real_models_data.h"
static double now_us(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3; }
static const float E2M1_VAL[8] = {0.0f,0.5f,1.0f,1.5f,2.0f,3.0f,4.0f,6.0f};
int main(void) {
    /* Dequantize L1/L2/L3 to float32 for clean ARM Cortex-A9 CPU inference timing */
    float W1[64][32], W2[32][16], W3[16][10];
    for (int n = 0; n < 32; n++)
        for (int kt = 0; kt < 4; kt++) {
            float sc = 1.0f; int e = L1_E[n][kt];
            while (e > 0) { sc *= 2.0f; e--; } while (e < 0) { sc *= 0.5f; e++; }
            for (int k = 0; k < 16; k++) {
                uint8_t c = (L1_W[n][kt] >> (4*k)) & 0xF;
                W1[kt*16+k][n] = ((c & 8) ? -E2M1_VAL[c&7] : E2M1_VAL[c&7]) * sc;
            }
        }
    for (int n = 0; n < 16; n++)
        for (int kt = 0; kt < 2; kt++) {
            float sc = 1.0f; int e = L2_E[n][kt];
            while (e > 0) { sc *= 2.0f; e--; } while (e < 0) { sc *= 0.5f; e++; }
            for (int k = 0; k < 16; k++) {
                uint8_t c = (L2_W[n][kt] >> (4*k)) & 0xF;
                W2[kt*16+k][n] = ((c & 8) ? -E2M1_VAL[c&7] : E2M1_VAL[c&7]) * sc;
            }
        }
    for (int n = 0; n < 10; n++) {
        float sc = 1.0f; int e = L3_E[n][0];
        while (e > 0) { sc *= 2.0f; e--; } while (e < 0) { sc *= 0.5f; e++; }
        for (int k = 0; k < 16; k++) {
            uint8_t c = (L3_W[n][0] >> (4*k)) & 0xF;
            W3[k][n] = ((c & 8) ? -E2M1_VAL[c&7] : E2M1_VAL[c&7]) * sc;
        }
    }
    int ITERS = 20, ok = 0;
    double t0 = now_us();
    for (int it = 0; it < ITERS; it++) {
        ok = 0;
        for (int s = 0; s < DIGITS_N_TEST; s++) {
            float h1[32], h2[16], o[10];
            for (int n = 0; n < 32; n++) { float a = L1_B[n]; for (int k = 0; k < 64; k++) a += DIGITS_X[s][k]*W1[k][n]; h1[n] = a > 0 ? a : 0; }
            for (int n = 0; n < 16; n++) { float a = L2_B[n]; for (int k = 0; k < 32; k++) a += h1[k]*W2[k][n]; h2[n] = a > 0 ? a : 0; }
            for (int n = 0; n < 10; n++) { float a = L3_B[n]; for (int k = 0; k < 16; k++) a += h2[k]*W3[k][n]; o[n] = a; }
            int p = 0; for (int n = 1; n < 10; n++) if (o[n] > o[p]) p = n;
            if (p == DIGITS_Y[s]) ok++;
        }
    }
    double dt_ms = (now_us() - t0) / 1000.0 / ITERS;
    printf("ARM Cortex-A9 PS FP32: acc=%d/%d (%.2f%%) wall=%.2f ms (%.1f img/s)\n",
           ok, DIGITS_N_TEST, 100.0*ok/DIGITS_N_TEST, dt_ms, DIGITS_N_TEST*1000.0/dt_ms);
    return 0;
}
