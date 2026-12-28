#!/usr/bin/env python3
"""
Exact XC7Z010 (EBAZ4205) Maximum Network Capacity Study:
  - MLP, CNN / MobileNet (DW+PW1x1), LSTM (4 gates i,f,g,o)
  - Both 100% on-chip BRAM-resident (zero GP0/weight DDR3!) and DDR3-streamed
  - Heterogeneous designs combining idle 80 DSP48E1 + 60 RAMB36E1 + LUT MXFP4!

All hardware constants grounded in live-verified EBAZ4205 builds:
  - XC7Z010: 17,600 LUT, 35,200 FF, 4,400 CARRY4, 60 RAMB36E1 (270 KiB = 2,211,840 bits), 80 DSP48E1
  - Usable BRAM for weights (reserving 4-8 for FIFOs/acts): ~52 RAMB36E1 = 234 KiB (2,396,160 bits? No: 52*36864 = 1,916,928 bits = 234 KiB)
  - Note: pure 4-bit MXFP4 packs 2 weights/byte -> 234 KiB holds 479,232 weights!
  - Measured engine cost (ml8_v4, 0xEBA20047): 9,245 LUT total (1,141 LC wrapper + ~1,013 LUT/lane)
  - Measured peak live throughput (ml8_v4 @ 145.45 MHz): 37.10 GOP/s (255.1 OP/cyc, 1,105.7 MiB/s)
  - Measured HP0+HP1 DDR3 ceiling: 1,969.7 MiB/s @ 160 MHz (96.8% of DDR3-1066 peak)
  - Measured on-chip autonomous Digits MLP (0xEBA2004E @ 145.45 MHz): 5,383,493 img/s (66.9 us / 360 imgs)
"""
from __future__ import annotations

# XC7Z010 limits
LUT_MAX = 17_600
RAMB36_MAX = 60
BRAM_BITS_TOTAL = RAMB36_MAX * 36_864  # 2,211,840 bits (270 KiB including parity)
BRAM_BITS_DATA = RAMB36_MAX * 32_768   # 1,966,080 bits (240 KiB data-only, zero parity bug!)
BRAM_USABLE_BITS = 52 * 32_768         # 52 BRAM36 (208 KiB) usable for weights, 8 reserved for acts/FIFOs
DSP_MAX = 80
DDR3_BYTES_AVAIL = 128 * 1024 * 1024   # ~128 MiB usable of 256 MiB DDR3 under Linux
DDR3_BW_BYTES_S = 1_969.7 * 1024 * 1024
PEAK_GOPS_ML8 = 37.10  # live verified 0-DSP MXFP4 (ml8_v4 @ 145.45 MHz)
PEAK_GOPS_ML12_EST = PEAK_GOPS_ML8 * 1.5  # 12 lanes @ ~145 MHz (projected)
PEAK_GOPS_BF16_DSP = 64.0  # live verified BF16 @ 200 MHz (earlier session peak)

MAX_W_MXFP4_BRAM = BRAM_USABLE_BITS // 4    # 425,984 weights (exact 4b E2M1, zero parity risk)
MAX_W_BF16_BRAM = BRAM_USABLE_BITS // 16    # 106,496 weights (16b BF16)
MAX_W_INT8_BRAM = BRAM_USABLE_BITS // 8     # 212,992 weights (8b INT8)
MAX_W_MXFP4_DDR3 = DDR3_BYTES_AVAIL * 2     # 268M weights (128 MiB DDR3!)


def main() -> int:
    print("=" * 78)
    print("XC7Z010 (EBAZ4205, ~$15) MAXIMUM NETWORK CAPACITY STUDY")
    print("=" * 78)
    print(f"Usable Weight BRAM (52/60 RAMB36, data-only 32Kb): {BRAM_USABLE_BITS/8/1024:.0f} KiB")
    print(f"  - MXFP4 (4b):  {MAX_W_MXFP4_BRAM:,} params on-chip | {MAX_W_MXFP4_DDR3/1e6:.0f}M params DDR3-streamed")
    print(f"  - INT8  (8b):  {MAX_W_INT8_BRAM:,} params on-chip")
    print(f"  - BF16 (16b):  {MAX_W_BF16_BRAM:,} params on-chip")
    print(f"Live verified MXFP4 throughput: {PEAK_GOPS_ML8:.2f} GOP/s (0 DSP, ml8_v4 @ 145.45 MHz)")
    print(f"Live verified BF16  throughput: {PEAK_GOPS_BF16_DSP:.2f} GOP/s (80 DSP @ 200 MHz)")
    print()

    # 1. Biggest MLPs
    print("--- 1. BIGGEST MLPs (100% On-Chip BRAM Weights, MXFP4 4-bit) ---")
    mlps = [
        ("Digits MLP (LIVE 0xEBA2004E!)", [64, 32, 16, 10]),
        ("MNIST MLP-Small", [784, 128, 64, 10]),
        ("MNIST MLP-Medium", [784, 256, 128, 10]),
        ("MNIST MLP-Large (BRAM max!)", [784, 384, 256, 10]),
        ("Tabular/Sensor MLP-XL", [256, 512, 512, 64]),
    ]
    for name, dims in mlps:
        params = sum(dims[i] * dims[i + 1] for i in range(len(dims) - 1))
        macs = params
        ops = 2 * macs
        bram_kib = params * 0.5 / 1024
        fits = params <= MAX_W_MXFP4_BRAM
        est_us = (ops / (PEAK_GOPS_ML8 * 1e9)) * 1e6
        ips = 1e6 / est_us
        print(f"  {name:32s} {'->'.join(map(str,dims)):18s} | {params:7,} params ({bram_kib:5.1f} KiB) | "
              f"{'BRAM' if fits else 'DDR3':4s} | {est_us:6.2f} us ({ips:9,.0f} img/s)")

    # 2. Biggest CNNs / MobileNets
    print("\n--- 2. BIGGEST CNN / MobileNet (MXFP4 4-bit, On-Chip Weights) ---")
    cnns = [
        ("Tiny-CNN (MNIST 28x28, 1->16->32)", 1*16*9 + 16*32*9 + 32*7*7*10, 1*16*9*28*28 + 16*32*9*14*14 + 32*49*10),
        ("MobileNet-Mini (32x32, 3->32->64->128)", 3*32*9 + 32*9 + 32*64 + 64*9 + 64*128 + 128*10, 3*32*9*32*32 + 32*9*16*16 + 32*64*16*16 + 64*9*8*8 + 64*128*8*8 + 128*10),
        ("MobileNet-Micro (64x64, alpha=0.25)", 150_000, 12_000_000),
        ("MobileNetV1-0.25x (224x224, DDR3!)", 470_000, 41_000_000),
        ("MobileNetV1-0.5x  (224x224, DDR3!)", 1_330_000, 149_000_000),
    ]
    for name, params, macs in cnns:
        ops = 2 * macs
        bram_kib = params * 0.5 / 1024
        fits = params <= MAX_W_MXFP4_BRAM
        est_ms = (ops / (PEAK_GOPS_ML8 * 1e9)) * 1e3
        fps = 1e3 / est_ms
        print(f"  {name:38s} | {params:9,} params ({bram_kib:6.1f} KiB) | {macs/1e6:5.2f} MMAC | "
              f"{'BRAM' if fits else 'DDR3':4s} | {est_ms:6.3f} ms ({fps:7.1f} FPS)")

    # 3. Biggest LSTMs (4 gates: i,f,g,o -> 4*H*(I+H) params!)
    print("\n--- 3. BIGGEST LSTM (4 gates i,f,g,o, MXFP4 4-bit) ---")
    for inp, H, note in [(16, 32, "Sensor/KWS"), (32, 64, "Audio/IMU"), (64, 128, "Tiny-ASR"), (128, 192, "BRAM MAX!"), (256, 256, "DDR3-streamed")]:
        params = 4 * H * (inp + H)
        bram_kib = params * 0.5 / 1024
        fits = params <= MAX_W_MXFP4_BRAM
        ops_step = 2 * params
        us_step = (ops_step / (PEAK_GOPS_ML8 * 1e9)) * 1e6
        print(f"  LSTM (I={inp:3d}, H={H:3d}) {note:14s} | {params:7,} params ({bram_kib:5.1f} KiB) | "
              f"{'BRAM' if fits else 'DDR3':4s} | {us_step:6.2f} us/step ({1e6/us_step:9,.0f} steps/s)")

    # 4. Heterogeneous Designs (scaling different layers!)
    print("\n--- 4. HETEROGENEOUS DESIGNS (0-DSP MXFP4 LUT + 80-DSP BF16/INT8 + 52 BRAM) ---")
    het = [
        ("Het-A: 8x MXFP4 + 0 DSP (LIVE ml8_v4)", 9_245, 0, 16, 37.10, "All MXFP4, max room left"),
        ("Het-B: 12x MXFP4 + 0 DSP (wide 0-DSP)", 13_200, 0, 24, 55.65, "384 OP/cyc, ~75% LUT"),
        ("Het-C: 8x MXFP4 + 80-DSP BF16 head", 12_800, 80, 32, 37.10 + 32.0, "MXFP4 body + exact BF16 head/LSTM"),
        ("Het-D: 6x MXFP4 + 80-DSP BF16 (hybrid)", 11_726, 80, 48, 57.60, "LIVE verified hybrid_v2 @ 100 MHz!"),
        ("Het-E: 8x MXFP4 + 4x16b DSP + 52 BRAM", 11_500, 64, 52, 37.10 + 25.6, "Max BRAM (208 KiB) + mixed prec"),
    ]
    for name, lut, dsp, bram, gops, note in het:
        print(f"  {name:38s} | {lut:5,}/{LUT_MAX} LUT | {dsp:2d}/{DSP_MAX} DSP | {bram:2d}/60 BRAM | "
              f"{gops:5.1f} GOP/s | {note}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
