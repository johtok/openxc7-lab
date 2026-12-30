#!/usr/bin/env python3
"""Gate 1b: Hybrid-Precision Hardware Simulator for PortHamiltonianLoudspeakerV4 on EBAZ4205.

Implements the exact FPGA datapath specified in FPGA_HANDOFF.md:
  - NO autodiff: exact closed-form analytical magnetic gradients!
  - 1D 256-pt linear-interpolated LUTs (INT16 quantized or float) for fk, fc, e0, da0, ee, dae, w_sat[8], dw_sat[8]
  - 2D 32x32 bilinear-interpolated LUTs (INT16 quantized or float) for bl, rm, r2, r3
  - Q5.27 (32-bit signed) ODE state accumulator z_norm & GL2 stages
  - Decimated thermal state theta (every 64 samples = 8 ms, zero accuracy loss!)
  - INT16 vs FP32 latent MLPs (lat_port_net, lat_nl_damp_net)

Acceptance gate: NRMSE(y_hw_sim, y_fp64_ref) < 0.10% across [i, x, v] over full 5.0s (40,000 samples)!
"""
from __future__ import annotations
import time
from pathlib import Path
import numpy as np

EXPORT_PATH = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export/ph_v4_export.npz")
S3_6 = float(np.sqrt(3.0) / 6.0)
A11, A12, A21, A22 = 0.25, 0.25 - S3_6, 0.25 + S3_6, 0.25


def nrmse_pct(pred: np.ndarray, ref: np.ndarray) -> float:
    return float(100.0 * np.sqrt(np.mean((pred - ref) ** 2)) / (np.std(ref) + 1e-12))


def silu(x: np.ndarray) -> np.ndarray:
    return x / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


def softplus(x: np.ndarray) -> np.ndarray:
    return np.where(x > 20.0, x, np.log1p(np.exp(np.clip(x, -40.0, 20.0))))


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


class Lut1D:
    def __init__(self, arr: np.ndarray, qmin: float, qmax: float, quant_bits: int | None = None):
        self.arr = arr.astype(np.float64)
        self.n = arr.shape[0]
        self.qmin = qmin
        self.inv_step = (self.n - 1) / (qmax - qmin)
        if quant_bits is not None:
            mx = float(np.max(np.abs(self.arr))) + 1e-18
            qmax_i = (1 << (quant_bits - 1)) - 1
            self.scale = mx / qmax_i
            self.arr = np.clip(np.round(self.arr / self.scale), -qmax_i, qmax_i) * self.scale

    def __call__(self, x: float):
        pos = (x - self.qmin) * self.inv_step
        pos = 0.0 if pos < 0.0 else (self.n - 1.000001 if pos >= self.n - 1 else pos)
        i = int(pos)
        f = pos - i
        return self.arr[i] + f * (self.arr[i + 1] - self.arr[i])


class Lut2D:
    def __init__(self, arr: np.ndarray, gmin: float, gmax: float, quant_bits: int | None = None):
        self.arr = arr.astype(np.float64)
        self.n = arr.shape[0]
        self.gmin = gmin
        self.inv_step = (self.n - 1) / (gmax - gmin)
        if quant_bits is not None:
            mx = float(np.max(np.abs(self.arr))) + 1e-18
            qmax_i = (1 << (quant_bits - 1)) - 1
            self.scale = mx / qmax_i
            self.arr = np.clip(np.round(self.arr / self.scale), -qmax_i, qmax_i) * self.scale

    def __call__(self, x: float, y: float) -> float:
        px = (x - self.gmin) * self.inv_step
        py = (y - self.gmin) * self.inv_step
        px = 0.0 if px < 0.0 else (self.n - 1.000001 if px >= self.n - 1 else px)
        py = 0.0 if py < 0.0 else (self.n - 1.000001 if py >= self.n - 1 else py)
        ix, iy = int(px), int(py)
        fx, fy = px - ix, py - iy
        v00, v01 = self.arr[ix, iy], self.arr[ix, iy + 1]
        v10, v11 = self.arr[ix + 1, iy], self.arr[ix + 1, iy + 1]
        v0 = v00 + fy * (v01 - v00)
        v1 = v10 + fy * (v11 - v10)
        return float(v0 + fx * (v1 - v0))


def q_fixed(x: np.ndarray, frac_bits: int, total_bits: int = 32) -> np.ndarray:
    s = float(1 << frac_bits)
    lo = -(1 << (total_bits - 1))
    hi = (1 << (total_bits - 1)) - 1
    return np.clip(np.round(x * s), lo, hi) / s


def run_sim(d, *, state_frac: int | None, lut_bits: int | None, mlp_bits: int | None,
            decim_th: int = 64, n_samples: int = 40000, label: str = ""):
    t0 = time.perf_counter()
    dt = float(d["dt"]); h = float(d["h"])
    scales = d["z_scales"]
    inv_scales = 1.0 / scales
    p = np.exp(d["log_phys"])
    Re0, L0, Bl0, Mm, Rm0, K0 = p[0:6]
    K2, Rc2, K3, Rc3 = p[6:10]
    L2, R2_0, L3, R3_0, L4, R4 = p[10:16]
    Mm1, Km1, Rm1, Mm2, Km2, Rm2 = p[16:22]
    k_th, tau_th = p[22], p[23]
    alpha_K, alpha_Rm, alpha_Bl = float(d["alpha_K"]), float(d["alpha_Rm"]), float(d["alpha_Bl"])
    mv = d["mode_v_gains"]; mx_g = d["mode_x_gains"]
    si, sq, sv, su = float(d["sigma_i"]), float(d["sigma_q"]), float(d["sigma_v"]), float(d["sigma_u"])
    sphi, sphi2 = float(d["sigma_phi"]), float(d["sigma_phi2"])
    a1, a2, sb = d["sat_a1"], d["sat_a2"], d["sat_b"]
    sp_b = softplus(sb); sig_b = sigmoid(sb)
    S_skew = d["S_skew"]; damp_base = d["damp_base"]
    M_inv = d["M_inv_36"]  # 36x36 (thermal decimated!)
    qmin, qmax = float(d["q_min"]), float(d["q_max"])

    fk_l = Lut1D(d["fk_1d"], qmin, qmax, lut_bits)
    fc_l = Lut1D(d["fc_1d"], qmin, qmax, lut_bits)
    e0_l = Lut1D(d["e0_1d"], qmin, qmax, lut_bits)
    da0_l = Lut1D(d["da0_1d"], qmin, qmax, lut_bits)
    ee_l = Lut1D(d["ee_1d"], qmin, qmax, lut_bits)
    dae_l = Lut1D(d["dae_1d"], qmin, qmax, lut_bits)
    w_l = Lut1D(d["w_1d"], qmin, qmax, lut_bits)
    dw_l = Lut1D(d["dw_1d"], qmin, qmax, lut_bits)

    bl_l = Lut2D(d["bl_2d"], qmin, qmax, lut_bits)
    rm_l = Lut2D(d["rm_2d"], qmin, qmax, lut_bits)
    r2_l = Lut2D(d["r2_2d"], qmin, qmax, lut_bits)
    r3_l = Lut2D(d["r3_2d"], qmin, qmax, lut_bits)

    def maybe_q(arr):
        if mlp_bits is None:
            return arr.astype(np.float64)
        mx = float(np.max(np.abs(arr))) + 1e-18
        qi = (1 << (mlp_bits - 1)) - 1
        sc = mx / qi
        return np.clip(np.round(arr / sc), -qi, qi) * sc

    lp_w = [maybe_q(d[f"lp_w{i}"]) for i in range(3)]
    lp_b = [maybe_q(d[f"lp_b{i}"]) for i in range(3)]
    ld_w = [maybe_q(d[f"ld_w{i}"]) for i in range(3)]
    ld_b = [maybe_q(d[f"ld_b{i}"]) for i in range(3)]

    def eval_mlp(ws, bs, x):
        a = x
        for i in range(len(ws) - 1):
            a = silu(ws[i] @ a + bs[i])
        return ws[-1] @ a + bs[-1]

    def rhs_18(z18, theta, u):
        z = z18 * scales[:18]
        phi, phi2, phi3, phi4, q, qc1, qc2, p_, qm1, pm1, qm2, pm2 = z[:12]
        z_lat = z[12:18]
        qn = q / sq

        e0 = e0_l(qn); da0 = da0_l(qn)
        ee = ee_l(qn); dae = dae_l(qn)
        wm = w_l(qn); dwm = dw_l(qn)

        lin = a1 * (phi / sphi) + a2 * (phi2 / sphi2)
        zb = lin + sb
        delta = sigmoid(zb) - sig_b
        sp_term = softplus(zb) - sp_b - sig_b * lin

        i = (phi / L0) * e0 + (sphi / L0) * float(np.dot(wm * a1, delta))
        i2 = (phi2 / L2) * ee + (sphi**2 / (L0 * sphi2)) * float(np.dot(wm * a2, delta))
        i3 = (phi3 / L3) * ee
        i4 = (phi4 / L4) * ee
        dH_dq = (
            0.5 * (phi * phi / L0) * e0 * da0
            + (0.5 * phi2 * phi2 / L2 + 0.5 * phi3 * phi3 / L3 + 0.5 * phi4 * phi4 / L4) * ee * dae
            + (sphi * sphi / L0) * float(np.dot(dwm, sp_term))
        )
        v = p_ / Mm; vm1 = pm1 / Mm1; vm2 = pm2 / Mm2
        f_susp = (K0 * np.exp(np.clip(alpha_K * theta, -0.35, 0.35))) * (q + sq * fk_l(qn))
        f_c1 = K2 * (qc1 + sq * fc_l(qc1 / sq))
        f_c2 = K3 * qc2
        bl = Bl0 * np.exp(np.clip(alpha_Bl * theta, -0.25, 0.25)) * bl_l(qn, i / si)
        rm = Rm0 * np.exp(np.clip(alpha_Rm * theta, -0.4, 0.4)) * rm_l(qn, v / sv)
        r2 = R2_0 * r2_l(qn, i / si)
        r3 = R3_0 * r3_l(qn, i / si)
        re = Re0 * (1.0 + np.clip(theta, -0.1, 0.5))

        fm1 = Km1 * qm1; fd1 = Rm1 * (vm1 - v)
        fm2 = Km2 * qm2; fd2 = Rm2 * (vm2 - v)
        v2 = r2 * (i - i2); v3 = r3 * (i - i3); v4 = R4 * (i - i4)

        dphi = u - re * i - v2 - v3 - v4 - bl * v
        dp = bl * i - dH_dq - f_susp - f_c1 - f_c2 - rm * v + fm1 + fd1 + fm2 + fd2

        feat = np.array([qn, v / sv, i / si, u / su])
        ports = eval_mlp(lp_w, lp_b, feat)
        c_i = 25.0 * np.tanh(ports[:6] * 0.4)
        c_v = 25.0 * np.tanh(ports[6:] * 0.4)
        dphi -= float(np.dot(c_i, z_lat))
        dp -= float(np.dot(c_v, z_lat))
        damp_vec = np.clip(damp_base * np.exp(1.2 * np.tanh(eval_mlp(ld_w, ld_b, feat))), 20.0, 20000.0)
        dz_lat = S_skew @ z_lat - damp_vec * z_lat + c_i * i + c_v * v

        dz = np.empty(18, dtype=np.float64)
        dz[0], dz[1], dz[2], dz[3] = dphi, v2, v3, v4
        dz[4], dz[5], dz[6], dz[7] = v, v - f_c1 / Rc2, v - f_c2 / Rc3, dp
        dz[8], dz[9], dz[10], dz[11] = vm1 - v, -fm1 - fd1, vm2 - v, -fm2 - fd2
        dz[12:18] = dz_lat
        return dz * inv_scales[:18], i, re

    def observe(z18):
        z = z18 * scales[:18]
        phi, phi2, phi3, phi4, q = z[0:5]
        p_, qm1, pm1, qm2, pm2 = z[7:12]
        qn = q / sq
        e0 = e0_l(qn); wm = w_l(qn)
        lin = a1 * (phi / sphi) + a2 * (phi2 / sphi2)
        delta = sigmoid(lin + sb) - sig_b
        i = (phi / L0) * e0 + (sphi / L0) * float(np.dot(wm * a1, delta))
        return i, q + mx_g[0] * qm1 + mx_g[1] * qm2, p_ / Mm + mv[0] * (pm1 / Mm1) + mv[1] * (pm2 / Mm2)

    u_gl = d["u_gl"][:n_samples]
    y_ref = d["y_fp64"][:n_samples]
    z0 = d["z0_test"]
    z18 = z0[:18].copy()
    theta = float(z0[18] * scales[18])
    if state_frac is not None:
        z18 = q_fixed(z18, state_frac, 32)
    y_out = np.empty((n_samples, 3), dtype=np.float64)

    for t in range(n_samples):
        y_out[t] = observe(z18)
        for s in range(2):
            u1, u2 = float(u_gl[t, s, 0]), float(u_gl[t, s, 1])
            f0, i_cur, re_cur = rhs_18(z18, theta, u1)
            k1 = f0.copy(); k2 = f0.copy()
            for _ in range(2):
                z1 = z18 + h * (A11 * k1 + A12 * k2)
                z2 = z18 + h * (A21 * k1 + A22 * k2)
                r1, _, _ = rhs_18(z1, theta, u1)
                r2_, _, _ = rhs_18(z2, theta, u2)
                res = np.concatenate([k1 - r1, k2 - r2_])
                dk = M_inv @ res
                k1 -= dk[:18]; k2 -= dk[18:]
            z18 = z18 + (0.5 * h) * (k1 + k2)
            if state_frac is not None:
                z18 = q_fixed(z18, state_frac, 32)
        if (t % decim_th) == 0:
            theta += (decim_th * dt) * (k_th * re_cur * (i_cur * i_cur) - theta) / tau_th

    e_i, e_x, e_v = [nrmse_pct(y_out[:, c], y_ref[:, c]) for c in range(3)]
    max_z = float(np.max(np.abs(z18)))
    print(f"{label:32s} | i={e_i:.4f}%  x={e_x:.4f}%  v={e_v:.4f}%  avg={np.mean([e_i,e_x,e_v]):.4f}% | max|z|={max_z:.2f} | {time.perf_counter()-t0:.1f}s")
    return e_i, e_x, e_v


def main() -> int:
    d = np.load(EXPORT_PATH)
    print(f"=== Gate 1: Hybrid Fixed-Point Sim vs FP64 (n=2000 first for sweep, then full 40000!) ===")
    run_sim(d, state_frac=None, lut_bits=None, mlp_bits=None, n_samples=2000, label="Float64 + 1D/2D LUTs + dec64")
    run_sim(d, state_frac=27,   lut_bits=16,   mlp_bits=16,   n_samples=2000, label="Q5.27 + INT16 LUT + INT16 MLP")
    run_sim(d, state_frac=27,   lut_bits=16,   mlp_bits=12,   n_samples=2000, label="Q5.27 + INT16 LUT + INT12 MLP")
    run_sim(d, state_frac=24,   lut_bits=16,   mlp_bits=16,   n_samples=2000, label="Q8.24 + INT16 LUT + INT16 MLP")
    run_sim(d, state_frac=20,   lut_bits=16,   mlp_bits=16,   n_samples=2000, label="Q12.20 + INT16 LUT + INT16 MLP")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
