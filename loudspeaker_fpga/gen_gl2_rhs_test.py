#!/usr/bin/env python3
"""Generate golden bit-exact test binary & hex files for 0xEBA200DB (ebaz_hp01_ph_gl2_rhs)."""
from __future__ import annotations
import struct
from pathlib import Path
import numpy as np

EXPORT = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export/ph_v4_export.npz")
OUT_BIN = Path("/tmp/ph_gl2_rhs_test.bin")


def q16_i(x: np.ndarray, scale: float) -> np.ndarray:
    return np.clip(np.round(x / scale), -32768, 32767).astype(np.int16)


def main() -> int:
    d = np.load(EXPORT)
    # 1. GL2 golden test (reuse exact Q5.27 math matching /tmp/ph_gl2_test.bin)
    f = open("/tmp/ph_gl2_test.bin", "rb")
    h_half = struct.unpack("<i", f.read(4))[0]
    m_inv = np.frombuffer(f.read(4 * 36 * 36), dtype=np.int32).copy()
    r_init = np.frombuffer(f.read(4 * 36), dtype=np.int32).copy()
    r_res = np.frombuffer(f.read(4 * 36), dtype=np.int32).copy()
    z_in = np.frombuffer(f.read(4 * 18), dtype=np.int32).copy()
    k_exp = np.frombuffer(f.read(4 * 36), dtype=np.int32).copy()
    z_exp = np.frombuffer(f.read(4 * 18), dtype=np.int32).copy()
    f.close()

    # 2. LUT1D (22 x 256 INT16)
    l1_list = [d["fk_1d"], d["fc_1d"], d["e0_1d"], d["da0_1d"], d["ee_1d"], d["dae_1d"]]
    l1_list += [d["w_1d"][:, k] for k in range(8)]
    l1_list += [d["dw_1d"][:, k] for k in range(8)]
    l1_i16 = np.zeros((22, 256), dtype=np.int16)
    for c, arr in enumerate(l1_list):
        sc = (float(np.max(np.abs(arr))) + 1e-18) / 32767.0
        l1_i16[c] = q16_i(arr, sc)

    q_pos = (137 << 16) | 0xA421  # index 137, frac 0xA421
    qi, qf = q_pos >> 16, q_pos & 0xFFFF
    l1_exp = np.zeros(22, dtype=np.int16)
    for c in range(22):
        a, b = int(l1_i16[c, qi]), int(l1_i16[c, qi + 1])
        r = a + (((b - a) * qf + 0x8000) >> 16)
        l1_exp[c] = np.clip(r, -32768, 32767)

    # 3. LUT2D (4 x 64 x 64 INT16)
    l2_list = [d["bl_2d"], d["rm_2d"], d["r2_2d"], d["r3_2d"]]
    l2_i16 = np.zeros((4, 64, 64), dtype=np.int16)
    for c, arr in enumerate(l2_list):
        sc = (float(np.max(np.abs(arr))) + 1e-18) / 32767.0
        l2_i16[c] = q16_i(arr, sc)

    px_pos = (35 << 16) | 0x5C80
    py_pos = (21 << 16) | 0xC190
    pxi, pxf = px_pos >> 16, px_pos & 0xFFFF
    pyi, pyf = py_pos >> 16, py_pos & 0xFFFF
    l2_exp = np.zeros(4, dtype=np.int16)
    for c in range(4):
        v00, v01 = int(l2_i16[c, pxi, pyi]), int(l2_i16[c, pxi, pyi + 1])
        v10, v11 = int(l2_i16[c, pxi + 1, pyi]), int(l2_i16[c, pxi + 1, pyi + 1])
        v0 = v00 + (((v01 - v00) * pyf + 0x8000) >> 16)
        v1 = v10 + (((v11 - v10) * pyf + 0x8000) >> 16)
        r = v0 + (((v1 - v0) * pxf + 0x8000) >> 16)
        l2_exp[c] = np.clip(r, -32768, 32767)

    # 4. Latent SiLU MLPs (packed into mw[2048] and mb[128], Q3.12 weights -> sh=12)
    def pack_mlp_q(ws, bs, qbits=12):
        s = float(1 << qbits)
        qw = np.concatenate([np.clip(np.round(w * s), -32768, 32767).astype(np.int16).ravel() for w in ws])
        qb = np.concatenate([np.clip(np.round(b * s), -32768, 32767).astype(np.int16).ravel() for b in bs])
        return qw, qb

    lp_w = [d[f"lp_w{i}"] for i in range(3)]
    lp_b = [d[f"lp_b{i}"] for i in range(3)]
    ld_w = [d[f"ld_w{i}"] for i in range(3)]
    ld_b = [d[f"ld_b{i}"] for i in range(3)]
    lp_qw, lp_qb = pack_mlp_q(lp_w, lp_b, 12)
    ld_qw, ld_qb = pack_mlp_q(ld_w, ld_b, 12)
    assert len(lp_qw) == 1536 and len(ld_qw) == 416
    assert len(lp_qb) == 76 and len(ld_qb) == 38

    mw = np.zeros(2048, dtype=np.int16)
    mw[:1536] = lp_qw
    mw[1536:1952] = ld_qw
    mb = np.zeros(128, dtype=np.int16)
    mb[:76] = lp_qb
    mb[76:114] = ld_qb

    # SiLU LUT: x in [-4, 4] mapped to idx 0..255, output Q1.14 (or Q3.12: 1.0 = 4096)
    xs = np.linspace(-4.0, 4.0, 256, dtype=np.float64)
    silu_f = xs / (1.0 + np.exp(-xs))
    # Notice pre_act uses (pre_act + 65536) >> 9 so 1.0 = 16384 (Q1.14) matches [-4,4] range -> shift=12 gives Q1.14?
    # Let's use Q2.13 (1.0=8192) or Q1.14 (1.0=16384): input Q1.14 * weight Q3.12 -> Q4.26 >> 12 -> Q? .14!
    silu_i16 = np.clip(np.round(silu_f * 16384.0), -32768, 32767).astype(np.int16)
    # Match bias to Q1.14 too
    _, lp_qb14 = pack_mlp_q(lp_w, lp_b, 14)
    _, ld_qb14 = pack_mlp_q(ld_w, ld_b, 14)
    mb[:76] = lp_qb14
    mb[76:114] = ld_qb14

    mlp_in = np.array([int(0.45 * 16384), int(-0.30 * 16384), int(0.62 * 16384), int(-0.18 * 16384)], dtype=np.int16)
    sh0 = sh1 = sh2 = 12

    def eval_mlp_hw(w_off, b_off, dims, shs, x_in):
        a = x_in.astype(np.int64)
        wp, bp = w_off, b_off
        for li in range(3):
            idim, odim = dims[li]
            out = np.zeros(odim, dtype=np.int64)
            for oi in range(odim):
                acc = 0
                for ii in range(idim):
                    acc += int(mw[wp]) * int(a[ii])
                    wp += 1
                pre = (acc >> shs[li]) + int(mb[bp])
                bp += 1
                if li < 2:
                    sidx = (pre + 65536) >> 9
                    sidx = 0 if sidx < 0 else (255 if sidx > 255 else sidx)
                    out[oi] = int(silu_i16[sidx])
                else:
                    out[oi] = max(-32768, min(32767, pre))
            a = out
        return a.astype(np.int16)

    mlp0_exp = eval_mlp_hw(0, 0, [(4, 32), (32, 32), (32, 12)], [sh0, sh1, sh2], mlp_in)
    mlp1_exp = eval_mlp_hw(1536, 76, [(4, 16), (16, 16), (16, 6)], [sh0, sh1, sh2], mlp_in)

    # Write binary for ARM runner
    with open(OUT_BIN, "wb") as out:
        out.write(struct.pack("<i", h_half))
        out.write(m_inv.tobytes())
        out.write(r_init.tobytes())
        out.write(r_res.tobytes())
        out.write(z_in.tobytes())
        out.write(k_exp.tobytes())
        out.write(z_exp.tobytes())
        out.write(struct.pack("<III", q_pos, px_pos, py_pos))
        out.write(l1_i16.tobytes())
        out.write(l2_i16.tobytes())
        out.write(mw.tobytes())
        out.write(mb.tobytes())
        out.write(silu_i16.tobytes())
        out.write(mlp_in.tobytes())
        out.write(struct.pack("<BBB", sh0, sh1, sh2))
        out.write(l1_exp.tobytes())
        out.write(l2_exp.tobytes())
        out.write(mlp0_exp.tobytes())
        out.write(mlp1_exp.tobytes())

    # Write hex files for iverilog TB
    def w_hex(path, arr):
        mask = 0xFFFF if arr.dtype == np.int16 else 0xFFFFFFFF
        fmt = "{:04x}" if arr.dtype == np.int16 else "{:08x}"
        Path(path).write_text("\n".join(fmt.format(int(x) & mask) for x in arr.ravel()) + "\n")

    w_hex("/tmp/pr_l1.hex", l1_i16)
    w_hex("/tmp/pr_l2.hex", l2_i16)
    w_hex("/tmp/pr_mw.hex", mw)
    w_hex("/tmp/pr_mb.hex", mb)
    w_hex("/tmp/pr_sl.hex", silu_i16)
    w_hex("/tmp/pr_mi.hex", mlp_in)
    w_hex("/tmp/pr_l1e.hex", l1_exp)
    w_hex("/tmp/pr_l2e.hex", l2_exp)
    w_hex("/tmp/pr_m0e.hex", mlp0_exp)
    w_hex("/tmp/pr_m1e.hex", mlp1_exp)
    print(f"[OK] {OUT_BIN} ({OUT_BIN.stat().st_size} B)")
    print(f"     l1_exp[:4]={l1_exp[:4].tolist()} l2_exp={l2_exp.tolist()}")
    print(f"     mlp0_exp[:4]={mlp0_exp[:4].tolist()} mlp1_exp={mlp1_exp.tolist()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
