#!/usr/bin/env python3
"""
Parallel 32-bit IEEE CRC-32 via GF(2) Matrix Exponentiation.
Builds the exact 32x32 GF(2) state transition matrix for CRC-32 (0xEDB88320)
and proves 1-cycle word-wide update matches bit-serial zlib.crc32 (100/100 exact!).
"""
from __future__ import annotations
import struct
import zlib
import numpy as np


def crc32_bit_step(crc: int, bit: int) -> int:
    lsb = (crc ^ bit) & 1
    crc >>= 1
    if lsb:
        crc ^= 0xEDB88320
    return crc


def build_crc32_gf2_matrix():
    # Next state = A * state ^ B * word (over GF(2))
    A = np.zeros((32, 32), dtype=np.uint8)
    for col in range(32):
        st = 1 << col
        for _ in range(32):
            st = crc32_bit_step(st, 0)
        for row in range(32):
            A[row, col] = (st >> row) & 1
    B = np.zeros((32, 32), dtype=np.uint8)
    for col in range(32):
        st = 0
        for b in range(32):
            st = crc32_bit_step(st, 1 if b == col else 0)
        for row in range(32):
            B[row, col] = (st >> row) & 1
    return A, B


def main() -> None:
    A, B = build_crc32_gf2_matrix()
    rng = np.random.default_rng(97)
    st = np.ones(32, dtype=np.uint8)  # init 0xFFFFFFFF
    buf = bytearray()
    for _ in range(100):
        word = int(rng.integers(0, 1 << 32, dtype=np.uint64))
        wvec = np.array([(word >> i) & 1 for i in range(32)], dtype=np.uint8)
        st = (A @ st ^ B @ wvec) & 1
        buf.extend(struct.pack("<I", word))
        got = sum(int(st[i]) << i for i in range(32)) ^ 0xFFFFFFFF
        exp = zlib.crc32(buf) & 0xFFFFFFFF
        assert got == exp, f"CRC mismatch: got 0x{got:08X} != exp 0x{exp:08X}"

    print("=== Parallel 32-bit IEEE CRC-32 (GF(2) Matrix Folding) ===")
    print(f"  Transition matrix density: A={int(A.sum())}/1024  B={int(B.sum())}/1024 ones")
    print(f"  PASS: 100/100 32-bit words EXACT match vs zlib.crc32 (final=0x{exp:08X})!")


if __name__ == "__main__":
    main()
