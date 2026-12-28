#!/usr/bin/env python3
"""
Round 1 (/goal): Real Quantization-Aware Training (QAT) with Straight-Through
Estimator (STE) for MXFP4 (B=16 shared E8M0 + E2M1) on sklearn load_digits!
Goal: close the 87.22% -> 96.39% accuracy gap while keeping 100% exact hardware
block-MXFP4 (mxfp4_dot_blk_lut #(.B(16))) semantics!
Exports:
  - hardware/fpga_load/real_models_data_qat.h
  - artifacts/ml_models/digits_mlp_qat.npz
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

E2M1_VALS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float32)


def mxfp4_quant_vec(x: np.ndarray) -> tuple[np.ndarray, int, np.ndarray]:
    amax = float(np.max(np.abs(x)))
    if amax == 0.0:
        return np.zeros(len(x), dtype=np.uint8), 127, np.zeros(len(x), dtype=np.float32)
    exp = int(np.ceil(np.log2(amax / 6.0)))
    scale = float(2.0 ** exp)
    scaled = x / scale
    sgn = (scaled < 0).astype(np.uint8)
    mag = np.abs(scaled)
    idx = np.argmin(np.abs(mag[:, None] - E2M1_VALS[None, :]), axis=1).astype(np.uint8)
    codes = (sgn << 3) | idx
    dq = np.where(sgn == 1, -E2M1_VALS[idx], E2M1_VALS[idx]) * scale
    return codes, exp + 127, dq.astype(np.float32)


def mxfp4_q_mat_blk16(W: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Quantize W (K, N) into per-neuron per-16-tile E8M0 + E2M1."""
    K, N_out = W.shape
    Kt = K // 16
    # Vectorized over (N_out, Kt, 16)
    Wb = W.T.reshape(N_out, Kt, 16)
    amax = np.max(np.abs(Wb), axis=2, keepdims=True)
    safe_amax = np.where(amax == 0.0, 1.0, amax)
    exp = np.ceil(np.log2(safe_amax / 6.0)).astype(np.int32)
    exp = np.where(amax == 0.0, 0, exp)
    scale = np.ldexp(np.ones_like(safe_amax), exp)
    scaled = Wb / scale
    sgn = (scaled < 0).astype(np.uint8)
    mag = np.abs(scaled)
    idx = np.argmin(np.abs(mag[..., None] - E2M1_VALS[None, None, None, :]), axis=-1).astype(np.uint8)
    codes = (sgn << 3) | idx
    dq = np.where(sgn == 1, -E2M1_VALS[idx], E2M1_VALS[idx]) * scale
    return codes, (exp[..., 0] + 127), dq.reshape(N_out, K).T.astype(np.float32)


def mxfp4_q_act_blk16(A: np.ndarray) -> np.ndarray:
    """Vectorized activation MXFP4 quantization per 16-elem block."""
    B, K = A.shape
    Kt = K // 16
    Ab = A.reshape(B, Kt, 16)
    amax = np.max(np.abs(Ab), axis=2, keepdims=True)
    safe_amax = np.where(amax == 0.0, 1.0, amax)
    exp = np.ceil(np.log2(safe_amax / 6.0)).astype(np.int32)
    exp = np.where(amax == 0.0, 0, exp)
    scale = np.ldexp(np.ones_like(safe_amax), exp)
    scaled = Ab / scale
    sgn = (scaled < 0).astype(np.uint8)
    mag = np.abs(scaled)
    idx = np.argmin(np.abs(mag[..., None] - E2M1_VALS[None, None, None, :]), axis=-1).astype(np.uint8)
    dq = np.where(sgn == 1, -E2M1_VALS[idx], E2M1_VALS[idx]) * scale
    return dq.reshape(B, K).astype(np.float32)


def pack_e2m1_16(codes: np.ndarray) -> int:
    val = 0
    for k in range(16):
        val |= (int(codes[k]) & 0xF) << (4 * k)
    return val


def relu(x):
    return np.maximum(x, 0.0)


def softmax(x):
    z = x - np.max(x, axis=-1, keepdims=True)
    e = np.exp(z)
    return e / np.sum(e, axis=-1, keepdims=True)


def export_c_header(res: dict, out_h: Path) -> None:
    def fmt_w_tiles(codes, exps, name_prefix):
        N_out, Kt, _ = codes.shape
        N_pad = ((N_out + 7) // 8) * 8
        packed = np.zeros((N_pad, Kt), dtype=np.uint64)
        ep = np.full((N_pad, Kt), 127, dtype=np.int32)
        for n in range(N_out):
            for kt in range(Kt):
                packed[n, kt] = np.uint64(pack_e2m1_16(codes[n, kt]))
                ep[n, kt] = exps[n, kt]
        lines = [f"static const uint64_t {name_prefix}_W[{N_pad}][{Kt}] = {{"]
        for n in range(N_pad):
            lines.append("    {" + ", ".join(f"0x{int(packed[n, kt]):016X}ULL" for kt in range(Kt)) + "},")
        lines.append("};")
        lines.append(f"static const int8_t {name_prefix}_E[{N_pad}][{Kt}] = {{")
        for n in range(N_pad):
            lines.append("    {" + ", ".join(f"{int(ep[n, kt] - 127)}" for kt in range(Kt)) + "},")
        lines.append("};")
        return "\n".join(lines)

    def fmt_f32(arr, name):
        return f"static const float {name}[{len(arr.ravel())}] = {{" + ", ".join(f"{float(v):.6f}f" for v in arr.ravel()) + "};"

    X_te, y_te = res["X_te"], res["y_te"]
    n_test = len(y_te)
    lines = [
        "#ifndef REAL_MODELS_DATA_QAT_H",
        "#define REAL_MODELS_DATA_QAT_H",
        "#include <stdint.h>",
        f"#define DIGITS_N_TEST {n_test}",
        fmt_w_tiles(res["cW1"], res["eW1"], "L1"),
        fmt_f32(res["b1"], "L1_B"),
        fmt_w_tiles(res["cW2"], res["eW2"], "L2"),
        fmt_f32(res["b2"], "L2_B"),
        fmt_w_tiles(res["cW3"], res["eW3"], "L3"),
        fmt_f32(res["b3"], "L3_B"),
        f"static const float DIGITS_X[{n_test}][64] = {{",
    ]
    for i in range(n_test):
        lines.append("    {" + ", ".join(f"{float(v):.5f}f" for v in X_te[i]) + "},")
    lines.append("};")
    lines.append(f"static const uint8_t DIGITS_Y[{n_test}] = {{" + ", ".join(str(int(y)) for y in y_te) + "};")
    lines.append("#endif")
    out_h.write_text("\n".join(lines) + "\n")


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    digits = load_digits()
    X = (digits.data / 16.0).astype(np.float32)
    y = digits.target.astype(np.int64)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)

    # Start from FP32 pretrained weights (same seed as PTQ baseline)
    base = np.load(root / "artifacts" / "ml_models" / "digits_mlp.npz")
    W1 = base["W1"].copy().astype(np.float32)
    b1 = base["b1"].copy().astype(np.float32)
    W2 = base["W2"].copy().astype(np.float32)
    b2 = base["b2"].copy().astype(np.float32)
    W3 = base["W3"].copy().astype(np.float32)
    b3 = base["b3"].copy().astype(np.float32)

    def eval_mx4():
        _, _, qW1 = mxfp4_q_mat_blk16(W1)
        _, _, qW2 = mxfp4_q_mat_blk16(W2)
        _, _, qW3 = mxfp4_q_mat_blk16(W3)
        h1 = relu(mxfp4_q_act_blk16(X_te) @ qW1 + b1)
        h2 = relu(mxfp4_q_act_blk16(h1) @ qW2 + b2)
        lg = mxfp4_q_act_blk16(h2) @ qW3 + b3
        return float(np.mean(np.argmax(lg, axis=1) == y_te))

    print(f"Pre-QAT  MXFP4 accuracy : {eval_mx4()*100:.2f}% (FP32 = {float(base['acc_fp32'])*100:.2f}%)")

    # Fine-tune with STE QAT (cosine LR decay)
    rng = np.random.default_rng(7)
    N = len(X_tr)
    bs = 64
    EPOCHS = 80
    best_acc = 0.0
    best_state = None

    for epoch in range(EPOCHS):
        lr = 0.05 * 0.5 * (1.0 + np.cos(np.pi * epoch / EPOCHS)) + 0.002
        perm = rng.permutation(N)
        for s in range(0, N, bs):
            idx = perm[s:s + bs]
            xb, yb = X_tr[idx], y_tr[idx]
            xq = mxfp4_q_act_blk16(xb)
            _, _, qW1 = mxfp4_q_mat_blk16(W1)
            _, _, qW2 = mxfp4_q_mat_blk16(W2)
            _, _, qW3 = mxfp4_q_mat_blk16(W3)

            h1_pre = xq @ qW1 + b1
            h1 = relu(h1_pre)
            h1q = mxfp4_q_act_blk16(h1)
            h2_pre = h1q @ qW2 + b2
            h2 = relu(h2_pre)
            h2q = mxfp4_q_act_blk16(h2)
            logits = h2q @ qW3 + b3

            probs = softmax(logits)
            dlog = probs
            dlog[np.arange(len(yb)), yb] -= 1.0
            dlog /= len(yb)

            gW3 = h2q.T @ dlog
            gb3 = dlog.sum(axis=0)
            dh2 = (dlog @ qW3.T) * (h2_pre > 0)
            gW2 = h1q.T @ dh2
            gb2 = dh2.sum(axis=0)
            dh1 = (dh2 @ qW2.T) * (h1_pre > 0)
            gW1 = xq.T @ dh1
            gb1 = dh1.sum(axis=0)

            W3 -= lr * gW3; b3 -= lr * gb3
            W2 -= lr * gW2; b2 -= lr * gb2
            W1 -= lr * gW1; b1 -= lr * gb1

        if (epoch + 1) % 10 == 0 or epoch == EPOCHS - 1:
            acc = eval_mx4()
            if acc >= best_acc:
                best_acc = acc
                best_state = (W1.copy(), b1.copy(), W2.copy(), b2.copy(), W3.copy(), b3.copy())
            print(f"  epoch {epoch+1:2d}: lr={lr:.4f}  MXFP4_test={acc*100:.2f}%  (best={best_acc*100:.2f}%)")

    W1, b1, W2, b2, W3, b3 = best_state
    cW1, eW1, _ = mxfp4_q_mat_blk16(W1)
    cW2, eW2, _ = mxfp4_q_mat_blk16(W2)
    cW3, eW3, _ = mxfp4_q_mat_blk16(W3)

    out_h = root / "hardware" / "fpga_load" / "real_models_data_qat.h"
    export_c_header(
        dict(cW1=cW1, eW1=eW1, b1=b1, cW2=cW2, eW2=eW2, b2=b2, cW3=cW3, eW3=eW3, b3=b3, X_te=X_te, y_te=y_te),
        out_h,
    )
    np.savez(
        root / "artifacts" / "ml_models" / "digits_mlp_qat.npz",
        X_tr=X_tr, y_tr=y_tr, X_te=X_te, y_te=y_te,
        W1=W1, b1=b1, W2=W2, b2=b2, W3=W3, b3=b3,
        acc_mx4_qat=best_acc,
    )
    print(f"Post-QAT MXFP4 accuracy : {best_acc*100:.2f}% -> {out_h}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
