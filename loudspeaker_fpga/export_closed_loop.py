#!/usr/bin/env python3
"""Export full 40,000-sample (5.0s) test_hi closed-loop binary for EBAZ4205 0xEBA200DB."""
from __future__ import annotations
import struct
from pathlib import Path
import numpy as np

EXPORT = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export/ph_v4_export.npz")
OUT = Path("/tmp/ph_closed_loop_40k.bin")


def main() -> int:
    d = np.load(EXPORT)
    p = np.exp(d["log_phys"]).astype(np.float64)
    # 1D LUTs (22 x 256 INT16) + scales
    l1_list = [d["fk_1d"], d["fc_1d"], d["e0_1d"], d["da0_1d"], d["ee_1d"], d["dae_1d"]]
    l1_list += [d["w_1d"][:, k] for k in range(8)]
    l1_list += [d["dw_1d"][:, k] for k in range(8)]
    l1_i16 = np.zeros((22, 256), dtype=np.int16)
    l1_sc = np.zeros(22, dtype=np.float64)
    for c, arr in enumerate(l1_list):
        sc = (float(np.max(np.abs(arr))) + 1e-18) / 32767.0
        l1_sc[c] = sc
        l1_i16[c] = np.clip(np.round(arr / sc), -32767, 32767).astype(np.int16)

    # 2D LUTs (4 x 64 x 64 INT16) + scales
    l2_list = [d["bl_2d"], d["rm_2d"], d["r2_2d"], d["r3_2d"]]
    l2_i16 = np.zeros((4, 64, 64), dtype=np.int16)
    l2_sc = np.zeros(4, dtype=np.float64)
    for c, arr in enumerate(l2_list):
        sc = (float(np.max(np.abs(arr))) + 1e-18) / 32767.0
        l2_sc[c] = sc
        l2_i16[c] = np.clip(np.round(arr / sc), -32767, 32767).astype(np.int16)

    # MLPs (weights Q3.12, activations & biases scaled by ACT_S=2048 -> range [-16, +16], SiLU LUT over [-32, +32])
    ACT_S = 2048.0
    def pack_mlp_q(ws, bs, qbits):
        s = float(1 << qbits)
        qw = np.concatenate([np.clip(np.round(w * s), -32768, 32767).astype(np.int16).ravel() for w in ws])
        qb = np.concatenate([np.clip(np.round(b * s), -32768, 32767).astype(np.int16).ravel() for b in bs])
        return qw, qb

    lp_w = [d[f"lp_w{i}"] for i in range(3)]; lp_b = [d[f"lp_b{i}"] for i in range(3)]
    ld_w = [d[f"ld_w{i}"] for i in range(3)]; ld_b = [d[f"ld_b{i}"] for i in range(3)]
    lp_qw, _ = pack_mlp_q(lp_w, lp_b, 12); _, lp_qb = pack_mlp_q(lp_w, lp_b, 11)
    ld_qw, _ = pack_mlp_q(ld_w, ld_b, 12); _, ld_qb = pack_mlp_q(ld_w, ld_b, 11)
    mw = np.zeros(2048, dtype=np.int16); mw[:1536] = lp_qw; mw[1536:1952] = ld_qw
    mb = np.zeros(128, dtype=np.int16); mb[:76] = lp_qb; mb[76:114] = ld_qb
    # In HW: silu_idx = (pre_act + 65536) >> 9  -> maps [-65536, 65536] to [0, 255]
    # With ACT_S = 2048, [-65536, 65536] corresponds to x in [-32.0, +32.0]!
    xs = np.linspace(-32.0, 32.0, 256, dtype=np.float64)
    sl_i16 = np.clip(np.round((xs / (1.0 + np.exp(-np.clip(xs, -40.0, 40.0)))) * ACT_S), -32768, 32767).astype(np.int16)

    # GL2 constants in Q5.27: scale K & r by 1/K_DIV (256.0) so fast ODE derivatives never overflow Q5.27!
    # In STEP: z <- z + (0.5 * h * K_DIV) * ((k1/K_DIV) + (k2/K_DIV)) is mathematically identical!
    K_DIV = 8192.0
    Q = float(1 << 27)
    h = float(d["h"]); dt = float(d["dt"])
    h_half_q27 = int(np.round(0.5 * h * K_DIV * Q))
    m_inv_q27 = np.clip(np.round(d["M_inv_36"] * Q), -(1 << 31), (1 << 31) - 1).astype(np.int32)
    z0 = d["z0_test"].astype(np.float64)
    scales = d["z_scales"].astype(np.float64)
    u_gl = d["u_gl"].astype(np.float64)         # (40000, 2, 2)
    y_fp64 = d["y_fp64"].astype(np.float64)     # (40000, 3)
    y_meas = d["y_meas"][:, :40000].T.astype(np.float64)  # (40000, 3)

    # Pack scalar params as float64
    scalars = np.concatenate([
        np.array([dt, h, float(d["q_min"]), float(d["q_max"]),
                  float(d["sigma_i"]), float(d["sigma_q"]), float(d["sigma_v"]), float(d["sigma_u"]),
                  float(d["sigma_phi"]), float(d["sigma_phi2"]),
                  float(d["alpha_K"]), float(d["alpha_Rm"]), float(d["alpha_Bl"])], dtype=np.float64),
        p[:24],                         # phys params
        d["mode_v_gains"].astype(np.float64),
        d["mode_x_gains"].astype(np.float64),
        d["sat_a1"].astype(np.float64),
        d["sat_a2"].astype(np.float64),
        d["sat_b"].astype(np.float64),
        scales[:19],
        z0[:19],
        d["S_skew"].ravel().astype(np.float64),
        d["damp_base"].astype(np.float64),
        l1_sc,
        l2_sc,
    ])
    n_smp = u_gl.shape[0]
    with open(OUT, "wb") as out:
        out.write(struct.pack("<iii", n_smp, h_half_q27, scalars.size))
        out.write(scalars.tobytes())
        out.write(m_inv_q27.tobytes())
        out.write(l1_i16.tobytes())
        out.write(l2_i16.tobytes())
        out.write(mw.tobytes())
        out.write(mb.tobytes())
        out.write(sl_i16.tobytes())
        out.write(u_gl.astype(np.float32).tobytes())
        out.write(y_fp64.astype(np.float32).tobytes())
        out.write(y_meas.astype(np.float32).tobytes())
    print(f"[OK] {OUT} ({OUT.stat().st_size/1024:.1f} KB, n_smp={n_smp}, n_scalars={scalars.size})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
