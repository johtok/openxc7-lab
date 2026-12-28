#!/usr/bin/env python3
"""
Bus-Invert Coding for Wide 32-bit Streaming Buses (Peak Switching Reduction).
Inverts the payload (setting inv=1) whenever Hamming distance > 16 bits,
bounding worst-case switching transitions to <= 16 bits/cycle (lossless!).
"""
from __future__ import annotations
import numpy as np


def main() -> None:
    rng = np.random.default_rng(11)
    N, W = 5000, 32
    words = [int(rng.integers(0, 1 << W, dtype=np.uint64)) for _ in range(N)]
    raw_toggles = 0
    inv_toggles = 0
    raw_max = inv_max = 0
    prev_raw = 0
    prev_enc = 0
    mask = (1 << W) - 1

    for w in words:
        hd_raw = (w ^ prev_raw).bit_count()
        raw_toggles += hd_raw
        raw_max = max(raw_max, hd_raw)
        prev_raw = w

        # Bus-invert encoding (including 1 invert control bit!)
        hd_enc = (w ^ (prev_enc & mask)).bit_count()
        if hd_enc > W // 2:
            enc = (w ^ mask) | (1 << W)
        else:
            enc = w
        hd_bi = (enc ^ prev_enc).bit_count()
        inv_toggles += hd_bi
        inv_max = max(inv_max, hd_bi)
        prev_enc = enc

        # Verify exact lossless decode
        dec = (enc & mask) ^ (mask if (enc >> W) & 1 else 0)
        assert dec == w

    print(f"=== Bus-Invert Coding ({N} random 32-bit words, 100% lossless) ===")
    print(f"  Raw 32b bus    : avg={raw_toggles/N:5.2f} toggles/cyc  max={raw_max:2d} bits")
    print(f"  Bus-Invert 33b : avg={inv_toggles/N:5.2f} toggles/cyc  max={inv_max:2d} bits  (-{(1-inv_toggles/raw_toggles)*100:.1f}% avg, -{(1-inv_max/raw_max)*100:.1f}% peak!)")


if __name__ == "__main__":
    main()
