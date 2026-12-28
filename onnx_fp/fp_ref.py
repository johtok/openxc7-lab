#!/usr/bin/env python3
"""
fp_ref.py — Frozen bit-exact golden reference for OpenXC7-Lab BF16 & FP4/MXFP4.
Defines exact hardware semantics matching rtl/fp/*.v:
  - FP4 E2M1: 1 sign, 2 exp (bias=1), 1 mant -> exact integer x2 in {-12..+12}
              products scaled x4 are EXACT signed 9-bit integers in {-144..+144}
  - MXFP4:    shared E8M0 (bias=127) per block B in {16, 32} + B x E2M1
              block dot product sums exact Q4.2 integers (zero shifters!)
  - BF16:     1 sign, 8 exp (bias=127), 7 mant (FTZ subnormals, RNE or SR)
              2-lane DSP48E1 unsigned 8x8 mantissa packing verified exact!
"""
from __future__ import annotations
import math
import struct

# Exact E2M1 values multiplied by 2 (all integers!)
E2M1_X2 = [0, 1, 2, 3, 4, 6, 8, 12, 0, -1, -2, -3, -4, -6, -8, -12]
E2M1_VALS = [v / 2.0 for v in E2M1_X2]


def fp4_to_x2(code: int) -> int:
    return E2M1_X2[code & 0xF]


def fp4_mul_q42(a: int, b: int) -> int:
    """Exact E2M1 * E2M1 scaled by 4 -> signed 9-bit integer in [-144, +144]."""
    return fp4_to_x2(a) * fp4_to_x2(b)


def bf16_to_bits(x: float) -> int:
    """Float32 -> BF16 (FTZ subnormals, RNE)."""
    if math.isnan(x):
        return 0x7FC0
    if x > 3.3895313892515355e38:
        return 0x7F7F
    if x < -3.3895313892515355e38:
        return 0xFF7F
    f32 = struct.unpack("<I", struct.pack("<f", float(x)))[0]
    exp = (f32 >> 23) & 0xFF
    if exp == 0:
        return (f32 >> 16) & 0x8000  # FTZ
    # Round to nearest even on upper 16 bits
    lsb = (f32 >> 16) & 1
    rounding_bias = 0x7FFF + lsb
    u = (f32 + rounding_bias) & 0xFFFFFFFF
    return (u >> 16) & 0xFFFF


def bits_to_bf16_float(b: int) -> float:
    b &= 0xFFFF
    exp = (b >> 7) & 0xFF
    if exp == 0:
        return -0.0 if (b & 0x8000) else 0.0  # FTZ
    return struct.unpack("<f", struct.pack("<I", b << 16))[0]


def bf16_mul_2lane_dsp(a0_m: int, a1_m: int, b_m: int) -> tuple[int, int]:
    """Exact 2-lane DSP48E1 unsigned 8x8 mantissa packing:
    A = (a1_m << 16) + a0_m (<= 16,711,935 < 2^24-1), B = b_m (<= 255).
    Zero carry overlap into bit 16 since max(a0_m * b_m) = 65,025 < 65,536.
    """
    assert 0 <= a0_m <= 255 and 0 <= a1_m <= 255 and 0 <= b_m <= 255
    A = ((a1_m & 0xFF) << 16) | (a0_m & 0xFF)
    B = b_m & 0xFF
    assert A <= (1 << 24) - 1
    P = A * B
    return P & 0xFFFF, (P >> 16) & 0xFFFF


def quantize_to_mxfp4_blk(vals: list[float], rng_u: list[int] | None = None) -> tuple[int, list[int]]:
    """Quantize a block of floats to (E8M0 shared_exp, list of E2M1 codes).
    If rng_u is given (16-bit ints in [0, 65535]), applies unbiased stochastic rounding!
    """
    max_abs = max((abs(v) for v in vals), default=0.0)
    if max_abs == 0.0:
        return 127, [0] * len(vals)
    # Choose shared E8M0 such that max_abs / 2^(e-127) <= 6.0
    e_unbiased = math.floor(math.log2(max_abs / 6.0)) + 1
    if max_abs / (2.0 ** (e_unbiased - 1)) <= 6.0:
        e_unbiased -= 1
    e8m0 = max(0, min(254, e_unbiased + 127))
    scale = 2.0 ** (e8m0 - 127)

    pos_x2 = [0, 1, 2, 3, 4, 6, 8, 12]
    codes = []
    for idx, v in enumerate(vals):
        sign = 0x8 if v < 0 else 0x0
        scaled_x2 = min(12.0, abs(v) / scale * 2.0)
        # Find bracketing E2M1 magnitude levels
        lo = 0
        while lo < 7 and pos_x2[lo + 1] <= scaled_x2:
            lo += 1
        if lo == 7 or scaled_x2 == pos_x2[lo]:
            mag = lo
        else:
            frac = (scaled_x2 - pos_x2[lo]) / (pos_x2[lo + 1] - pos_x2[lo])
            if rng_u is not None:
                thresh = (rng_u[idx % len(rng_u)] & 0xFFFF) / 65536.0
                mag = lo + 1 if thresh < frac else lo
            else:
                mag = lo + 1 if frac >= 0.5 else lo
        codes.append(sign | mag)
    return e8m0, codes


def dequantize_mxfp4_blk(e8m0: int, codes: list[int]) -> list[float]:
    scale = 2.0 ** (e8m0 - 127)
    return [fp4_to_x2(c) * 0.5 * scale for c in codes]


def mxfp4_dot_blk(ea: int, ca: list[int], eb: int, cb: list[int]) -> float:
    """Exact block dot product: integer Q4.2 sum, normalized once!"""
    acc_q42 = sum(fp4_mul_q42(a, b) for a, b in zip(ca, cb))
    scale = 2.0 ** ((ea - 127) + (eb - 127) - 2)
    return acc_q42 * scale
