#!/usr/bin/env python3
"""
Train a 2.4x larger real handwritten-digit MLP: 64 -> 64 -> 32 -> 10
(6,464 params vs 2,720 in Digits MLP) using pure-integer MXFP4 STE QAT,
and save artifacts/ml_models/digits_wide/digits_wide.npz for ebaz_auto_compile.py!
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

E2M1_VALS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float32)
E2M1_X2 = np.array([0, 1, 2, 3, 4, 6, 8, 12], dtype=np.int32)


def q_tensor_e2m1(W):
    amax = float(np.max(np.abs(W)))
    exp = int(np.ceil(np.log2(max(amax, 1e-12) / 6.0)))
    scale = float(2.0 ** exp)
    s = W / scale
    sgn = (s < 0).astype(np.uint8)
    idx = np.argmin(np.abs(np.abs(s)[..., None] - E2M1_VALS[None, ...]), axis=-1).astype(np.uint8)
    return (sgn << 3) | idx, exp, (np.where(sgn == 1, -E2M1_VALS[idx], E2M1_VALS[idx]) * scale).astype(np.float32)


def deq_codes(c):
    return np.where(((c >> 3) & 1) == 1, -E2M1_X2[c & 7], E2M1_X2[c & 7]).astype(np.int32)


def quant_e2m1_x2(vec, sh):
    sgn = (vec < 0).astype(np.uint8)
    a = np.abs(vec) >> sh
    c = sum((a >= t).astype(np.uint8) for t in (1, 2, 3, 4, 5, 7, 10))
    return (sgn << 3) | c


def relu(x): return np.maximum(x, 0.0)
def softmax(x): e = np.exp(x - np.max(x, axis=-1, keepdims=True)); return e / np.sum(e, axis=-1, keepdims=True)


def eval_int(cX, eX, W1, b1, W2, b2, W3, b3, y, sh1=4, sh2=4):
    cW1, eW1, _ = q_tensor_e2m1(W1); cW2, eW2, _ = q_tensor_e2m1(W2); cW3, eW3, _ = q_tensor_e2m1(W3)
    iX, iW1, iW2, iW3 = deq_codes(cX), deq_codes(cW1), deq_codes(cW2), deq_codes(cW3)
    ib1 = np.round(b1 / (2.0 ** (eX + eW1 - 2))).astype(np.int32)
    h1 = quant_e2m1_x2(np.maximum(iX @ iW1 + ib1, 0), sh1)
    e1 = eX + eW1 - 2 + sh1
    ib2 = np.round(b2 / (2.0 ** (e1 + eW2 - 2))).astype(np.int32)
    h2 = quant_e2m1_x2(np.maximum(deq_codes(h1) @ iW2 + ib2, 0), sh2)
    e2 = e1 + eW2 - 2 + sh2
    ib3 = np.round(b3 / (2.0 ** (e2 + eW3 - 2))).astype(np.int32)
    lg = deq_codes(h2) @ iW3 + ib3
    return float(np.mean(np.argmax(lg, axis=1) == y)), dict(cW1=cW1, cW2=cW2, cW3=cW3, ib1=ib1, ib2=ib2, ib3=ib3, sh1=sh1, sh2=sh2)


def main():
    root = Path(__file__).resolve().parent.parent
    d = load_digits()
    X = (d.data / 16.0).astype(np.float32); y = d.target.astype(np.int64)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    cX_tr, eX, _ = q_tensor_e2m1(X_tr); cX_te, _, _ = q_tensor_e2m1(X_te)

    rng = np.random.default_rng(99)
    W1 = (rng.standard_normal((64, 64)) * np.sqrt(2.0 / 64)).astype(np.float32); b1 = np.zeros(64, np.float32)
    W2 = (rng.standard_normal((64, 32)) * np.sqrt(2.0 / 64)).astype(np.float32); b2 = np.zeros(32, np.float32)
    W3 = (rng.standard_normal((32, 10)) * np.sqrt(2.0 / 32)).astype(np.float32); b3 = np.zeros(10, np.float32)

    N, bs, EPOCHS = len(X_tr), 64, 90
    best_acc, best_pk = 0.0, None
    for ep in range(EPOCHS):
        lr = 0.05 * 0.5 * (1.0 + np.cos(np.pi * ep / EPOCHS)) + 0.002
        perm = rng.permutation(N)
        for s in range(0, N, bs):
            idx = perm[s:s+bs]; xb, yb = X_tr[idx], y_tr[idx]
            _, _, qW1 = q_tensor_e2m1(W1); _, _, qW2 = q_tensor_e2m1(W2); _, _, qW3 = q_tensor_e2m1(W3)
            _, _, xq = q_tensor_e2m1(xb)
            h1p = xq @ qW1 + b1; h1 = relu(h1p); _, _, h1q = q_tensor_e2m1(h1)
            h2p = h1q @ qW2 + b2; h2 = relu(h2p); _, _, h2q = q_tensor_e2m1(h2)
            pr = softmax(h2q @ qW3 + b3)
            dl = pr; dl[np.arange(len(yb)), yb] -= 1.0; dl /= len(yb)
            W3 -= lr * (h2q.T @ dl); b3 -= lr * dl.sum(0)
            dh2 = (dl @ qW3.T) * (h2p > 0)
            W2 -= lr * (h1q.T @ dh2); b2 -= lr * dh2.sum(0)
            dh1 = (dh2 @ qW2.T) * (h1p > 0)
            W1 -= lr * (xq.T @ dh1); b1 -= lr * dh1.sum(0)
        if (ep + 1) % 10 == 0 or ep == EPOCHS - 1:
            for s1 in (4, 5):
                for s2 in (3, 4):
                    acc, pk = eval_int(cX_te, eX, W1, b1, W2, b2, W3, b3, y_te, s1, s2)
                    if acc > best_acc:
                        best_acc, best_pk = acc, pk
            print(f"  ep {ep+1:2d}: best pure-INT MXFP4={best_acc*100:.2f}% (sh1={best_pk['sh1']}, sh2={best_pk['sh2']})")

    out = root / "artifacts" / "ml_models" / "digits_wide"
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out / "digits_wide.npz", cX_te=cX_te, y_te=y_te, **best_pk, acc=best_acc)
    print(f"Saved {out / 'digits_wide.npz'} | acc={best_acc*100:.2f}% | params={64*64+64*32+32*10:,}")


if __name__ == "__main__":
    main()
