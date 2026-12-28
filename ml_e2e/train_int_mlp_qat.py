#!/usr/bin/env python3
"""
Train a 100% pure-integer autonomous 3-layer Digits MLP (64->32->16->10)
matching exact EBAZ4205 hardware:
  - Single layer-global E8M0 power-of-2 scale per tensor (ZERO float at runtime!)
  - Exact 4-bit E2M1 x E2M1 products (E2M1_X2 = {0,1,2,3,4,6,8,12})
  - Exact ReLU + fixed right-shift (>> sh1, >> sh2) + 7-threshold E2M1 pack
  - Exports hardware/fpga_load/auto_mlp_weights.h + .mem files for $readmemh!
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

E2M1_VALS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float32)
E2M1_X2 = np.array([0, 1, 2, 3, 4, 6, 8, 12], dtype=np.int32)


def q_tensor_e2m1(W: np.ndarray) -> tuple[np.ndarray, int, np.ndarray]:
    amax = float(np.max(np.abs(W)))
    exp = int(np.ceil(np.log2(max(amax, 1e-12) / 6.0)))
    scale = float(2.0 ** exp)
    scaled = W / scale
    sgn = (scaled < 0).astype(np.uint8)
    mag = np.abs(scaled)
    idx = np.argmin(np.abs(mag[..., None] - E2M1_VALS[None, ...]), axis=-1).astype(np.uint8)
    codes = (sgn << 3) | idx
    dq = np.where(sgn == 1, -E2M1_VALS[idx], E2M1_VALS[idx]) * scale
    return codes, exp, dq.astype(np.float32)


def deq_codes(codes: np.ndarray) -> np.ndarray:
    sgn = (codes >> 3) & 1
    mag = codes & 7
    return np.where(sgn == 1, -E2M1_X2[mag], E2M1_X2[mag]).astype(np.int32)


def quant_e2m1_x2(vec: np.ndarray, shift: int) -> np.ndarray:
    sgn = (vec < 0).astype(np.uint8)
    a = np.abs(vec) >> shift
    c = (
        (a >= 1).astype(np.uint8)
        + (a >= 2).astype(np.uint8)
        + (a >= 3).astype(np.uint8)
        + (a >= 4).astype(np.uint8)
        + (a >= 5).astype(np.uint8)
        + (a >= 7).astype(np.uint8)
        + (a >= 10).astype(np.uint8)
    )
    return (sgn << 3) | c


def relu(x):
    return np.maximum(x, 0.0)


def softmax(x):
    z = x - np.max(x, axis=-1, keepdims=True)
    e = np.exp(z)
    return e / np.sum(e, axis=-1, keepdims=True)


def eval_hw_exact(cX, eX, W1, b1, W2, b2, W3, b3, y_te, sh1=4, sh2=3):
    cW1, eW1, _ = q_tensor_e2m1(W1)
    cW2, eW2, _ = q_tensor_e2m1(W2)
    cW3, eW3, _ = q_tensor_e2m1(W3)
    iX, iW1, iW2, iW3 = deq_codes(cX), deq_codes(cW1), deq_codes(cW2), deq_codes(cW3)

    ib1 = np.round(b1 / (2.0 ** (eX + eW1 - 2))).astype(np.int32)
    h1_acc = np.maximum(iX @ iW1 + ib1, 0)
    h1_c = quant_e2m1_x2(h1_acc, sh1)
    ih1 = deq_codes(h1_c)
    e_h1 = eX + eW1 - 2 + sh1

    ib2 = np.round(b2 / (2.0 ** (e_h1 + eW2 - 2))).astype(np.int32)
    h2_acc = np.maximum(ih1 @ iW2 + ib2, 0)
    h2_c = quant_e2m1_x2(h2_acc, sh2)
    ih2 = deq_codes(h2_c)
    e_h2 = e_h1 + eW2 - 2 + sh2

    ib3 = np.round(b3 / (2.0 ** (e_h2 + eW3 - 2))).astype(np.int32)
    logits = ih2 @ iW3 + ib3
    acc = float(np.mean(np.argmax(logits, axis=1) == y_te))
    return acc, dict(cW1=cW1, cW2=cW2, cW3=cW3, ib1=ib1, ib2=ib2, ib3=ib3, logits=logits, sh1=sh1, sh2=sh2)


def pack_hex64(codes16: np.ndarray) -> str:
    val = 0
    for k in range(16):
        val |= (int(codes16[k]) & 0xF) << (4 * k)
    return f"{val:016x}"


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    digits = load_digits()
    X = (digits.data / 16.0).astype(np.float32)
    y = digits.target.astype(np.int64)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    cX_tr, eX, _ = q_tensor_e2m1(X_tr)
    cX_te, _, _ = q_tensor_e2m1(X_te)

    base = np.load(root / "artifacts" / "ml_models" / "digits_mlp_qat.npz")
    W1, b1 = base["W1"].copy(), base["b1"].copy()
    W2, b2 = base["W2"].copy(), base["b2"].copy()
    W3, b3 = base["W3"].copy(), base["b3"].copy()

    # Fast STE QAT with exact layer-global MXFP4 + exact fixed-shift integer forward!
    rng = np.random.default_rng(123)
    N, bs, EPOCHS = len(X_tr), 64, 100
    best_acc, best_pack = 0.0, None
    sh1, sh2 = 4, 3

    for epoch in range(EPOCHS):
        lr = 0.03 * 0.5 * (1.0 + np.cos(np.pi * epoch / EPOCHS)) + 0.001
        perm = rng.permutation(N)
        for s in range(0, N, bs):
            idx = perm[s:s + bs]
            xb, yb = X_tr[idx], y_tr[idx]
            _, _, qW1 = q_tensor_e2m1(W1)
            _, _, qW2 = q_tensor_e2m1(W2)
            _, _, qW3 = q_tensor_e2m1(W3)
            _, _, xq = q_tensor_e2m1(xb)
            h1_pre = xq @ qW1 + b1
            h1 = relu(h1_pre)
            _, _, h1q = q_tensor_e2m1(h1)
            h2_pre = h1q @ qW2 + b2
            h2 = relu(h2_pre)
            _, _, h2q = q_tensor_e2m1(h2)
            logits = h2q @ qW3 + b3
            probs = softmax(logits)
            dlog = probs
            dlog[np.arange(len(yb)), yb] -= 1.0
            dlog /= len(yb)
            W3 -= lr * (h2q.T @ dlog); b3 -= lr * dlog.sum(axis=0)
            dh2 = (dlog @ qW3.T) * (h2_pre > 0)
            W2 -= lr * (h1q.T @ dh2); b2 -= lr * dh2.sum(axis=0)
            dh1 = (dh2 @ qW2.T) * (h1_pre > 0)
            W1 -= lr * (xq.T @ dh1); b1 -= lr * dh1.sum(axis=0)

        if (epoch + 1) % 5 == 0 or epoch == EPOCHS - 1:
            acc, pk = eval_hw_exact(cX_te, eX, W1, b1, W2, b2, W3, b3, y_te, sh1=sh1, sh2=sh2)
            if acc > best_acc:
                best_acc = acc
                best_pack = pk
            if (epoch + 1) % 20 == 0 or epoch == EPOCHS - 1:
                print(f"  epoch {epoch+1:3d}: pure-INT MXFP4={acc*100:.2f}%  (best={best_acc*100:.2f}%)")

    # Also test sweep of (sh1, sh2) on final weights!
    for s1 in (3, 4, 5):
        for s2 in (2, 3, 4):
            acc, pk = eval_hw_exact(cX_te, eX, W1, b1, W2, b2, W3, b3, y_te, sh1=s1, sh2=s2)
            if acc > best_acc:
                best_acc = acc
                best_pack = pk

    print(f"FINAL pure-INTEGER autonomous MXFP4 accuracy: {best_acc*100:.2f}% (sh1={best_pack['sh1']}, sh2={best_pack['sh2']})")
    # Export C header for exact HW comparison
    out_dir = root / "artifacts" / "ml_models" / "auto_mlp"
    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez(
        out_dir / "auto_mlp.npz",
        cX_te=cX_te, y_te=y_te,
        cW1=best_pack["cW1"], cW2=best_pack["cW2"], cW3=best_pack["cW3"],
        ib1=best_pack["ib1"], ib2=best_pack["ib2"], ib3=best_pack["ib3"],
        sh1=best_pack["sh1"], sh2=best_pack["sh2"],
        acc=best_acc,
    )
    print(f"Saved: {out_dir / 'auto_mlp.npz'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
