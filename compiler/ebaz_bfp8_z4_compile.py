#!/usr/bin/env python3
"""Compile a bf16_suite .npz model to .ebfp8z4 (EBAZBF84) for ebaz_hp01_bfp8_dsp32_z4 (0xEBA200B8)."""
import argparse
import struct
import time
import numpy as np


def to_sm_u8(W: np.ndarray) -> np.ndarray:
    Wi = np.clip(W.astype(np.int32), -127, 127)
    sgn = (Wi < 0).astype(np.uint8) << 7
    mag = np.abs(Wi).astype(np.uint8) & 0x7F
    return (sgn | mag).astype(np.uint8)


def pack_layer_4x16_sm(W: np.ndarray) -> np.ndarray:
    """W shape: (K, O) -> (n_groups * (K/4), 16) uint32 (16 lanes x 4 x sm8)."""
    K, O = W.shape
    assert K % 4 == 0
    O_pad = ((O + 15) // 16) * 16
    Wp = np.zeros((K, O_pad), dtype=np.int8)
    Wp[:, :O] = W
    Wsm = to_sm_u8(Wp)
    n_groups = O_pad // 16
    n_tiles = K // 4
    out = np.zeros((n_groups * n_tiles, 16), dtype=np.uint32)
    idx = 0
    for g in range(n_groups):
        for kt in range(n_tiles):
            for lane in range(16):
                b = Wsm[kt * 4 : (kt + 1) * 4, g * 16 + lane]
                out[idx, lane] = int(b[0]) | (int(b[1]) << 8) | (int(b[2]) << 16) | (int(b[3]) << 24)
            idx += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t0 = time.perf_counter()
    d = np.load(args.spec)
    qW1 = d["qW1"].astype(np.int8)
    qW2 = d["qW2"].astype(np.int8)
    qW3 = d["qW3"].astype(np.int8)
    ib1, ib2, ib3 = d["ib1"].astype(np.int32), d["ib2"].astype(np.int32), d["ib3"].astype(np.int32)
    sh1, sh2 = int(d["sh1"]), int(d["sh2"])
    qX = d["qX_te"].astype(np.int8)
    y = d["y_te"].astype(np.uint8)

    K0, H1 = qW1.shape
    _, H2 = qW2.shape
    _, O = qW3.shape
    assert K0 <= 1024 and H1 <= 128 and H2 <= 128 and O <= 10

    w1 = pack_layer_4x16_sm(qW1)
    w2 = pack_layer_4x16_sm(qW2)
    w3 = pack_layer_4x16_sm(qW3)
    w_all = np.vstack([w1, w2, w3])
    assert w_all.shape[0] <= 2048, f"w_all={w_all.shape[0]} > 2048!"

    l2_base = int(w1.shape[0])
    k0_stride = K0 // 4
    k1_max = H1 // 4 - 1
    k2_max = H2 // 4 - 1
    g0_max = H1 // 16 - 1
    g1_max = H2 // 16 - 1
    bpi_m1 = K0 // 8 - 1

    x_bytes = to_sm_u8(qX).tobytes()
    b_buf = np.zeros(272, dtype=np.int32)
    b_buf[:H1] = ib1[:H1]
    b_buf[128 : 128 + H2] = ib2[:H2]
    b_buf[256 : 256 + O] = ib3[:O]

    hdr = struct.pack(
        "<8sIIIIIIII",
        b"EBAZBF84",
        int(w_all.shape[0]),
        l2_base,
        (((k0_stride >> 8) & 1) << 24) | (k2_max << 16) | (k1_max << 8) | (k0_stride & 0xFF),
        (sh2 << 20) | (sh1 << 16) | (g1_max << 8) | g0_max,
        bpi_m1,
        int(qX.shape[0]),
        K0 // 8,
        len(x_bytes),
    )
    with open(args.out, "wb") as f:
        f.write(hdr)
        f.write(b_buf.astype("<i4").tobytes())
        f.write(w_all.astype("<u4").tobytes())
        f.write(x_bytes)
        f.write(y.tobytes())

    dt = (time.perf_counter() - t0) * 1000.0
    print(f"Compiled {args.spec} -> {args.out} ({w_all.shape[0]} slots, l2_base={l2_base}) in {dt:.2f} ms")


if __name__ == "__main__":
    main()
