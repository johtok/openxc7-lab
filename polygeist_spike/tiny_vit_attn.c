/* Minimal affine-friendly C kernel matching EBAZ4205 TinyViT (0xEBA200CD)
 * Target for Polygeist (cgeist -> affine/scf MLIR) loop-nest exploration spike.
 * Shapes: T=16 tokens, D=32 dim, C=10 classes.
 */
#include <stdint.h>

#define T 16
#define D 32
#define C 10

static inline int32_t clip_i7(int32_t v) {
    if (v > 127) return 127;
    if (v < -127) return -127;
    return v;
}

static inline int32_t clip_u7(int32_t v) {
    if (v < 0) return 0;
    if (v > 127) return 127;
    return v;
}

void tiny_vit_forward(
    const uint8_t qX[T][D],
    const int8_t  qPos[T][D],
    const int8_t  qWq[D][D],
    const int8_t  qWk[D][D],
    const int8_t  qWv[D][D],
    const int8_t  qWo[D][D],
    const int8_t  qWc[C][D],
    const int32_t ibc[C],
    const uint8_t exp_lut[256],
    int sh_q, int sh_k, int sh_v, int sh_s, int sh_o, int sh_res,
    int32_t logits[C]
) {
    int32_t qXp[T][D], Q[T][D], K[T][D], V[T][D];
    int32_t S[T][T], P[T][T], Ctx[T][D], Y[T][D];
    int32_t Ym[D];

    for (int t = 0; t < T; t++)
        for (int d = 0; d < D; d++)
            qXp[t][d] = clip_i7((int32_t)qX[t][d] + (int32_t)qPos[t][d]);

    for (int t = 0; t < T; t++) {
        for (int d = 0; d < D; d++) {
            int32_t sq = 0, sk = 0, sv = 0;
            for (int k = 0; k < D; k++) {
                sq += qXp[t][k] * (int32_t)qWq[d][k];
                sk += qXp[t][k] * (int32_t)qWk[d][k];
                sv += qXp[t][k] * (int32_t)qWv[d][k];
            }
            Q[t][d] = clip_i7(sq >> sh_q);
            K[t][d] = clip_i7(sk >> sh_k);
            V[t][d] = clip_i7(sv >> sh_v);
        }
    }

    for (int t = 0; t < T; t++) {
        int32_t smax = -2147483647;
        for (int s = 0; s < T; s++) {
            int32_t acc = 0;
            for (int d = 0; d < D; d++) acc += Q[t][d] * K[s][d];
            int32_t val = acc >> sh_s;
            S[t][s] = val;
            if (val > smax) smax = val;
        }
        int32_t esum = 0;
        int32_t E[T];
        for (int s = 0; s < T; s++) {
            int32_t diff = smax - S[t][s];
            if (diff < 0) diff = 0;
            if (diff > 255) diff = 255;
            E[s] = (int32_t)exp_lut[diff];
            esum += E[s];
        }
        if (esum < 1) esum = 1;
        for (int s = 0; s < T; s++) P[t][s] = (E[s] * 127) / esum;
    }

    for (int t = 0; t < T; t++) {
        for (int d = 0; d < D; d++) {
            int32_t acc = 0;
            for (int s = 0; s < T; s++) acc += P[t][s] * V[s][d];
            Ctx[t][d] = clip_i7(acc >> 7);
        }
    }

    for (int t = 0; t < T; t++) {
        for (int d = 0; d < D; d++) {
            int32_t acc = 0;
            for (int k = 0; k < D; k++) acc += Ctx[t][k] * (int32_t)qWo[d][k];
            int32_t y = (acc >> sh_o) + (qXp[t][d] >> sh_res);
            Y[t][d] = clip_u7(y);
        }
    }

    for (int d = 0; d < D; d++) {
        int32_t sum = 0;
        for (int t = 0; t < T; t++) sum += Y[t][d];
        Ym[d] = sum >> 4;
    }

    for (int c = 0; c < C; c++) {
        int32_t acc = ibc[c];
        for (int d = 0; d < D; d++) acc += Ym[d] * (int32_t)qWc[c][d];
        logits[c] = acc;
    }
}
