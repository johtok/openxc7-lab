#!/usr/bin/env python3
"""
Continued-Fraction Dyadic Scale Finder (m / 2^s) for ONNX/DSP Quantization.
Finds the smallest-bit-width exact dyadic rational m / 2^s matching floating-point
constants within a given relative tolerance!
"""
from __future__ import annotations
import math


def best_dyadic(val: float, max_shift: int = 16, max_rel_err: float = 1e-3):
    for s in range(1, max_shift + 1):
        m = round(val * (1 << s))
        if m == 0:
            continue
        approx = m / (1 << s)
        rel = abs(approx - val) / abs(val)
        if rel <= max_rel_err:
            return m, s, rel, approx
    m = round(val * (1 << max_shift))
    approx = m / (1 << max_shift)
    return m, max_shift, abs(approx - val) / abs(val), approx


def main() -> None:
    print("=== Minimal Dyadic Rational Scale Finder (m / 2^s, rel_err <= 0.1%) ===")
    for name, val in [
        ("1 / pi",     1.0 / math.pi),
        ("1 / sqrt2",  1.0 / math.sqrt(2.0)),
        ("sqrt2",      math.sqrt(2.0)),
        ("1 / 9",      1.0 / 9.0),
        ("1 / 255",    1.0 / 255.0),
        ("ln(2)",      math.log(2.0)),
    ]:
        m, s, rel, approx = best_dyadic(val)
        bits = abs(m).bit_length()
        print(f"  {name:10s} = {val:.7f}  ->  {m:3d} / 2^{s:<2d} ({bits:2d}b mul + wire slice)  approx={approx:.7f}  rel_err={rel*100:.4f}%")


if __name__ == "__main__":
    main()
