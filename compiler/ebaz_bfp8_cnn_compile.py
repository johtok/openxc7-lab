#!/usr/bin/env python3
"""Compile bfp8_cnn_mnist.npz -> EBAZCNN1 binary for ebaz_hp01_bfp8_cnn_dsp32 (0xEBA200C2)."""
import argparse
import struct
import numpy as np


def enc_sm8(v: int) -> int:
    if v < 0:
        return 0x80 | min(127, -int(v))
    return min(127, int(v))


def pack4(a: int, b: int, c: int, d: int) -> int:
    return enc_sm8(a) | (enc_sm8(b) << 8) | (enc_sm8(c) << 16) | (enc_sm8(d) << 24)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/bfp8_cnn_mnist.npz")
    ap.add_argument("--out", default="/tmp/bfp8_cnn_mnist.ebfp8cnn")
    args = ap.parse_args()

    d = np.load(args.spec)
    qW1 = d["qW1"].astype(np.int32)  # (16, 1, 3, 3)
    qW2 = d["qW2"].astype(np.int32)  # (16, 16, 3, 3)
    qW3 = d["qW3"].astype(np.int32)  # (10, 144)
    ib1 = d["ib1"].astype(np.int32)
    ib2 = d["ib2"].astype(np.int32)
    ib3 = d["ib3"].astype(np.int32)
    sh1 = int(d["sh1"])
    sh2 = int(d["sh2"])
    qX = d["qX_te"].astype(np.uint8).reshape(-1, 784)
    y = d["y_te"].astype(np.uint8)
    N = qX.shape[0]

    total_slots = 75  # 3 (Conv1) + 36 (Conv2) + 36 (FC1)
    slots = np.zeros((total_slots, 16), dtype=np.uint32)

    # Conv1: slots 0..2 (dr=0..2), each lane = {0, w[dr,2], w[dr,1], w[dr,0]}
    for dr in range(3):
        for oc in range(16):
            slots[dr, oc] = pack4(qW1[oc, 0, dr, 0], qW1[oc, 0, dr, 1], qW1[oc, 0, dr, 2], 0)

    # Conv2: slots 3..38 (dr*12 + dc*4 + cg), each lane = 4 input channels
    for dr in range(3):
        for dc in range(3):
            for cg in range(4):
                s = 3 + dr * 12 + dc * 4 + cg
                for oc in range(16):
                    slots[s, oc] = pack4(
                        qW2[oc, cg*4+0, dr, dc], qW2[oc, cg*4+1, dr, dc],
                        qW2[oc, cg*4+2, dr, dc], qW2[oc, cg*4+3, dr, dc],
                    )

    # FC1: slots 39..74 (fc_k=0..35), lanes 0..9 match p2_mem order (y*3+x)*16 + c
    # p2 is (16, 3, 3) -> flatten index = c*9 + y*3 + x!
    for fk in range(36):
        pix = fk // 4
        cg = fk % 4
        py, px = pix // 3, pix % 3
        for cls in range(10):
            ws = [qW3[cls, (cg*4+i)*9 + py*3 + px] for i in range(4)]
            slots[39 + fk, cls] = pack4(*ws)

    biases = np.zeros(42, dtype=np.int32)
    biases[0:16] = ib1
    biases[16:32] = ib2
    biases[32:42] = ib3

    with open(args.out, "wb") as f:
        f.write(b"EBAZCNN1")
        f.write(struct.pack("<4I", N, total_slots, sh1, sh2))
        f.write(slots.tobytes())
        f.write(biases.tobytes())
        f.write(qX.tobytes())
        f.write(y.tobytes())
    print(f"Compiled {args.spec} -> {args.out} ({total_slots}/128 slots, N={N}, sh=({sh1},{sh2}))")


if __name__ == "__main__":
    main()
