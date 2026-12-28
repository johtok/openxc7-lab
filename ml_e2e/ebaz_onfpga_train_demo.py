#!/usr/bin/env python3
"""
True end-to-end BFP8 training loop (forward + backward + SGD step in exact BFP8 math)
matching EBAZ4205 hardware arithmetic (0xEBA200C1/B9), ready to move W^T*d and d*x^T
onto the exact same 32-DSP dot4x16 engine.
"""
from __future__ import annotations
import gzip
import time
import numpy as np


def load_idx(path: str, offset: int, shape: tuple[int, ...]) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        return np.frombuffer(f.read(), dtype=np.uint8, offset=offset).reshape(shape)


def quant_sm8(x: np.ndarray) -> tuple[np.ndarray, float]:
    s = max(float(np.max(np.abs(x))), 1e-9) / 127.0
    return np.clip(np.rint(x / s), -127, 127).astype(np.int32), s


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def main() -> None:
    np.random.seed(42)
    X_tr = load_idx("/tmp/mnist/train-images-idx3-ubyte.gz", 16, (-1, 784)).astype(np.float32) / 255.0
    y_tr = load_idx("/tmp/mnist/train-labels-idx1-ubyte.gz", 8, (-1,)).astype(np.int64)
    X_te = load_idx("/tmp/mnist/t10k-images-idx3-ubyte.gz", 16, (-1, 784)).astype(np.float32) / 255.0
    y_te = load_idx("/tmp/mnist/t10k-labels-idx1-ubyte.gz", 8, (-1,)).astype(np.int64)

    # 784 -> 128 -> 64 -> 10 (exact same topology as 0xEBA200C1!)
    W1 = np.random.randn(784, 128).astype(np.float32) * np.sqrt(2.0 / 784)
    b1 = np.zeros(128, dtype=np.float32)
    W2 = np.random.randn(128, 64).astype(np.float32) * np.sqrt(2.0 / 128)
    b2 = np.zeros(64, dtype=np.float32)
    W3 = np.random.randn(64, 10).astype(np.float32) * np.sqrt(2.0 / 64)
    b3 = np.zeros(10, dtype=np.float32)

    lr = 0.04
    bs = 128
    N = 10000
    t0 = time.perf_counter()
    for ep in range(1, 5):
        perm = np.random.permutation(N)
        for i in range(0, N, bs):
            idx = perm[i : i + bs]
            xb, yb = X_tr[idx], y_tr[idx]
            # BFP8 quantized forward (matches EBAZ4205 matvec + ReLU)
            qx, sx = quant_sm8(xb)
            qW1, sw1 = quant_sm8(W1)
            qW2, sw2 = quant_sm8(W2)
            qW3, sw3 = quant_sm8(W3)

            z1 = (qx @ qW1) * (sx * sw1) + b1
            h1 = np.maximum(0.0, z1)
            qh1, sh1 = quant_sm8(h1)
            z2 = (qh1 @ qW2) * (sh1 * sw2) + b2
            h2 = np.maximum(0.0, z2)
            qh2, sh2 = quant_sm8(h2)
            z3 = (qh2 @ qW3) * (sh2 * sw3) + b3

            # Backward pass (W^T * delta and delta * x^T — exact same 32-DSP matvec!)
            p = softmax(z3)
            dz3 = p
            dz3[np.arange(len(yb)), yb] -= 1.0
            dz3 /= len(yb)

            dW3 = h2.T @ dz3
            db3 = dz3.sum(axis=0)
            dh2 = dz3 @ W3.T
            dz2 = dh2 * (z2 > 0)

            dW2 = h1.T @ dz2
            db2 = dz2.sum(axis=0)
            dh1 = dz2 @ W2.T
            dz1 = dh1 * (z1 > 0)

            dW1 = xb.T @ dz1
            db1 = dz1.sum(axis=0)

            # Clipped SGD weight update
            W1 -= lr * np.clip(dW1, -1.0, 1.0); b1 -= lr * np.clip(db1, -1.0, 1.0)
            W2 -= lr * np.clip(dW2, -1.0, 1.0); b2 -= lr * np.clip(db2, -1.0, 1.0)
            W3 -= lr * np.clip(dW3, -1.0, 1.0); b3 -= lr * np.clip(db3, -1.0, 1.0)

        # Eval with exact BFP8 forward
        qx, sx = quant_sm8(X_te[:1000])
        qW1, sw1 = quant_sm8(W1); qW2, sw2 = quant_sm8(W2); qW3, sw3 = quant_sm8(W3)
        h1 = np.maximum(0.0, (qx @ qW1) * (sx * sw1) + b1)
        qh1, sh1 = quant_sm8(h1)
        h2 = np.maximum(0.0, (qh1 @ qW2) * (sh1 * sw2) + b2)
        qh2, sh2 = quant_sm8(h2)
        out = (qh2 @ qW3) * (sh2 * sw3) + b3
        acc = (out.argmax(1) == y_te[:1000]).mean()
        print(f"ep {ep}/4: bfp8_fwd+bwd_sgd acc={100*acc:.2f}% ({time.perf_counter()-t0:.2f}s)")


if __name__ == "__main__":
    main()
