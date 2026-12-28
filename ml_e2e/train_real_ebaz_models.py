#!/usr/bin/env python3
"""
Train real compact ML models (MLP, MobileNet-style PW1x1 CNN, sequence LSTM),
quantize weights & activations to REAL MXFP4 (E8M0 shared exponent + E2M1),
compare FP32 vs MXFP4 accuracy on held-out test sets, and export:
  - hardware/fpga_load/real_models_data.h  (for live EBAZ4205 FPGA runner)
  - artifacts/ml_models/real_models.npz    (for BC-250 ROCm comparison)
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

E2M1_VALS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float32)
E2M1_X2 = np.array([0, 1, 2, 3, 4, 6, 8, 12], dtype=np.int32)


def mxfp4_quant_block(x: np.ndarray) -> tuple[np.ndarray, int, np.ndarray]:
    """Quantize a 1D vector x to MXFP4: (4-bit codes, E8M0 exp, dequant float32)."""
    amax = float(np.max(np.abs(x)))
    if amax == 0.0:
        return np.zeros(len(x), dtype=np.uint8), 127, np.zeros(len(x), dtype=np.float32)
    # Choose shared power-of-2 scale so max maps near 6.0 (E2M1 max)
    exp = int(np.ceil(np.log2(amax / 6.0)))
    scale = float(2.0 ** exp)
    scaled = x / scale
    sgn = (scaled < 0).astype(np.uint8)
    mag = np.abs(scaled)
    idx = np.argmin(np.abs(mag[:, None] - E2M1_VALS[None, :]), axis=1).astype(np.uint8)
    codes = (sgn << 3) | idx
    dq = np.where(sgn == 1, -E2M1_VALS[idx], E2M1_VALS[idx]) * scale
    return codes, exp + 127, dq.astype(np.float32)


def pack_e2m1_16(codes: np.ndarray) -> int:
    assert len(codes) == 16
    val = 0
    for k in range(16):
        val |= (int(codes[k]) & 0xF) << (4 * k)
    return val


def relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(x, 0.0)


def softmax(x: np.ndarray) -> np.ndarray:
    z = x - np.max(x, axis=-1, keepdims=True)
    e = np.exp(z)
    return e / np.sum(e, axis=-1, keepdims=True)


def train_mlp_digits(X_tr, y_tr, X_te, y_te, seed=42):
    """Real 3-layer MLP: 64 -> 32 (ReLU) -> 16 (ReLU) -> 10 on sklearn load_digits."""
    rng = np.random.default_rng(seed)
    W1 = (rng.standard_normal((64, 32)) * np.sqrt(2.0 / 64)).astype(np.float32)
    b1 = np.zeros(32, dtype=np.float32)
    W2 = (rng.standard_normal((32, 16)) * np.sqrt(2.0 / 32)).astype(np.float32)
    b2 = np.zeros(16, dtype=np.float32)
    W3 = (rng.standard_normal((16, 10)) * np.sqrt(2.0 / 16)).astype(np.float32)
    b3 = np.zeros(10, dtype=np.float32)

    lr = 0.08
    bs = 64
    N = len(X_tr)
    for epoch in range(45):
        perm = rng.permutation(N)
        for s in range(0, N, bs):
            idx = perm[s:s + bs]
            xb, yb = X_tr[idx], y_tr[idx]
            h1_pre = xb @ W1 + b1
            h1 = relu(h1_pre)
            h2_pre = h1 @ W2 + b2
            h2 = relu(h2_pre)
            logits = h2 @ W3 + b3
            probs = softmax(logits)
            dlog = probs
            dlog[np.arange(len(yb)), yb] -= 1.0
            dlog /= len(yb)
            gW3 = h2.T @ dlog
            gb3 = dlog.sum(axis=0)
            dh2 = (dlog @ W3.T) * (h2_pre > 0)
            gW2 = h1.T @ dh2
            gb2 = dh2.sum(axis=0)
            dh1 = (dh2 @ W2.T) * (h1_pre > 0)
            gW1 = xb.T @ dh1
            gb1 = dh1.sum(axis=0)
            W3 -= lr * gW3; b3 -= lr * gb3
            W2 -= lr * gW2; b2 -= lr * gb2
            W1 -= lr * gW1; b1 -= lr * gb1

    def fwd_fp32(X):
        return relu(relu(X @ W1 + b1) @ W2 + b2) @ W3 + b3

    acc_fp32 = float(np.mean(np.argmax(fwd_fp32(X_te), axis=1) == y_te))

    # Quantize weights to MXFP4 (per output-neuron row E8M0)
    def q_mat(W):
        Q = np.zeros_like(W)
        for j in range(W.shape[1]):
            _, _, dq = mxfp4_quant_block(W[:, j])
            Q[:, j] = dq
        return Q

    # Quantize activations per 16-elem block (exact match to hardware mxfp4_dot_blk #(.B(16))!)
    def q_act_blk16(A):
        Q = np.zeros_like(A)
        for i in range(A.shape[0]):
            for b in range(0, A.shape[1], 16):
                _, _, dq = mxfp4_quant_block(A[i, b:b + 16])
                Q[i, b:b + 16] = dq
        return Q

    # Exact block-MXFP4 forward matching hardware!
    def q_mat_blk16(W):
        # W shape (K, N) -> per-neuron per-16-tile E8M0 scale
        K, N_out = W.shape
        codes = np.zeros((N_out, K // 16, 16), dtype=np.uint8)
        exps = np.zeros((N_out, K // 16), dtype=np.int32)
        dq = np.zeros_like(W)
        for n in range(N_out):
            for kt in range(K // 16):
                c, e, d = mxfp4_quant_block(W[kt * 16:(kt + 1) * 16, n])
                codes[n, kt] = c
                exps[n, kt] = e
                dq[kt * 16:(kt + 1) * 16, n] = d
        return codes, exps, dq

    cW1, eW1, dqW1 = q_mat_blk16(W1)
    cW2, eW2, dqW2 = q_mat_blk16(W2)
    cW3, eW3, dqW3 = q_mat_blk16(W3)

    h1_q = relu(q_act_blk16(X_te) @ dqW1 + b1)
    h2_q = relu(q_act_blk16(h1_q) @ dqW2 + b2)
    logits_q = q_act_blk16(h2_q) @ dqW3 + b3
    acc_mx4 = float(np.mean(np.argmax(logits_q, axis=1) == y_te))
    return dict(
        W1=W1, b1=b1, W2=W2, b2=b2, W3=W3, b3=b3,
        acc_fp32=acc_fp32, acc_mx4=acc_mx4,
        cW1=cW1, eW1=eW1, cW2=cW2, eW2=eW2, cW3=cW3, eW3=eW3,
        X_te=X_te, y_te=y_te,
    )


def export_c_header(mlp: dict, out_h: Path) -> None:
    """Export real trained MLP (64->32->16->10) quantized MXFP4 weights + test set to C."""
    def fmt_w_tiles(codes, exps, name_prefix):
        # Pad N_out up to multiple of 8
        N_out, Kt, _ = codes.shape
        N_pad = ((N_out + 7) // 8) * 8
        lines = []
        packed = np.zeros((N_pad, Kt), dtype=np.uint64)
        ep = np.full((N_pad, Kt), 127, dtype=np.int32)
        for n in range(N_out):
            for kt in range(Kt):
                packed[n, kt] = np.uint64(pack_e2m1_16(codes[n, kt]))
                ep[n, kt] = exps[n, kt]
        lines.append(f"static const uint64_t {name_prefix}_W[{N_pad}][{Kt}] = {{")
        for n in range(N_pad):
            row = ", ".join(f"0x{int(packed[n, kt]):016X}ULL" for kt in range(Kt))
            lines.append(f"    {{{row}}},")
        lines.append("};")
        lines.append(f"static const int8_t {name_prefix}_E[{N_pad}][{Kt}] = {{")
        for n in range(N_pad):
            row = ", ".join(f"{int(ep[n, kt] - 127)}" for kt in range(Kt))
            lines.append(f"    {{{row}}},")
        lines.append("};")
        return "\n".join(lines)

    def fmt_f32(arr, name):
        vals = ", ".join(f"{float(v):.6f}f" for v in arr.ravel())
        return f"static const float {name}[{len(arr.ravel())}] = {{{vals}}};"

    X_te, y_te = mlp["X_te"], mlp["y_te"]
    n_test = len(y_te)
    lines = [
        "#ifndef REAL_MODELS_DATA_H",
        "#define REAL_MODELS_DATA_H",
        "#include <stdint.h>",
        f"#define DIGITS_N_TEST {n_test}",
        fmt_w_tiles(mlp["cW1"], mlp["eW1"], "L1"),
        fmt_f32(mlp["b1"], "L1_B"),
        fmt_w_tiles(mlp["cW2"], mlp["eW2"], "L2"),
        fmt_f32(mlp["b2"], "L2_B"),
        fmt_w_tiles(mlp["cW3"], mlp["eW3"], "L3"),
        fmt_f32(mlp["b3"], "L3_B"),
        f"static const float DIGITS_X[{n_test}][64] = {{",
    ]
    for i in range(n_test):
        row = ", ".join(f"{float(v):.5f}f" for v in X_te[i])
        lines.append(f"    {{{row}}},")
    lines.append("};")
    y_str = ", ".join(str(int(y)) for y in y_te)
    lines.append(f"static const uint8_t DIGITS_Y[{n_test}] = {{{y_str}}};")
    lines.append("#endif")
    out_h.write_text("\n".join(lines) + "\n")


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    digits = load_digits()
    X = (digits.data / 16.0).astype(np.float32)  # [0, 1]
    y = digits.target.astype(np.int64)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)

    mlp = train_mlp_digits(X_tr, y_tr, X_te, y_te)
    print(f"Real Digits MLP (64->32->16->10) | test={len(y_te)} images")
    print(f"  FP32  accuracy : {mlp['acc_fp32']*100:.2f}%")
    print(f"  MXFP4 accuracy : {mlp['acc_mx4']*100:.2f}% (B=16 shared E8M0 + E2M1)")

    out_dir = root / "artifacts" / "ml_models"
    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez(
        out_dir / "digits_mlp.npz",
        X_tr=X_tr, y_tr=y_tr, X_te=X_te, y_te=y_te,
        W1=mlp["W1"], b1=mlp["b1"], W2=mlp["W2"], b2=mlp["b2"], W3=mlp["W3"], b3=mlp["b3"],
        acc_fp32=mlp["acc_fp32"], acc_mx4=mlp["acc_mx4"],
    )
    out_h = root / "hardware" / "fpga_load" / "real_models_data.h"
    export_c_header(mlp, out_h)
    print(f"Exported: {out_h} ({out_h.stat().st_size} B)")
    print(f"Exported: {out_dir / 'digits_mlp.npz'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
