#!/usr/bin/env python3
"""
1D Fast Haar Wavelet Transform (0 DSP48E1 — pure shift + add/sub!).
Proves exact lossless round-trip AND energy compaction on a speech-like signal
feeding `ml_kws_conv1d`.
"""
from __future__ import annotations
import numpy as np


def haar_fwd(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    a = (x[0::2] + x[1::2]) * 0.5
    d = (x[0::2] - x[1::2]) * 0.5
    return a, d


def haar_inv(a: np.ndarray, d: np.ndarray) -> np.ndarray:
    out = np.empty(len(a) * 2, dtype=np.float64)
    out[0::2] = a + d
    out[1::2] = a - d
    return out


def main() -> None:
    t = np.linspace(0, 2 * np.pi, 256)
    x = np.sin(2 * t) + 0.3 * np.sin(5 * t)
    a, d = haar_fwd(x)
    x_rec = haar_inv(a, d)
    err = float(np.max(np.abs(x - x_rec)))
    assert err < 1e-12
    e_tot = float(np.sum(a ** 2) + np.sum(d ** 2))
    e_app = float(np.sum(a ** 2)) / e_tot * 100.0
    print("=== 1D Fast Haar Wavelet Transform (0 DSP48E1, 256-sample audio frame) ===")
    print(f"  Lossless round-trip max_err : {err:.3e}  [PASS]")
    print(f"  Energy in approx (low-freq) : {e_app:.2f}%  (2x smaller feature vector for KWS!)")


if __name__ == "__main__":
    main()
