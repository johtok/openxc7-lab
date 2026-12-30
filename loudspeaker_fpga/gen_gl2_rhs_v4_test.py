#!/usr/bin/env python3
"""Generate golden bit-exact test binary & hex files for 0xEBA200DE (16-lane MLP0 + 8-lane MLP1 + LUT1D + LUT2D + GL2)."""
from __future__ import annotations
import struct
from pathlib import Path
import numpy as np

EXPORT = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export/ph_v4_export.npz")
OUT_BIN = Path("/tmp/ph_gl2_rhs_v4_test.bin")


def q16_i(x: np.ndarray, scale: float) -> np.ndarray:
    return np.clip(np.round(x / scale), -32768, 32767).astype(np.int16)


def pack_padded(ws: list[np.ndarray], n_lanes: int, depth: int) -> np.ndarray:
    """Pack list of weight matrices [odim, idim] into (n_lanes, depth) INT16 Q3.12."""
    out = np.zeros((n_lanes, depth), dtype=np.int16)
    addr = 0
    for w in ws:
        odim, idim = w.shape
        n_grp = (idim + n_lanes - 1) // n_lanes
        wq = np.clip(np.round(w * 4096.0), -32768, 32767).astype(np.int16)
        for oi in range(odim):
            for ig in range(n_grp):
                for l in range(n_lanes):
                    ii = ig * n_lanes + l
                    out[l, addr] = wq[oi, ii] if ii < idim else 0
                addr += 1
    assert addr <= depth, f"{addr} > {depth}"
    return out


def main() -> int:
    d = np.load(EXPORT)
    f = open("/tmp/ph_gl2_test.bin", "rb")
    h_half = struct.unpack("<i", f.read(4))[0]
    m_inv = np.frombuffer(f.read(4 * 36 * 36), dtype=np.int32).copy()
    r_init = np.frombuffer(f.read(4 * 36), dtype=np.int32).copy()
    r_res = np.frombuffer(f.read(4 * 36), dtype=np.int32).copy()
    z_in = np.frombuffer(f.read(4 * 18), dtype=np.int32).copy()
    k_exp = np.frombuffer(f.read(4 * 36), dtype=np.int32).copy()
    z_exp = np.frombuffer(f.read(4 * 18), dtype=np.int32).copy()
    f.close()

    # LUT1D (22 x 256)
    l1_list = [d["fk_1d"], d["fc_1d"], d["e0_1d"], d["da0_1d"], d["ee_1d"], d["dae_1d"]]
    l1_list += [d["w_1d"][:, k] for k in range(8)]
    l1_list += [d["dw_1d"][:, k] for k in range(8)]
    l1_i16 = np.zeros((22, 256), dtype=np.int16)
    for c, arr in enumerate(l1_list):
        l1_i16[c] = q16_i(arr, (float(np.max(np.abs(arr))) + 1e-18) / 32767.0)
    q_pos = (137 << 16) | 0xA421
    qi, qf = q_pos >> 16, q_pos & 0xFFFF
    l1_exp = np.array([
        np.clip(int(l1_i16[c, qi]) + (((int(l1_i16[c, qi + 1]) - int(l1_i16[c, qi])) * qf + 0x8000) >> 16), -32768, 32767)
        for c in range(22)
    ], dtype=np.int16)

    # LUT2D (4 x 64 x 64)
    l2_list = [d["bl_2d"], d["rm_2d"], d["r2_2d"], d["r3_2d"]]
    l2_i16 = np.zeros((4, 64, 64), dtype=np.int16)
    for c, arr in enumerate(l2_list):
        l2_i16[c] = q16_i(arr, (float(np.max(np.abs(arr))) + 1e-18) / 32767.0)
    px_pos, py_pos = (35 << 16) | 0x5C80, (21 << 16) | 0xC190
    pxi, pxf, pyi, pyf = px_pos >> 16, px_pos & 0xFFFF, py_pos >> 16, py_pos & 0xFFFF
    l2_exp = np.zeros(4, dtype=np.int16)
    for c in range(4):
        v00, v01 = int(l2_i16[c, pxi, pyi]), int(l2_i16[c, pxi, pyi + 1])
        v10, v11 = int(l2_i16[c, pxi + 1, pyi]), int(l2_i16[c, pxi + 1, pyi + 1])
        v0 = v00 + (((v01 - v00) * pyf + 0x8000) >> 16)
        v1 = v10 + (((v11 - v10) * pyf + 0x8000) >> 16)
        l2_exp[c] = np.clip(v0 + (((v1 - v0) * pxf + 0x8000) >> 16), -32768, 32767)

    # Exact 16/512 grid [-8, +8] Q5.10 SiLU LUT + linear tail
    ACT_S = 1024.0
    xs = -8.0 + np.arange(512, dtype=np.float64) * (16.0 / 512.0)
    silu_i16 = np.clip(np.round((xs / (1.0 + np.exp(-xs))) * ACT_S), -32768, 32767).astype(np.int16)

    lp_w = [d[f"lp_w{i}"] for i in range(3)]; lp_b = [d[f"lp_b{i}"] for i in range(3)]
    ld_w = [d[f"ld_w{i}"] for i in range(3)]; ld_b = [d[f"ld_b{i}"] for i in range(3)]
    m0w = pack_padded(lp_w, 8, 256)
    m1w = pack_padded(ld_w, 4, 128)
    m0b = np.zeros(80, dtype=np.int16)
    m0b[:76] = np.concatenate([np.clip(np.round(b * ACT_S), -32768, 32767).astype(np.int16).ravel() for b in lp_b])
    m1b = np.zeros(48, dtype=np.int16)
    m1b[:38] = np.concatenate([np.clip(np.round(b * ACT_S), -32768, 32767).astype(np.int16).ravel() for b in ld_b])

    mlp_in = np.array([int(0.45 * ACT_S), int(-0.30 * ACT_S), int(0.62 * ACT_S), int(-0.18 * ACT_S)], dtype=np.int16)
    sh0 = sh1 = sh2 = 12

    def eval_mlp(ws, bs, x_in):
        a = x_in.astype(np.int64)
        bp = 0
        for li, w in enumerate(ws):
            wq = np.clip(np.round(w * 4096.0), -32768, 32767).astype(np.int64)
            out = np.zeros(w.shape[0], dtype=np.int64)
            for oi in range(w.shape[0]):
                acc = int(np.dot(wq[oi], a))
                pre = (acc >> 12) + int(bs[bp]); bp += 1
                if li < 2:
                    if pre <= -8192:
                        out[oi] = 0
                    elif pre >= 8192:
                        out[oi] = max(-32768, min(32767, pre))
                    else:
                        u = pre + 8192
                        if u <= 0:
                            idx, frac = 0, 0
                        elif u >= (511 << 5):
                            idx, frac = 511, 0
                        else:
                            idx, frac = (u >> 5) & 0x1FF, (u & 0x1F) << 11
                        v0, v1 = int(silu_i16[idx]), int(silu_i16[idx + (1 if idx < 511 else 0)])
                        out[oi] = max(-32768, min(32767, v0 + (((v1 - v0) * frac + 0x8000) >> 16)))
                else:
                    out[oi] = max(-32768, min(32767, pre))
            a = out
        return a.astype(np.int16)

    mlp0_exp = eval_mlp(lp_w, m0b, mlp_in)
    mlp1_exp = eval_mlp(ld_w, m1b, mlp_in)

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
        out.write(silu_i16.tobytes())
        out.write(m0w.tobytes())
        out.write(m0b.tobytes())
        out.write(m1w.tobytes())
        out.write(m1b.tobytes())
        out.write(mlp_in.tobytes())
        out.write(struct.pack("<BBB", sh0, sh1, sh2))
        out.write(l1_exp.tobytes())
        out.write(l2_exp.tobytes())
        out.write(mlp0_exp.tobytes())
        out.write(mlp1_exp.tobytes())

    def w_hex(path, arr):
        mask = 0xFFFF if arr.dtype == np.int16 else 0xFFFFFFFF
        fmt = "{:04x}" if arr.dtype == np.int16 else "{:08x}"
        Path(path).write_text("\n".join(fmt.format(int(x) & mask) for x in arr.ravel()) + "\n")

    w_hex("/tmp/pr4_l1.hex", l1_i16)
    w_hex("/tmp/pr4_l2.hex", l2_i16)
    w_hex("/tmp/pr4_sl.hex", silu_i16)
    w_hex("/tmp/pr4_m0w.hex", m0w)
    w_hex("/tmp/pr4_m0b.hex", m0b)
    w_hex("/tmp/pr4_m1w.hex", m1w)
    w_hex("/tmp/pr4_m1b.hex", m1b)
    w_hex("/tmp/pr4_mi.hex", mlp_in)
    w_hex("/tmp/pr4_l1e.hex", l1_exp)
    w_hex("/tmp/pr4_l2e.hex", l2_exp)
    w_hex("/tmp/pr4_m0e.hex", mlp0_exp)
    w_hex("/tmp/pr4_m1e.hex", mlp1_exp)
    print(f"[OK] {OUT_BIN} ({OUT_BIN.stat().st_size} B)")
    print(f"     mlp0_exp[:4]={mlp0_exp[:4].tolist()} mlp1_exp={mlp1_exp.tolist()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
