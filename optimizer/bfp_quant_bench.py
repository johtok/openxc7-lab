#!/usr/bin/env python3
"""
Block Floating-Point (BFP) Shared-Exponent vs Fixed INT8 Quantization Benchmark.
Shares ONE exponent across each block of 16 elements (16x less exponent logic
than IEEE FP!), beating static INT8 dramatically on multi-scale ML tensors!
"""
from __future__ import annotations
import numpy as np


def quant_int8_static(x: np.ndarray) -> np.ndarray:
    scale = np.max(np.abs(x)) / 127.0
    return np.clip(np.round(x / scale), -127, 127) * scale


def quant_bfp8(x: np.ndarray, block: int = 16) -> np.ndarray:
    out = np.zeros_like(x)
    for i in range(0, len(x), block):
        blk = x[i:i + block]
        m = np.max(np.abs(blk))
        if m == 0:
            continue
        # Power-of-2 shared exponent (pure wire shift in hardware!)
        exp = np.ceil(np.log2(m / 127.0))
        scale = 2.0 ** exp
        out[i:i + block] = np.clip(np.round(blk / scale), -127, 127) * scale
    return out


def snr_db(ref: np.ndarray, got: np.ndarray) -> float:
    noise = np.sum((ref - got) ** 2)
    return float(10.0 * np.log10(np.sum(ref ** 2) / max(1e-18, noise)))


def main() -> None:
    rng = np.random.default_rng(47)
    # Multi-scale ML tensor: alternating large (mag~100) and small (mag~0.5) blocks!
    blocks = []
    for i in range(128):
        amp = 100.0 if (i % 4 == 0) else 0.5
        blocks.append(rng.normal(0.0, amp, size=16))
    x = np.concatenate(blocks)
    y_i8 = quant_int8_static(x)
    y_bfp = quant_bfp8(x, block=16)
    small_mask = np.concatenate([np.full(16, (i % 4 != 0)) for i in range(128)])
    print("=== Block Floating-Point (BFP8, 1 shared exp / 16 elems) vs Static INT8 ===")
    print(f"  Global SNR    : INT8={snr_db(x, y_i8):5.2f} dB  |  BFP8={snr_db(x, y_bfp):5.2f} dB")
    print(f"  Small-blk SNR : INT8={snr_db(x[small_mask], y_i8[small_mask]):5.2f} dB  |  BFP8={snr_db(x[small_mask], y_bfp[small_mask]):5.2f} dB  (+{snr_db(x[small_mask], y_bfp[small_mask]) - snr_db(x[small_mask], y_i8[small_mask]):.1f} dB!)")


if __name__ == "__main__":
    main()
