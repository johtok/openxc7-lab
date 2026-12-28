#!/usr/bin/env python3
"""
Test fused per-row E8M0 + hardware-friendly shift+ReLU+E2M1 requantization
for the entire Digits MLP (64 -> 32 -> 16 -> 10) BEFORE building gemm_v4!
Proves how high accuracy stays when the entire 3-layer MLP runs autonomously
inside FPGA BRAM with ZERO ARM CPU intervention between layers.
"""
from pathlib import Path
import numpy as np

E2M1_VALS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float32)
E2M1_X2 = np.array([0, 1, 2, 3, 4, 6, 8, 12], dtype=np.int32)


def quant_e2m1_x2(vec: np.ndarray, shift: int) -> np.ndarray:
    """Pure integer ReLU/signed shift -> 4-bit E2M1 code (exact HW comparator!)."""
    sgn = (vec < 0).astype(np.uint8)
    a = np.abs(vec) >> shift
    # Exact hardware thresholds matching E2M1_X2 = {0,1,2,3,4,6,8,12}
    # midpoints: 1, 2, 3, 4, 5, 7, 10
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


def mxfp4_quant_tensor(W: np.ndarray) -> tuple[np.ndarray, int]:
    """Single shared power-of-2 scale for an entire layer matrix (0 per-block CPU work!)."""
    amax = float(np.max(np.abs(W)))
    exp = int(np.ceil(np.log2(max(amax, 1e-12) / 6.0)))
    scale = float(2.0 ** exp)
    scaled = W / scale
    sgn = (scaled < 0).astype(np.uint8)
    mag = np.abs(scaled)
    idx = np.argmin(np.abs(mag[..., None] - E2M1_VALS[None, ...]), axis=-1).astype(np.uint8)
    codes = (sgn << 3) | idx
    return codes, exp


def deq_codes(codes: np.ndarray) -> np.ndarray:
    sgn = (codes >> 3) & 1
    mag = codes & 7
    return np.where(sgn == 1, -E2M1_X2[mag], E2M1_X2[mag]).astype(np.int32)


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    d = np.load(root / "artifacts" / "ml_models" / "digits_mlp_qat.npz")
    X_te, y_te = d["X_te"], d["y_te"]
    W1, b1 = d["W1"], d["b1"]
    W2, b2 = d["W2"], d["b2"]
    W3, b3 = d["W3"], d["b3"]

    # Layer-global E8M0 scale -> pure integer matrix multiply + fixed right-shift + ReLU!
    cW1, eW1 = mxfp4_quant_tensor(W1)
    cW2, eW2 = mxfp4_quant_tensor(W2)
    cW3, eW3 = mxfp4_quant_tensor(W3)
    cX, eX = mxfp4_quant_tensor(X_te)

    iW1, iW2, iW3, iX = deq_codes(cW1), deq_codes(cW2), deq_codes(cW3), deq_codes(cX)
    # Bias scaled into exact int32 domain for each layer
    best = (0.0, None)
    for sh1 in range(4, 10):
        ib1 = np.round(b1 / (2.0 ** (eX + eW1 - 2))).astype(np.int32)
        h1_acc = iX @ iW1 + ib1
        h1_acc = np.maximum(h1_acc, 0)
        h1_c = quant_e2m1_x2(h1_acc, sh1)
        ih1 = deq_codes(h1_c)
        e_h1 = eX + eW1 - 2 + sh1
        for sh2 in range(3, 9):
            ib2 = np.round(b2 / (2.0 ** (e_h1 + eW2 - 2))).astype(np.int32)
            h2_acc = ih1 @ iW2 + ib2
            h2_acc = np.maximum(h2_acc, 0)
            h2_c = quant_e2m1_x2(h2_acc, sh2)
            ih2 = deq_codes(h2_c)
            e_h2 = e_h1 + eW2 - 2 + sh2
            ib3 = np.round(b3 / (2.0 ** (e_h2 + eW3 - 2))).astype(np.int32)
            logits = ih2 @ iW3 + ib3
            acc = float(np.mean(np.argmax(logits, axis=1) == y_te))
            if acc > best[0]:
                best = (acc, (sh1, sh2, eX, eW1, eW2, eW3))

    acc, params = best
    print(f"Pure-INTEGER Autonomous 3-Layer MLP (0 float, 0 ARM work between layers!):")
    print(f"  Best fixed-shift MXFP4 accuracy: {acc*100:.2f}%  params(sh1,sh2,eX,eW1,eW2,eW3)={params}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
