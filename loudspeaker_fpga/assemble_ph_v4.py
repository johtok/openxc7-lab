#!/usr/bin/env python3
"""Complete Microcode Assembler & Bit-Exact ISA Emulator for 0xEBA200E0 (ebaz_hp01_ph_auto).

Compiles the FULL PortHamiltonianLoudspeakerV4 (19 states, 3-eddy Foster ladder,
2-branch SLS creep, 2 breakup modes, 6 passive latent pH states, 8 convex magnetic
saturation terms, 2-substep GL2 chord Newton, decimated thermal theta + alpha_{K,Bl,Rm},
and [i, x_obs, v_obs] readout) into 0xEBA200E0's 1024 x 32b microcode BRAM — ZERO HDL rebuild!

Exports `/tmp/ph_auto_bundle.bin` containing ALL weights, LUTs, microcode, regs, act_luts,
and test_hi input/reference streams for direct live 40,000-sample replay on EBAZ4205.
"""
from __future__ import annotations

import struct
import time
from pathlib import Path
import numpy as np

EXPORT = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export/ph_v4_export.npz")
OUT_PROG = Path("/tmp/ph_auto_program.bin")
OUT_BUNDLE = Path("/tmp/ph_auto_bundle.bin")

Q27 = 1 << 27
K_DIV = 65536.0  # 8x headroom vs 8192 -> ±62.6V range in Q5.27 with zero R_DPHI/r_mem clipping!
S3_6 = float(np.sqrt(3.0) / 6.0)
A11, A12, A21, A22 = 0.25, 0.25 - S3_6, 0.25 + S3_6, 0.25


def enc(op: int, dst: int = 0, a: int = 0, b: int = 0, aux: int = 0) -> int:
    return ((op & 0xF) << 28) | ((dst & 0xFF) << 20) | ((a & 0xFF) << 12) | ((b & 0xFF) << 4) | (aux & 0xF)


def clip_s32(v: int) -> int:
    if v > 0x7FFFFFFF:
        return 0x7FFFFFFF
    if v < -0x80000000:
        return -0x80000000
    return int(v)


def clip_s16(v: int) -> int:
    if v > 32767:
        return 32767
    if v < -32768:
        return -32768
    return int(v)


def to_q27(x: float) -> int:
    v = int(round(x * Q27))
    assert -(1 << 31) <= v <= (1 << 31) - 1, f"Q5.27 overflow for constant {x}"
    return v


def softplus_np(x: np.ndarray) -> np.ndarray:
    return np.where(x > 20.0, x, np.log1p(np.exp(np.clip(x, -40.0, 20.0))))


def sigmoid_np(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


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


class Asm:
    def __init__(self, first_const: int = 116):
        self.code: list[int] = []
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, int, str]] = []
        self.regs = np.zeros(256, dtype=np.int32)
        self.first_const = first_const
        self.next_const = first_const
        self.const_map: dict[int, int] = {}

    def label(self, name: str):
        self.labels[name] = len(self.code)

    def const(self, val: float) -> int:
        q = to_q27(float(val))
        if q in self.const_map:
            return self.const_map[q]
        r = self.next_const
        assert r < 256, f"Out of constant registers ({r})"
        self.next_const += 1
        self.regs[r] = q
        self.const_map[q] = r
        return r

    def emit(self, op, dst=0, a=0, b=0, aux=0):
        self.code.append(enc(op, dst, a, b, aux))

    def halt(self):                     self.emit(0)
    def add(self, d, a, b):             self.emit(1, d, a, b)
    def sub(self, d, a, b):             self.emit(2, d, a, b)
    def mul(self, d, a, b):             self.emit(3, d, a, b)
    def act(self, d, a, sel):           self.emit(4, d, a, 0, sel)
    def rmax(self, d, a, b):            self.emit(5, d, a, b)
    def rmin(self, d, a, b):            self.emit(6, d, a, b)
    def shl(self, d, a, amt):           self.emit(7, d, a, amt, 1)
    def shr(self, d, a, amt):           self.emit(7, d, a, amt, 0)
    def ldr(self, d, port):             self.emit(8, d, 0, port)
    def strp(self, port, a):            self.emit(9, port, a, 0)
    def cmd(self, c):                   self.emit(10, 0, 0, 0, c)
    def cmd_async(self, c):             self.emit(10, 0, 0, 0, 8 | (c & 7))
    def wait_cmd(self):                 self.emit(10, 0, 0, 0, 0xF)
    def mov(self, d, a):                self.emit(11, d, a)
    def call(self, lbl: str):
        self.fixups.append((len(self.code), 12, lbl))
        self.emit(12)
    def ret(self):                      self.emit(13)
    def jmp(self, lbl: str):
        self.fixups.append((len(self.code), 14, lbl))
        self.emit(14)
    def decskp(self, mask: int, skip: int): self.emit(15, skip, 0, mask)

    def resolve(self) -> list[int]:
        for idx, op, lbl in self.fixups:
            tgt = self.labels[lbl]
            self.code[idx] = enc(op, tgt & 0xFF, 0, 0, (tgt >> 8) & 0x3)
        assert len(self.code) <= 1024, f"Program too large: {len(self.code)} > 1024"
        return self.code


def prepare_hardware_tables(d: dict, isa: str = "v1") -> dict:
    """Build power-of-2 pre-scaled INT16 LUT1D/LUT2D, MLP weights, M_inv, and activation LUTs.

    Power-of-2 pre-scaling lets microcode convert raw INT16 LUT outputs to exact Q5.27
    physical/normalized quantities using a single 1-cycle SHL instruction (zero MULs, zero consts!).
    """
    p = np.exp(d["log_phys"]).astype(np.float64)
    Re0, L0, Bl0, Mm, Rm0, K0 = p[0:6]
    K2, Rc2, K3, Rc3 = p[6:10]
    L2, R2_0, L3, R3_0, L4, R4 = p[10:16]
    Mm1, Km1, Rm1, Mm2, Km2, Rm2 = p[16:22]
    scales = d["z_scales"][:18].astype(np.float64)
    si, sq, sv, su = float(d["sigma_i"]), float(d["sigma_q"]), float(d["sigma_v"]), float(d["sigma_u"])
    sphi, sphi2 = float(d["sigma_phi"]), float(d["sigma_phi2"])
    inv_dp_k = 1.0 / (scales[7] * K_DIV)  # converts Force [N] -> dp_norm / K_DIV

    def q16_pow2(arr: np.ndarray, full_scale: float) -> np.ndarray:
        """Quantize array so raw_i16 / 32768.0 * full_scale == arr (exact power-of-2 shift!)."""
        mx = float(np.max(np.abs(arr)))
        assert mx < full_scale * 0.9999, f"LUT overflow: max={mx} >= full_scale={full_scale}"
        return np.clip(np.round(arr / full_scale * 32768.0), -32768, 32767).astype(np.int16)

    # LUT1D (22 x 256) with power-of-2 full_scale -> raw_i16 << (12 + log2(full_scale)) == Q5.27!
    # Check each full_scale so every value fits with maximum precision:
    #   ch 0: fk_1d (max 3.05) -> fs=4.0 (shl 14)
    #   ch 1: fc_1d (max 1.84) -> fs=2.0 (shl 13)
    #   ch 2: e0_1d * (sphi / (L0 * si))  [gives i_n = phi_n * ch2] (max ~1.10) -> fs=2.0 (shl 13)
    #   ch 3: 0.5 * (sphi^2 / L0) * e0_1d * da0_1d * inv_dp_k  [gives dH_dq_0_dp = phi_n^2 * ch3]
    #   ch 4: ee_1d * (sphi2 / (L2 * si)) [gives i2_n = phi2_n * ch4] (max ~4.1) -> fs=8.0 (shl 15)
    #   ch 5: 0.5 * (sphi2^2 / L2) * ee_1d * dae_1d * inv_dp_k [gives dH_dq_e2_dp = phi2_n^2 * ch5]
    #   ch 6..13:  w_1d[:, m] * (sphi / (L0 * si)) (max ~3.3) -> fs=4.0 (shl 14)
    #   ch 14..21: dw_1d[:, m] * (sphi^2 / L0) * inv_dp_k     -> compute fs power of 2!
    c_e0 = d["e0_1d"] * (sphi / (L0 * si))
    c_da0 = 0.5 * (sphi * sphi / L0) * d["e0_1d"] * d["da0_1d"] * inv_dp_k
    c_ee = d["ee_1d"] * (sphi2 / (L2 * si))
    c_dae = 0.5 * (sphi2 * sphi2 / L2) * d["ee_1d"] * d["dae_1d"] * inv_dp_k
    c_w = d["w_1d"] * (sphi / (L0 * si))
    c_dw = d["dw_1d"] * (sphi * sphi / L0) * inv_dp_k

    def pick_pow2(arr: np.ndarray) -> tuple[float, int]:
        mx = float(np.max(np.abs(arr))) + 1e-18
        exp2 = int(np.ceil(np.log2(mx * 1.02)))
        return float(2.0 ** exp2), 12 + exp2

    fs_fk, sh_fk = pick_pow2(d["fk_1d"])
    fs_fc, sh_fc = pick_pow2(d["fc_1d"])
    fs_e0, sh_e0 = pick_pow2(c_e0)
    fs_da0, sh_da0 = pick_pow2(c_da0)
    fs_ee, sh_ee = pick_pow2(c_ee)
    fs_dae, sh_dae = pick_pow2(c_dae)
    fs_w, sh_w = pick_pow2(c_w)
    fs_dw, sh_dw = pick_pow2(c_dw)

    l1_i16 = np.zeros((22, 256), dtype=np.int16)
    l1_i16[0] = q16_pow2(d["fk_1d"], fs_fk)
    l1_i16[1] = q16_pow2(d["fc_1d"], fs_fc)
    l1_i16[2] = q16_pow2(c_e0, fs_e0)
    l1_i16[3] = q16_pow2(c_da0, fs_da0)
    l1_i16[4] = q16_pow2(c_ee, fs_ee)
    l1_i16[5] = q16_pow2(c_dae, fs_dae)
    for m in range(8):
        l1_i16[6 + m] = q16_pow2(c_w[:, m], fs_w)
        l1_i16[14 + m] = q16_pow2(c_dw[:, m], fs_dw)

    # LUT2D (4 x 64 x 64) pre-multiplied by nominal physical constants (Bl0, Rm0, R2_0, R3_0)!
    c_bl = d["bl_2d"] * Bl0
    c_rm = d["rm_2d"] * Rm0
    c_r2 = d["r2_2d"] * R2_0
    c_r3 = d["r3_2d"] * R3_0
    fs_bl, sh_bl = pick_pow2(c_bl)
    fs_rm, sh_rm = pick_pow2(c_rm)
    fs_r2, sh_r2 = pick_pow2(c_r2)
    fs_r3, sh_r3 = pick_pow2(c_r3)

    l2_i16 = np.zeros((4, 64, 64), dtype=np.int16)
    l2_i16[0] = q16_pow2(c_bl, fs_bl)
    l2_i16[1] = q16_pow2(c_rm, fs_rm)
    l2_i16[2] = q16_pow2(c_r2, fs_r2)
    l2_i16[3] = q16_pow2(c_r3, fs_r3)

    # SiLU LUT (512-pt exact 16/512 grid on [-8, +8], Q5.10)
    ACT_S = 1024.0
    xs_silu = -8.0 + np.arange(512, dtype=np.float64) * (16.0 / 512.0)
    silu_i16 = np.clip(np.round((xs_silu / (1.0 + np.exp(-xs_silu))) * ACT_S), -32768, 32767).astype(np.int16)

    # MLP weights: NOTE ebaz_ph_auto_amaranth.py has m0_lanes=8 (depth=256), m1_lanes=2 (depth=256)!
    lp_w = [d[f"lp_w{i}"] for i in range(3)]
    lp_b = [d[f"lp_b{i}"] for i in range(3)]
    ld_w = [d[f"ld_w{i}"] for i in range(3)]
    ld_b = [d[f"ld_b{i}"] for i in range(3)]
    m0w = pack_padded(lp_w, 8, 256)
    m1w = pack_padded(ld_w, 2, 256)
    m0b = np.zeros(80, dtype=np.int16)
    m0b[:76] = np.concatenate([np.clip(np.round(b * ACT_S), -32768, 32767).astype(np.int16).ravel() for b in lp_b])
    m1b = np.zeros(48, dtype=np.int16)
    m1b[:38] = np.concatenate([np.clip(np.round(b * ACT_S), -32768, 32767).astype(np.int16).ravel() for b in ld_b])

    # M_inv_36 (Q5.27) and h_half_q27 = round(0.5 * h * K_DIV * 2^27)
    m_inv_q27 = np.clip(np.round(d["M_inv_36"] * Q27), -(1 << 31), (1 << 31) - 1).astype(np.int32)
    h_half_q27 = to_q27(0.5 * float(d["h"]) * K_DIV)

    # 4 x 256-pt Q5.27 activation LUTs:
    #   v1 (0xEBA200E0): uninterpolated step table -> bin midpoints (-8 + (idx + 0.5)*16/256)
    #   v2 (0xEBA200E1): dual-read linear interpolation -> exact endpoints (-8 + idx*16/256)
    if isa == "v2":
        xs_act = -8.0 + np.arange(256, dtype=np.float64) * (16.0 / 256.0)
    else:
        xs_act = -8.0 + (np.arange(256, dtype=np.float64) + 0.5) * (16.0 / 256.0)
    act_luts = np.zeros((4, 256), dtype=np.int32)
    act_luts[0] = [to_q27(float(sigmoid_np(x))) for x in xs_act]          # sel=0: sigmoid(x)
    act_luts[1] = [to_q27(float(softplus_np(x))) for x in xs_act]         # sel=1: softplus(x)
    act_luts[2] = [to_q27(float(np.tanh(0.4 * x))) for x in xs_act]       # sel=2: tanh(0.4*x) in [-1, 1]
    act_luts[3] = [to_q27(float(np.exp(1.2 * np.tanh(x)))) for x in xs_act]  # sel=3: exp(1.2*tanh(x))

    h = float(d["h"])
    return {
        "l1_i16": l1_i16, "l2_i16": l2_i16, "silu_i16": silu_i16,
        "m0w": m0w, "m0b": m0b, "m1w": m1w, "m1b": m1b,
        "m_inv_q27": m_inv_q27, "h_half_q27": h_half_q27, "act_luts": act_luts,
        "a11_q27": to_q27(h * K_DIV * A11),
        "a12_q27": to_q27(h * K_DIV * A12),
        "a21_q27": to_q27(h * K_DIV * A21),
        "a22_q27": to_q27(h * K_DIV * A22),
        "shifts": {
            "fk": sh_fk, "fc": sh_fc, "e0": sh_e0, "da0": sh_da0,
            "ee": sh_ee, "dae": sh_dae, "w": sh_w, "dw": sh_dw,
            "bl": sh_bl, "rm": sh_rm, "r2": sh_r2, "r3": sh_r3,
        },
    }


def build_program(d: dict, hw: dict) -> tuple[list[int], np.ndarray]:
    """Assemble the complete, 100%-exact PortHamiltonianLoudspeakerV4 microcode (<= 1024 insts).
    Supports BOTH 1-stage thermal (theta) and 2-stage Klippel thermal (T_v, T_m)!"""
    is_2stage = "log_therm" in d.files
    a = Asm(first_const=117 if is_2stage else 116)
    sh = hw["shifts"]

    p = np.exp(d["log_phys"]).astype(np.float64)
    Re0, L0, Bl0, Mm, Rm0, K0 = p[0:6]
    K2, Rc2, K3, Rc3 = p[6:10]
    L2, R2_0, L3, R3_0, L4, R4 = p[10:16]
    Mm1, Km1, Rm1, Mm2, Km2, Rm2 = p[16:22]
    if is_2stage:
        C_v, C_m, R_vm, R_va, R_ma = np.exp(d["log_therm"]).astype(np.float64)[:5]
        alpha_K_v, alpha_K_m = float(d["alpha_K"][0]), float(d["alpha_K"][1])
        alpha_Rm_v, alpha_Rm_m = float(d["alpha_Rm"][0]), float(d["alpha_Rm"][1])
        alpha_Bl_m = float(d["alpha_Bl_neg"])
    else:
        k_th, tau_th = p[22], p[23]
        alpha_K, alpha_Rm, alpha_Bl = float(d["alpha_K"]), float(d["alpha_Rm"]), float(d["alpha_Bl"])
    scales = d["z_scales"][:18].astype(np.float64)
    si, sq, sv, su = float(d["sigma_i"]), float(d["sigma_q"]), float(d["sigma_v"]), float(d["sigma_u"])
    sphi, sphi2, sphi3, sphi4 = scales[0], scales[1], scales[2], scales[3]
    dt, h = float(d["dt"]), float(d["h"])
    S_skew = d["S_skew"].astype(np.float64)
    damp_base = d["damp_base"].astype(np.float64)
    a1, a2, sb = d["sat_a1"].astype(np.float64), d["sat_a2"].astype(np.float64), d["sat_b"].astype(np.float64)
    sp_b = softplus_np(sb)
    sig_b = sigmoid_np(sb)

    # ---- Register Map (variables + constants) ----
    R_Z   = list(range(0, 18))     # persistent state z[0..17] (Q5.27)
    R_ZC  = list(range(18, 36))    # working stage state z_c[0..17] -> overwritten by rhs_sub output!
    R_K1  = list(range(36, 54))    # GL2 stage k1[0..17] / K_DIV
    R_K2  = list(range(54, 72))    # GL2 stage k2[0..17] / K_DIV
    R_U   = [72, 73, 74, 75]       # normalized input u_n[0..3] = u / sigma_u (fits Q5.27 safely!)
    R_UC  = 76                     # current normalized u_n
    R_TH  = 77                     # 1-stage: theta | 2-stage: R_TV = T_v / 20.0 [K]
    off_r = 1 if is_2stage else 0
    R_TM  = 78                     # 2-stage only: T_m / 10.0 [K]
    # Thermal derived factors (updated decimated in DECSKP!)
    R_RE_DP  = 78 + off_r   # Re(th) * si / (sphi * K_DIV)
    R_K0_DP  = 79 + off_r   # K0 * exp(...) * sq / (scales[7] * K_DIV)
    R_BL_TH  = 80 + off_r   # exp(...)
    R_RM_TH  = 81 + off_r   # exp(...)
    R_RE_TH  = 82 + off_r   # Re(th) / Re0
    # RHS working registers
    R_IN  = 83 + off_r      # i_n = i / si
    R_I2N = 84 + off_r      # i2_n = i2 / si
    R_I3N = 85 + off_r      # i3_n = i3 / si
    R_I4N = 86 + off_r      # i4_n = i4 / si
    R_VN  = 87 + off_r      # v_n = v / sv
    R_RM  = 88 + off_r      # Rm(q, v) [physical]
    R_FK  = 89 + off_r      # fk(q_n)
    R_DHDQ = 90 + off_r     # dH_dq / (scales[7] * K_DIV)
    R_DPHI = 91 + off_r     # dphi / (sphi * K_DIV)
    R_DP   = 92 + off_r     # dp / (scales[7] * K_DIV)
    R_VM1N = 93 + off_r     # vm1 / sv
    R_VM2N = 94 + off_r     # vm2 / sv
    R_FM1  = 95 + off_r     # (fm1 + fd1) / (scales[7] * K_DIV)
    R_FM2  = 96 + off_r     # (fm2 + fd2) / (scales[7] * K_DIV)
    R_FC1  = 97 + off_r     # f_c1 / (scales[7] * K_DIV)
    R_V2   = 98 + off_r
    R_V3   = 99 + off_r
    R_V4   = 100 + off_r
    R_CI   = list(range(101 + off_r, 107 + off_r)) # 6 latent c_i
    T0, T1, T2, T3, T4, T5, T6, T7, T8 = range(107 + off_r, 116 + off_r)

    # Initialize persistent state z[0..17], thermal states, and initial thermal derived regs!
    for k in range(18):
        a.regs[R_Z[k]] = to_q27(float(d["z0_test"][k]))
    if is_2stage:
        tv0_n = float(d["z0_test"][18])  # T_v / 20.0
        tm0_n = float(d["z0_test"][19])  # T_m / 10.0
        tv0 = tv0_n * 20.0
        a.regs[R_TH] = to_q27(tv0_n)
        a.regs[R_TM] = to_q27(tm0_n)
        re_th0 = 1.0 + float(np.clip(0.00393 * tv0, -0.05, 0.60))
        a.regs[R_RE_TH] = to_q27(re_th0)
        a.regs[R_RE_DP] = to_q27(Re0 * re_th0 * si / (sphi * K_DIV))
        a.regs[R_K0_DP] = to_q27(K0 * float(np.exp(np.clip(alpha_K_v * tv0_n + alpha_K_m * tm0_n, -0.35, 0.35))) * sq / (scales[7] * K_DIV))
        a.regs[R_BL_TH] = to_q27(float(np.exp(np.clip(alpha_Bl_m * tm0_n, -0.25, 0.05))))
        a.regs[R_RM_TH] = to_q27(float(np.exp(np.clip(alpha_Rm_v * tv0_n + alpha_Rm_m * tm0_n, -0.4, 0.4))))
    else:
        th0 = float(d["z0_test"][18] * d["z_scales"][18])
        a.regs[R_TH] = to_q27(th0)
        a.regs[R_RE_TH] = to_q27(1.0 + np.clip(th0, -0.1, 0.5))
        a.regs[R_RE_DP] = to_q27(Re0 * (1.0 + np.clip(th0, -0.1, 0.5)) * si / (sphi * K_DIV))
        a.regs[R_K0_DP] = to_q27(K0 * np.exp(np.clip(alpha_K * th0, -0.35, 0.35)) * sq / (scales[7] * K_DIV))
        a.regs[R_BL_TH] = to_q27(float(np.exp(np.clip(alpha_Bl * th0, -0.25, 0.25))))
        a.regs[R_RM_TH] = to_q27(float(np.exp(np.clip(alpha_Rm * th0, -0.4, 0.4))))

    # ---- Constants ----
    C_ZERO = a.const(0.0)
    C_ONE  = a.const(1.0)
    C_A11 = a.const(h * K_DIV * A11); C_A12 = a.const(h * K_DIV * A12)
    C_A21 = a.const(h * K_DIV * A21); C_A22 = a.const(h * K_DIV * A22)

    # LUT position conversion constants (pos / 16.0 in Q5.27 -> >> 7 gives exact Q8.16 / Q6.16!)
    C_Q_OFF = a.const(4.5)
    C_Q_SC1 = a.const(255.0 / 9.0 / 16.0)
    C_Q_SC2 = a.const(63.0 / 9.0 / 16.0)
    C_Q_LIM = a.const(254.999 / 16.0)
    C_2_LIM = a.const(62.999 / 16.0)

    # Velocity/momentum conversions
    C_PN_TO_VN   = a.const(scales[7] / (Mm * sv))
    C_PM1_TO_VM1 = a.const(scales[9] / (Mm1 * sv))
    C_PM2_TO_VM2 = a.const(scales[11] / (Mm2 * sv))

    # Magnetic ratios (all O(1)!)
    # i2_sat = (sphi / sphi2) * sum_m (c_w[m] * a2[m] * delta_m)
    C_I2_SAT_R = a.const(sphi / sphi2)
    # i3_n = phi3_n * ee_ch4 * (sphi3/L3) / (sphi2/L2)
    C_I3_R     = a.const((sphi3 / L3) / (sphi2 / L2))
    C_I4_R     = a.const((sphi4 / L4) / (sphi2 / L2))
    # dH_dq eddy ratios relative to phi2_n^2 * ch5:
    C_DAE3_R   = a.const((sphi3 * sphi3 / L3) / (sphi2 * sphi2 / L2))
    C_DAE4_R   = a.const((sphi4 * sphi4 / L4) / (sphi2 * sphi2 / L2))

    # Electrical equation factors -> dphi_norm / K_DIV = dphi / (sphi * K_DIV) (K_DIV=65536 -> max ~5.7 < 16!)
    C_U_DPHI   = a.const(su / (sphi * K_DIV))
    C_SI_DPHI  = a.const(si / (sphi * K_DIV))
    C_SV_DPHI  = a.const(sv / (sphi * K_DIV))
    C_R4       = a.const(R4)
    C_SI_DPHI2 = a.const(si / (sphi2 * K_DIV))
    C_SI_DPHI3 = a.const(si / (sphi3 * K_DIV))
    C_SI_DPHI4 = a.const(si / (sphi4 * K_DIV))

    # Mechanical equation factors -> dp_norm / K_DIV = dp / (scales[7] * K_DIV)
    inv_dp_k = 1.0 / (scales[7] * K_DIV)
    C_SI_DP    = a.const(si * inv_dp_k)
    C_SV_DP    = a.const(sv * inv_dp_k)
    C_K2_DP    = a.const(K2 * sq * inv_dp_k)
    C_K3_DP    = a.const(K3 * sq * inv_dp_k)
    C_KM1_DP   = a.const(Km1 * scales[8] * inv_dp_k)
    C_RM1_DP   = a.const(Rm1 * sv * inv_dp_k)
    C_KM2_DP   = a.const(Km2 * scales[10] * inv_dp_k)
    C_RM2_DP   = a.const(Rm2 * sv * inv_dp_k)

    # Kinematics & creep & breakup mode derivatives (normalized / K_DIV)
    C_DQ_V     = a.const(sv / (sq * K_DIV))
    C_DQC1_FC  = a.const((scales[7] * K_DIV) / (Rc2 * sq * K_DIV))  # Wait: f_c1 / (Rc2*sq*K_DIV) = R_FC1 * scales[7] / (Rc2*sq)
    C_DQC2_Q   = a.const(K3 / (Rc3 * K_DIV))
    C_DQM1_V   = a.const(sv / (scales[8] * K_DIV))
    C_DPM1_F   = a.const(scales[7] / scales[9])   # -(fm1+fd1) / (scales[9]*K_DIV) = -R_FM1 * (scales[7]/scales[9])
    C_DQM2_V   = a.const(sv / (scales[10] * K_DIV))
    C_DPM2_F_H = a.const(scales[7] / (scales[11] * 2.0))  # 14.6667 < 16.0; follow MUL with SHL 1
    C_ACT_HI   = a.const(7.95)  # prevents 32-bit signed wrap in RTL ac_x = op_a + (8 << 27)

    # Latent pH factors (all < 1.0 in Q5.27!)
    zlat_sc = scales[12]  # 0.01
    C_LAT_DPHI = a.const(25.0 * zlat_sc / (sphi * K_DIV))
    C_LAT_DP   = a.const(25.0 * zlat_sc * inv_dp_k)
    C_LAT_CI   = a.const(25.0 * si / (zlat_sc * K_DIV))
    C_LAT_CV   = a.const(25.0 * sv / (zlat_sc * K_DIV))
    C_DAMP_LO  = a.const(20.0 / K_DIV)
    C_DAMP_HI  = a.const(20000.0 / K_DIV)
    C_DAMP_B   = [a.const(float(damp_base[j] / K_DIV)) for j in range(6)]
    # 15 unique upper-triangular off-diagonal entries of S_skew / K_DIV
    C_S = {}
    for r in range(6):
        for c in range(r + 1, 6):
            C_S[(r, c)] = a.const(float(S_skew[r, c] / K_DIV))

    # Saturation constants (8 terms)
    C_A1   = [a.const(float(a1[m])) for m in range(8)]
    C_A2   = [a.const(float(a2[m])) for m in range(8)]
    C_SB   = [a.const(float(sb[m])) for m in range(8)]
    C_SIGB = [a.const(float(sig_b[m])) for m in range(8)]
    C_SPB  = [a.const(float(sp_b[m])) for m in range(8)]

    # Thermal constants (decimated every 64 samples for 2-stage -> high Q5.27 precision on C_m!)
    C_RE0_DP   = a.const(Re0 * si / (sphi * K_DIV))
    C_K0_BASE  = a.const(K0 * sq * inv_dp_k)
    C_HALF     = a.const(0.5)
    if is_2stage:
        decim = 64
        dt_th = decim * dt
        C_TV_PIN    = a.const((dt_th * Re0 * si * si) / (20.0 * C_v))
        C_TV_SELF   = a.const(1.0 - dt_th * (1.0 / R_vm + 1.0 / R_va) / C_v)
        C_TV_FROM_M = a.const(dt_th * (10.0 / 20.0) / (C_v * R_vm))
        C_TM_SELF   = a.const(1.0 - dt_th * (1.0 / R_vm + 1.0 / R_ma) / C_m)
        C_TM_FROM_V = a.const(dt_th * (20.0 / 10.0) / (C_m * R_vm))
        C_ACU20     = a.const(0.00393 * 20.0)
        C_TH_LO     = a.const(-0.05)
        C_TH_HI     = a.const(0.60)
        C_AK_V      = a.const(alpha_K_v);  C_AK_M = a.const(alpha_K_m)
        C_AR_V      = a.const(alpha_Rm_v); C_AR_M = a.const(alpha_Rm_m)
        C_ABL_M     = a.const(alpha_Bl_m)
    else:
        decim = 16
        C_TH_GAIN  = a.const((decim * dt * k_th * Re0 * si * si) / tau_th)
        C_TH_DECAY = a.const(1.0 - (decim * dt) / tau_th)
        C_TH_LO    = a.const(-0.1)
        C_TH_HI    = a.const(0.5)
        C_AL_K     = a.const(alpha_K)
        C_AL_BL    = a.const(alpha_Bl)
        C_AL_RM    = a.const(alpha_Rm)

    # Observe readout scaling -> output y_out[0..2] in EXACT PHYSICAL SI units:
    #   y0 = i [A] = i_n * si (max ~6 A, fits Q5.27!)
    #   y1 = x_obs [mm!]? NO: keep meters! Wait: x in meters is ~4e-3 -> in Q5.27 4e-3 * 2^27 = 536,870 (19 bits of precision!)
    #   Let's check: y_out in PHYSICAL [A, m, m/s] matches sim_ph_v4_fixed.py directly!
    C_SI      = a.const(si)
    C_SQ      = a.const(sq)
    C_SV      = a.const(sv)
    C_OBS_XM1 = a.const(float(d["mode_x_gains"][0]) * scales[8])
    C_OBS_XM2 = a.const(float(d["mode_x_gains"][1]) * scales[10])
    C_OBS_VM1 = a.const(float(d["mode_v_gains"][0]) * scales[9] / Mm1)
    C_OBS_VM2 = a.const(float(d["mode_v_gains"][1]) * scales[11] / Mm2)

    # ========================================================================
    # MAIN ENTRY (PC = 0): runs once per sample in RUN_BLOCK(N)
    # ========================================================================
    a.label("main")
    for s in range(4):
        a.ldr(R_U[s], 105 + s)
    # Sync persistent R_Z[0..17] -> hardware z_arr[0..17] on smp==0 (and every 256 smp)
    a.decskp(255, 2)
    a.call("sync_z_to_hw")

    # 2 GL2 substeps (each: cold f0 -> init_k -> 2x chord Newton -> step -> reload z)
    # On substep 0, cold rhs_sub evaluates exact f(R_Z) and leaves exact i_n(R_Z) in R_IN!
    # So we emit y_out = observe(R_Z, R_IN) right after substep-0 cold rhs_sub (zero extra cmd(6)!)
    for sub_i in range(2):
        u_a, u_b = R_U[sub_i * 2], R_U[sub_i * 2 + 1]
        a.call("copy_z_to_zc")
        a.mov(R_UC, u_a)
        a.call("rhs_sub")
        if sub_i == 0:
            a.call("emit_obs")
        a.call("init_k_from_zc")
        for _it in range(2):
            a.mov(T6, C_A11); a.mov(T7, C_A12); a.call("build_z_stage")
            a.mov(R_UC, u_a)
            a.call("rhs_sub")
            a.call("store_r1")
            a.mov(T6, C_A21); a.mov(T7, C_A22); a.call("build_z_stage")
            a.mov(R_UC, u_b)
            a.call("rhs_sub")
            a.call("store_r2")
            a.call("do_chord")
        a.cmd(1)  # GL2 STEP: z_arr += h_half * (k1 + k2)
        a.call("load_z")

    # Decimated thermal update every `decim` samples (exact 2nd-order exp!)
    a.decskp(decim - 1, 2)  # if (smp & (decim-1)) != 0 -> skip CALL thermal_upd (jump +2 to HALT!)
    a.call("thermal_upd")
    a.halt()

    # ========================================================================
    # COMPACT HELPER SUBROUTINES
    # ========================================================================
    a.label("sync_z_to_hw")
    for k in range(18):
        a.strp(k, R_Z[k])
    a.ret()

    a.label("copy_z_to_zc")
    for k in range(18):
        a.mov(R_ZC[k], R_Z[k])
    a.ret()

    a.label("load_z")
    for k in range(18):
        a.ldr(R_Z[k], k)
    a.ret()

    a.label("init_k_from_zc")
    for k in range(18):
        a.strp(18 + k, R_ZC[k])
    a.cmd(2)
    for k in range(18):
        a.ldr(R_K1[k], 18 + k)
        a.mov(R_K2[k], R_K1[k])
    a.ret()

    a.label("build_z_stage")
    for k in range(18):
        a.mul(T0, T6, R_K1[k]); a.mul(T1, T7, R_K2[k])
        a.add(T0, T0, T1); a.add(R_ZC[k], R_Z[k], T0)
    a.ret()

    a.label("store_r1")
    for k in range(18):
        a.sub(T0, R_K1[k], R_ZC[k]); a.strp(18 + k, T0)
    a.ret()

    a.label("store_r2")
    for k in range(18):
        a.sub(T0, R_K2[k], R_ZC[k]); a.strp(36 + k, T0)
    a.ret()

    a.label("do_chord")
    a.cmd(0)
    for k in range(18):
        a.ldr(R_K1[k], 18 + k); a.ldr(R_K2[k], 36 + k)
    a.ret()

    # ========================================================================
    # THERMAL UPDATE SUBROUTINE (runs once every 16/64 samples -> 0 inner-loop cost!)
    # ========================================================================
    a.label("thermal_upd")
    if is_2stage:
        # 2-stage Klippel thermal ODE:
        #   tv_next = C_TV_SELF*R_TV + C_TV_FROM_M*R_TM + C_TV_PIN*R_RE_TH*R_IN^2
        #   tm_next = C_TM_SELF*R_TM + C_TM_FROM_V*R_TV
        a.mul(T0, R_IN, R_IN); a.mul(T0, T0, R_RE_TH); a.mul(T0, T0, C_TV_PIN)
        a.mul(T1, R_TH, C_TV_SELF); a.add(T0, T0, T1)
        a.mul(T1, R_TM, C_TV_FROM_M); a.add(T2, T0, T1)   # T2 = tv_next
        a.mul(T0, R_TM, C_TM_SELF)
        a.mul(T1, R_TH, C_TM_FROM_V); a.add(R_TM, T0, T1)
        a.mov(R_TH, T2)
        # R_RE_TH = 1 + clamp(0.00393 * 20 * R_TV, -0.05, 0.60)
        a.mul(T0, R_TH, C_ACU20)
        a.rmax(T0, T0, C_TH_LO); a.rmin(T0, T0, C_TH_HI)
        a.add(R_RE_TH, C_ONE, T0)
        a.mul(R_RE_DP, C_RE0_DP, R_RE_TH)
        # K0(Tv, Tm): x = C_AK_V*R_TV + C_AK_M*R_TM -> 1 + x + 0.5*x^2
        a.mul(T0, C_AK_V, R_TH); a.mul(T1, C_AK_M, R_TM); a.add(T0, T0, T1)
        a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF); a.add(T0, C_ONE, T0); a.add(R_K0_DP, T0, T1)
        a.mul(R_K0_DP, R_K0_DP, C_K0_BASE)
        # Rm(Tv, Tm): x = C_AR_V*R_TV + C_AR_M*R_TM -> 1 + x + 0.5*x^2
        a.mul(T0, C_AR_V, R_TH); a.mul(T1, C_AR_M, R_TM); a.add(T0, T0, T1)
        a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF); a.add(T0, C_ONE, T0); a.add(R_RM_TH, T0, T1)
        # Bl(Tm): x = C_ABL_M*R_TM -> 1 + x + 0.5*x^2
        a.mul(T0, C_ABL_M, R_TM)
        a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF); a.add(T0, C_ONE, T0); a.add(R_BL_TH, T0, T1)
    else:
        # theta = theta * C_TH_DECAY + C_TH_GAIN * R_RE_TH * R_IN^2
        a.mul(T0, R_IN, R_IN)
        a.mul(T0, T0, R_RE_TH)
        a.mul(T0, T0, C_TH_GAIN)
        a.mul(T1, R_TH, C_TH_DECAY)
        a.add(R_TH, T0, T1)
        # R_RE_TH = 1 + clamp(theta, -0.1, 0.5)
        a.rmax(T0, R_TH, C_TH_LO)
        a.rmin(T0, T0, C_TH_HI)
        a.add(R_RE_TH, C_ONE, T0)
        a.mul(R_RE_DP, C_RE0_DP, R_RE_TH)
        # exp(x) ≈ 1 + x + 0.5*x^2 (exact to < 1e-5 for |x| <= 0.05!)
        for c_al, r_out, base_c in [(C_AL_K, R_K0_DP, C_K0_BASE), (C_AL_BL, R_BL_TH, None), (C_AL_RM, R_RM_TH, None)]:
            a.mul(T0, c_al, R_TH)
            a.mul(T1, T0, T0)
            a.mul(T1, T1, C_HALF)
            a.add(T0, C_ONE, T0)
            a.add(r_out, T0, T1)
            if base_c is not None:
                a.mul(r_out, r_out, base_c)
    a.ret()

    # ========================================================================
    # OBSERVE SUBROUTINE: [i, x_obs, v_obs] in physical SI -> y_out[0..2]
    # Reuses exact R_IN computed by substep-0 cold rhs_sub(R_Z) (leaves R_ZC intact!)
    # ========================================================================
    a.label("emit_obs")
    a.mul(T0, R_IN, C_SI); a.strp(109, T0)  # y0 = i [A]
    # x_obs = q + gx1*qm1 + gx2*qm2
    a.mul(T1, R_Z[4], C_SQ)
    a.mul(T3, R_Z[8], C_OBS_XM1); a.add(T1, T1, T3)
    a.mul(T3, R_Z[10], C_OBS_XM2); a.add(T1, T1, T3)
    a.strp(110, T1)                         # y1 = x_obs [m]
    # v_obs = v + gv1*vm1 + gv2*vm2
    a.mul(T2, R_Z[7], C_PN_TO_VN); a.mul(T2, T2, C_SV)
    a.mul(T3, R_Z[9], C_OBS_VM1); a.add(T2, T2, T3)
    a.mul(T3, R_Z[11], C_OBS_VM2); a.add(T2, T2, T3)
    a.strp(111, T2)                         # y2 = v_obs [m/s]
    a.ret()

    # ========================================================================
    # FULL EXACT RHS SUBROUTINE: input R_ZC[0..17], R_UC -> output R_ZC[0..17] (dz_norm / K_DIV)
    # ========================================================================
    a.label("rhs_sub")
    # ---- Pass 1: LUT1D(q_n) + LUT2D(q_n, v_n) -> e0, da0, ee, dae, w[8], dw[8], fk, rm! ----
    a.mul(R_VN, R_ZC[7], C_PN_TO_VN)
    # q_pos (Q8.16) = (clamp((q_n+4.5)*sc1) >> 7)
    a.add(T0, R_ZC[4], C_Q_OFF); a.mul(T0, T0, C_Q_SC1)
    a.rmax(T0, T0, C_ZERO); a.rmin(T0, T0, C_Q_LIM); a.shr(T0, T0, 7); a.strp(102, T0)
    # px_pos = q_n (Q6.16) — keep T8 = px_pos_q16 for Pass 2 reuse!
    a.add(T8, R_ZC[4], C_Q_OFF); a.mul(T8, T8, C_Q_SC2)
    a.rmax(T8, T8, C_ZERO); a.rmin(T8, T8, C_2_LIM); a.shr(T8, T8, 7); a.strp(103, T8)
    # py_pos = v_n (Q6.16)
    a.add(T1, R_VN, C_Q_OFF); a.mul(T1, T1, C_Q_SC2)
    a.rmax(T1, T1, C_ZERO); a.rmin(T1, T1, C_2_LIM); a.shr(T1, T1, 7); a.strp(104, T1)
    a.cmd(6)

    def sh_lut(reg: int, amt: int):
        if amt > 0:
            a.shl(reg, reg, amt)
        elif amt < 0:
            a.shr(reg, reg, -amt)

    # Save fk(q_n) and Rm(q_n, v_n) * exp(alpha_Rm * theta)
    a.ldr(R_FK, 54 + 0); sh_lut(R_FK, sh["fk"])
    a.ldr(R_RM, 76 + 1); sh_lut(R_RM, sh["rm"]); a.mul(R_RM, R_RM, R_RM_TH)

    # ---- Analytical H_mag gradients: i_n, i2_n, i3_n, i4_n, dH_dq_dp ----
    # Linear magnetic terms first:
    a.ldr(T0, 54 + 2); sh_lut(T0, sh["e0"]); a.mul(R_IN, R_ZC[0], T0)
    a.ldr(T1, 54 + 4); sh_lut(T1, sh["ee"]); a.mul(R_I2N, R_ZC[1], T1)
    a.mul(R_I3N, R_ZC[2], T1); a.mul(R_I3N, R_I3N, C_I3_R)
    a.mul(R_I4N, R_ZC[3], T1); a.mul(R_I4N, R_I4N, C_I4_R)
    # Quadratic reluctance: phi_n^2 * ch3 + (phi2_n^2 + r3*phi3_n^2 + r4*phi4_n^2) * ch5
    a.mul(T0, R_ZC[0], R_ZC[0]); a.ldr(T1, 54 + 3); sh_lut(T1, sh["da0"]); a.mul(R_DHDQ, T0, T1)
    a.mul(T0, R_ZC[1], R_ZC[1])
    a.mul(T1, R_ZC[2], R_ZC[2]); a.mul(T1, T1, C_DAE3_R); a.add(T0, T0, T1)
    a.mul(T1, R_ZC[3], R_ZC[3]); a.mul(T1, T1, C_DAE4_R); a.add(T0, T0, T1)
    a.ldr(T1, 54 + 5); sh_lut(T1, sh["dae"]); a.mul(T0, T0, T1); a.add(R_DHDQ, R_DHDQ, T0)

    # 8 convex saturation terms: accumulate into R_IN, T6 (i2_sat), R_DHDQ
    # NOTE on 0xEBA200E0 RTL OP_ACT pipeline: ac_rp latches from previous instruction's op_a,
    # and ac_x = op_a + (8<<27) wraps if op_a >= +8.0. So clamp <= 7.95, MOV T1, T1 to prime op_a,
    # then issue BOTH ACT(0) (sigmoid) and ACT(1) (softplus) back-to-back (ACT(0) reloads op_a=T1)!
    a.mov(T6, C_ZERO)
    for m in range(8):
        # T0 = lin = a1*phi_n + a2*phi2_n; T1 = min(lin + sb, 7.95)
        a.mul(T0, C_A1[m], R_ZC[0]); a.mul(T1, C_A2[m], R_ZC[1]); a.add(T0, T0, T1)
        a.add(T1, T0, C_SB[m]); a.rmin(T1, T1, C_ACT_HI); a.mov(T1, T1)
        a.act(T2, T1, 0)  # T2 = sigmoid(T1); reloads op_a = T1!
        a.act(T5, T1, 1)  # T5 = softplus(T1)!
        # delta = T2 - sig_b; T3 = w * delta
        a.sub(T2, T2, C_SIGB[m])
        a.ldr(T3, 54 + 6 + m); sh_lut(T3, sh["w"]); a.mul(T3, T3, T2)
        a.mul(T4, T3, C_A1[m]); a.add(R_IN, R_IN, T4)
        a.mul(T4, T3, C_A2[m]); a.add(T6, T6, T4)
        # sp_term = T5 - sp_b - sig_b * lin; R_DHDQ += dw * sp_term
        a.sub(T5, T5, C_SPB[m])
        a.mul(T3, C_SIGB[m], T0); a.sub(T5, T5, T3)
        a.ldr(T3, 54 + 14 + m); sh_lut(T3, sh["dw"]); a.mul(T3, T3, T5); a.add(R_DHDQ, R_DHDQ, T3)
    a.mul(T6, T6, C_I2_SAT_R); a.add(R_I2N, R_I2N, T6)

    # ---- Pass 2: LUT1D(qc1_n) + LUT2D(q_n, i_n) + MLP0/MLP1(q_n, v_n, i_n, u_n) ----
    a.add(T0, R_ZC[5], C_Q_OFF); a.mul(T0, T0, C_Q_SC1)
    a.rmax(T0, T0, C_ZERO); a.rmin(T0, T0, C_Q_LIM); a.shr(T0, T0, 7); a.strp(102, T0)
    a.strp(103, T8)  # px_pos = q_n (reused!)
    a.add(T1, R_IN, C_Q_OFF); a.mul(T1, T1, C_Q_SC2)
    a.rmax(T1, T1, C_ZERO); a.rmin(T1, T1, C_2_LIM); a.shr(T1, T1, 7); a.strp(104, T1)
    # MLP inputs (Q5.27 >> 17 == exact Q5.10!)
    a.shr(T0, R_ZC[4], 17); a.strp(98, T0)
    a.shr(T0, R_VN, 17);    a.strp(99, T0)
    a.shr(T0, R_IN, 17);    a.strp(100, T0)
    a.shr(T0, R_UC, 17);    a.strp(101, T0)
    a.cmd(6)

    # ---- Electrical & Mechanical Assembly ----
    # v2_n = r2 * (i_n - i2_n), v3_n = r3 * (i_n - i3_n), v4_n = R4 * (i_n - i4_n)
    a.ldr(T0, 76 + 2); sh_lut(T0, sh["r2"]); a.sub(T1, R_IN, R_I2N); a.mul(R_V2, T0, T1)
    a.ldr(T0, 76 + 3); sh_lut(T0, sh["r3"]); a.sub(T1, R_IN, R_I3N); a.mul(R_V3, T0, T1)
    a.sub(T1, R_IN, R_I4N); a.mul(R_V4, C_R4, T1)
    # bl = l2[0] * R_BL_TH -> T5
    a.ldr(T5, 76 + 0); sh_lut(T5, sh["bl"]); a.mul(T5, T5, R_BL_TH)

    # R_DPHI = u_n*C_U_DPHI - R_RE_DP*i_n - (v2_n+v3_n+v4_n)*C_SI_DPHI - bl*v_n*C_SV_DPHI
    a.mul(R_DPHI, R_UC, C_U_DPHI)
    a.mul(T0, R_RE_DP, R_IN); a.sub(R_DPHI, R_DPHI, T0)
    a.add(T0, R_V2, R_V3); a.add(T0, T0, R_V4); a.mul(T0, T0, C_SI_DPHI); a.sub(R_DPHI, R_DPHI, T0)
    a.mul(T0, T5, R_VN); a.mul(T0, T0, C_SV_DPHI); a.sub(R_DPHI, R_DPHI, T0)

    # Breakup modes: fm1+fd1 -> R_FM1, fm2+fd2 -> R_FM2 (in dp_norm/K_DIV units!)
    a.mul(R_VM1N, R_ZC[9], C_PM1_TO_VM1); a.mul(R_VM2N, R_ZC[11], C_PM2_TO_VM2)
    a.mul(R_FM1, C_KM1_DP, R_ZC[8]); a.sub(T0, R_VM1N, R_VN); a.mul(T0, T0, C_RM1_DP); a.add(R_FM1, R_FM1, T0)
    a.mul(R_FM2, C_KM2_DP, R_ZC[10]); a.sub(T0, R_VM2N, R_VN); a.mul(T0, T0, C_RM2_DP); a.add(R_FM2, R_FM2, T0)

    # Creep 1: R_FC1 = C_K2_DP * (qc1_n + fc(qc1_n))
    a.ldr(T0, 54 + 1); sh_lut(T0, sh["fc"]); a.add(T0, R_ZC[5], T0); a.mul(R_FC1, C_K2_DP, T0)

    # R_DP = bl*i_n*C_SI_DP - R_DHDQ - R_K0_DP*(q_n + R_FK) - R_FC1 - C_K3_DP*qc2_n - R_RM*v_n*C_SV_DP + R_FM1 + R_FM2
    a.mul(R_DP, T5, R_IN); a.mul(R_DP, R_DP, C_SI_DP)
    a.sub(R_DP, R_DP, R_DHDQ)
    a.add(T0, R_ZC[4], R_FK); a.mul(T0, T0, R_K0_DP); a.sub(R_DP, R_DP, T0)
    a.sub(R_DP, R_DP, R_FC1)
    a.mul(T0, C_K3_DP, R_ZC[6]); a.sub(R_DP, R_DP, T0)
    a.mul(T0, R_RM, R_VN); a.mul(T0, T0, C_SV_DP); a.sub(R_DP, R_DP, T0)
    a.add(R_DP, R_DP, R_FM1); a.add(R_DP, R_DP, R_FM2)

    # ---- Latent Passive Port-Hamiltonian Block (6 states: z_c[12..17]) ----
    # 1. Read m0[0..5] -> c_i[0..5] in R_CI[0..5], subtract dot(c_i, zlat)*C_LAT_DPHI from R_DPHI
    a.mov(T6, C_ZERO)
    for j in range(6):
        a.ldr(T0, 80 + j); a.shl(T0, T0, 17); a.rmin(T0, T0, C_ACT_HI); a.mov(T0, T0); a.act(R_CI[j], T0, 2)
        a.mul(T1, R_CI[j], R_ZC[12 + j]); a.add(T6, T6, T1)
    a.mul(T6, T6, C_LAT_DPHI); a.sub(R_DPHI, R_DPHI, T6)

    # 2. Read m0[6..11] -> c_v[j], subtract dot(c_v, zlat)*C_LAT_DP from R_DP,
    #    AND immediately assemble dz_lat[j] = (S_skew@zlat)[j] - damp[j]*zlat[j] + c_i*i_n*C_LAT_CI + c_v*v_n*C_LAT_CV!
    a.mov(T8, C_ZERO)  # T8 accumulates dot(c_v, zlat)
    for j in range(6):
        # T7 = c_v[j] = tanh(0.4 * m0[6+j])
        a.ldr(T6, 80 + 6 + j); a.shl(T6, T6, 17); a.rmin(T6, T6, C_ACT_HI); a.mov(T6, T6); a.act(T7, T6, 2)
        a.mul(T6, T7, R_ZC[12 + j]); a.add(T8, T8, T6)
        # Start dz_lat[j] in T{j} = c_i[j]*i_n*C_LAT_CI + c_v[j]*v_n*C_LAT_CV
        a.mul(T6, R_CI[j], R_IN); a.mul(T0 + j, T6, C_LAT_CI)
        a.mul(T6, T7, R_VN); a.mul(T6, T6, C_LAT_CV); a.add(T0 + j, T0 + j, T6)
        # Subtract damp_vec[j] * z_lat[j]
        a.ldr(T6, 92 + j); a.shl(T6, T6, 17); a.rmin(T6, T6, C_ACT_HI); a.mov(T6, T6); a.act(T6, T6, 3)
        a.mul(T6, T6, C_DAMP_B[j]); a.rmax(T6, T6, C_DAMP_LO); a.rmin(T6, T6, C_DAMP_HI)
        a.mul(T6, T6, R_ZC[12 + j]); a.sub(T0 + j, T0 + j, T6)
    a.mul(T8, T8, C_LAT_DP); a.sub(R_DP, R_DP, T8)

    # Add skew-symmetric S_skew @ z_lat (15 pairs -> 30 terms, reuses each C_S[(r,c)] twice!)
    for r in range(6):
        for c in range(r + 1, 6):
            a.mul(T6, C_S[(r, c)], R_ZC[12 + c]); a.add(T0 + r, T0 + r, T6)
            a.mul(T6, C_S[(r, c)], R_ZC[12 + r]); a.sub(T0 + c, T0 + c, T6)

    # ---- Write final 18 normalized derivatives / K_DIV into R_ZC[0..17] ----
    a.mov(R_ZC[0], R_DPHI)
    a.mul(R_ZC[1], R_V2, C_SI_DPHI2)
    a.mul(R_ZC[2], R_V3, C_SI_DPHI3)
    a.mul(R_ZC[3], R_V4, C_SI_DPHI4)
    a.mul(T6, R_VN, C_DQ_V)                        # T6 = v / (sq * K_DIV)
    a.mov(R_ZC[4], T6)                             # dq
    a.mul(T7, R_FC1, C_DQC1_FC); a.sub(R_ZC[5], T6, T7)  # dqc1
    a.mul(T7, R_ZC[6], C_DQC2_Q); a.sub(R_ZC[6], T6, T7) # dqc2
    a.mov(R_ZC[7], R_DP)                           # dp
    a.sub(T7, R_VM1N, R_VN); a.mul(R_ZC[8], T7, C_DQM1_V) # dqm1
    a.mul(T7, R_FM1, C_DPM1_F); a.sub(R_ZC[9], C_ZERO, T7) # dpm1
    a.sub(T7, R_VM2N, R_VN); a.mul(R_ZC[10], T7, C_DQM2_V) # dqm2
    a.mul(T7, R_FM2, C_DPM2_F_H); a.shl(T7, T7, 1); a.sub(R_ZC[11], C_ZERO, T7) # dpm2
    for j in range(6):
        a.mov(R_ZC[12 + j], T0 + j)
    a.ret()

    code = a.resolve()
    return code, a.regs


def build_program_v2(d: dict, hw: dict) -> tuple[list[int], np.ndarray]:
    """Assemble optimized 0xEBA200E1 (--isa v2) microcode:
    - Uses HW GL2 vector cmds: CMD 3=BUILD_Z1, CMD 4=BUILD_Z2, CMD 5=STORE_R, CMD 2=INIT_K (zc_arr), CMD 1=STEP (z->zc)
    - Uses CMD 7 (LUT_ONLY, ~92 cyc) on Pass 1
    - Uses CMD_ASYNC 6 + WAIT_CMD on Pass 2 to hide ~140 cycles of scalar math behind MLP0/MLP1
    - Removes all OP_ACT RMIN+MOV workarounds (signed(33) + dual-read lerp in RTL!)
    """
    is_2stage = "log_therm" in d.files
    # Note: R_K1/R_K2/R_ZC no longer needed in rg_mem -> HUGE free register headroom!
    #   0..17  = R_Z (persistent z[0..17], mirrored with hw z_arr on smp==0 / STEP)
    #   18..35 = R_ZC (current stage z_c[0..17] & rhs output temp)
    #   36..39 = R_U[0..3], 40 = R_UC, 41 = R_TH (Tv), 42 = R_TM (Tm if 2-stage)
    #   43..80 = working regs + T0..T8
    #   81..255 = constants (175 free constant slots!)
    a = Asm(first_const=82)
    sh = hw["shifts"]

    p = np.exp(d["log_phys"]).astype(np.float64)
    Re0, L0, Bl0, Mm, Rm0, K0 = p[0:6]
    K2, Rc2, K3, Rc3 = p[6:10]
    L2, R2_0, L3, R3_0, L4, R4 = p[10:16]
    Mm1, Km1, Rm1, Mm2, Km2, Rm2 = p[16:22]
    if is_2stage:
        C_v, C_m, R_vm, R_va, R_ma = np.exp(d["log_therm"]).astype(np.float64)[:5]
        alpha_K_v, alpha_K_m = float(d["alpha_K"][0]), float(d["alpha_K"][1])
        alpha_Rm_v, alpha_Rm_m = float(d["alpha_Rm"][0]), float(d["alpha_Rm"][1])
        alpha_Bl_m = float(d["alpha_Bl_neg"])
    else:
        k_th, tau_th = p[22], p[23]
        alpha_K, alpha_Rm, alpha_Bl = float(d["alpha_K"]), float(d["alpha_Rm"]), float(d["alpha_Bl"])
    scales = d["z_scales"][:18].astype(np.float64)
    si, sq, sv, su = float(d["sigma_i"]), float(d["sigma_q"]), float(d["sigma_v"]), float(d["sigma_u"])
    sphi, sphi2, sphi3, sphi4 = scales[0], scales[1], scales[2], scales[3]
    dt = float(d["dt"])
    S_skew = d["S_skew"].astype(np.float64)
    damp_base = d["damp_base"].astype(np.float64)
    a1, a2, sb = d["sat_a1"].astype(np.float64), d["sat_a2"].astype(np.float64), d["sat_b"].astype(np.float64)
    sp_b = softplus_np(sb)
    sig_b = sigmoid_np(sb)

    # Register layout
    R_Z   = list(range(0, 18))
    R_ZC  = list(range(18, 36))
    R_U   = [36, 37, 38, 39]
    R_UC  = 40
    R_TH  = 41   # Tv/20K (2-stage) or theta (1-stage)
    R_TM  = 42   # Tm/10K (2-stage)
    # Keep R_TH=77 and R_TM=78 aliases? Better: put R_TH=77, R_TM=78 to match ph_auto_40k_runner.c!
    R_TH  = 77
    R_TM  = 78
    R_RE_DP  = 41
    R_K0_DP  = 42
    R_BL_TH  = 43
    R_RM_TH  = 44
    R_RE_TH  = 45
    R_IN  = 46
    R_I2N = 47
    R_I3N = 48
    R_I4N = 49
    R_VN  = 50
    R_RM  = 51
    R_FK  = 52
    R_DHDQ = 53
    R_DPHI = 54
    R_DP   = 55
    R_VM1N = 56
    R_VM2N = 57
    R_FM1  = 58
    R_FM2  = 59
    R_FC1  = 60
    R_V2   = 61
    R_V3   = 62
    R_V4   = 63
    R_CI   = list(range(64, 70))
    T0, T1, T2, T3, T4, T5, T6, T7, T8 = 70, 71, 72, 73, 74, 75, 76, 79, 80
    # T0..T5 are contiguous (70..75) for dz_lat[0..5] indexing!

    for k in range(18):
        a.regs[R_Z[k]] = to_q27(float(d["z0_test"][k]))
    if is_2stage:
        tv0_n = float(d["z0_test"][18])
        tm0_n = float(d["z0_test"][19])
        tv0 = tv0_n * 20.0
        a.regs[R_TH] = to_q27(tv0_n)
        a.regs[R_TM] = to_q27(tm0_n)
        re_th0 = 1.0 + float(np.clip(0.00393 * tv0, -0.05, 0.60))
        a.regs[R_RE_TH] = to_q27(re_th0)
        a.regs[R_RE_DP] = to_q27(Re0 * re_th0 * si / (sphi * K_DIV))
        a.regs[R_K0_DP] = to_q27(K0 * float(np.exp(np.clip(alpha_K_v * tv0_n + alpha_K_m * tm0_n, -0.35, 0.35))) * sq / (scales[7] * K_DIV))
        a.regs[R_BL_TH] = to_q27(float(np.exp(np.clip(alpha_Bl_m * tm0_n, -0.25, 0.05))))
        a.regs[R_RM_TH] = to_q27(float(np.exp(np.clip(alpha_Rm_v * tv0_n + alpha_Rm_m * tm0_n, -0.4, 0.4))))
    else:
        th0 = float(d["z0_test"][18] * d["z_scales"][18])
        a.regs[R_TH] = to_q27(th0)
        a.regs[R_RE_TH] = to_q27(1.0 + np.clip(th0, -0.1, 0.5))
        a.regs[R_RE_DP] = to_q27(Re0 * (1.0 + np.clip(th0, -0.1, 0.5)) * si / (sphi * K_DIV))
        a.regs[R_K0_DP] = to_q27(K0 * np.exp(np.clip(alpha_K * th0, -0.35, 0.35)) * sq / (scales[7] * K_DIV))
        a.regs[R_BL_TH] = to_q27(float(np.exp(np.clip(alpha_Bl * th0, -0.25, 0.25))))
        a.regs[R_RM_TH] = to_q27(float(np.exp(np.clip(alpha_Rm * th0, -0.4, 0.4))))

    # Constants
    C_ZERO = a.const(0.0)
    C_ONE  = a.const(1.0)
    C_Q_OFF = a.const(4.5)
    C_Q_SC1 = a.const(255.0 / 9.0 / 16.0)
    C_Q_SC2 = a.const(63.0 / 9.0 / 16.0)
    C_Q_LIM = a.const(254.999 / 16.0)
    C_2_LIM = a.const(62.999 / 16.0)
    C_PN_TO_VN   = a.const(scales[7] / (Mm * sv))
    C_PM1_TO_VM1 = a.const(scales[9] / (Mm1 * sv))
    C_PM2_TO_VM2 = a.const(scales[11] / (Mm2 * sv))
    C_I2_SAT_R = a.const(sphi / sphi2)
    C_I3_R     = a.const((sphi3 / L3) / (sphi2 / L2))
    C_I4_R     = a.const((sphi4 / L4) / (sphi2 / L2))
    C_DAE3_R   = a.const((sphi3 * sphi3 / L3) / (sphi2 * sphi2 / L2))
    C_DAE4_R   = a.const((sphi4 * sphi4 / L4) / (sphi2 * sphi2 / L2))
    C_U_DPHI   = a.const(su / (sphi * K_DIV))
    C_SI_DPHI  = a.const(si / (sphi * K_DIV))
    C_SV_DPHI  = a.const(sv / (sphi * K_DIV))
    C_R4       = a.const(R4)
    C_SI_DPHI2 = a.const(si / (sphi2 * K_DIV))
    C_SI_DPHI3 = a.const(si / (sphi3 * K_DIV))
    C_SI_DPHI4 = a.const(si / (sphi4 * K_DIV))
    inv_dp_k = 1.0 / (scales[7] * K_DIV)
    C_SI_DP    = a.const(si * inv_dp_k)
    C_SV_DP    = a.const(sv * inv_dp_k)
    C_K2_DP    = a.const(K2 * sq * inv_dp_k)
    C_K3_DP    = a.const(K3 * sq * inv_dp_k)
    C_KM1_DP   = a.const(Km1 * scales[8] * inv_dp_k)
    C_RM1_DP   = a.const(Rm1 * sv * inv_dp_k)
    C_KM2_DP   = a.const(Km2 * scales[10] * inv_dp_k)
    C_RM2_DP   = a.const(Rm2 * sv * inv_dp_k)
    C_DQ_V     = a.const(sv / (sq * K_DIV))
    C_DQC1_FC  = a.const((scales[7] * K_DIV) / (Rc2 * sq * K_DIV))
    C_DQC2_Q   = a.const(K3 / (Rc3 * K_DIV))
    C_DQM1_V   = a.const(sv / (scales[8] * K_DIV))
    C_DPM1_F   = a.const(scales[7] / scales[9])
    C_DQM2_V   = a.const(sv / (scales[10] * K_DIV))
    C_DPM2_F_H = a.const(scales[7] / (scales[11] * 2.0))
    zlat_sc = scales[12]
    C_LAT_DPHI = a.const(25.0 * zlat_sc / (sphi * K_DIV))
    C_LAT_DP   = a.const(25.0 * zlat_sc * inv_dp_k)
    C_LAT_CI   = a.const(25.0 * si / (zlat_sc * K_DIV))
    C_LAT_CV   = a.const(25.0 * sv / (zlat_sc * K_DIV))
    C_DAMP_LO  = a.const(20.0 / K_DIV)
    C_DAMP_HI  = a.const(20000.0 / K_DIV)
    C_DAMP_B   = [a.const(float(damp_base[j] / K_DIV)) for j in range(6)]
    C_S = {(r, c): a.const(float(S_skew[r, c] / K_DIV)) for r in range(6) for c in range(r + 1, 6)}
    C_A1   = [a.const(float(a1[m])) for m in range(8)]
    C_A2   = [a.const(float(a2[m])) for m in range(8)]
    C_SB   = [a.const(float(sb[m])) for m in range(8)]
    C_SIGB = [a.const(float(sig_b[m])) for m in range(8)]
    C_SPB  = [a.const(float(sp_b[m])) for m in range(8)]
    C_RE0_DP   = a.const(Re0 * si / (sphi * K_DIV))
    C_K0_BASE  = a.const(K0 * sq * inv_dp_k)
    C_HALF     = a.const(0.5)
    if is_2stage:
        decim = 64
        dt_th = decim * dt
        C_TV_PIN    = a.const((dt_th * Re0 * si * si) / (20.0 * C_v))
        C_TV_SELF   = a.const(1.0 - dt_th * (1.0 / R_vm + 1.0 / R_va) / C_v)
        C_TV_FROM_M = a.const(dt_th * (10.0 / 20.0) / (C_v * R_vm))
        C_TM_SELF   = a.const(1.0 - dt_th * (1.0 / R_vm + 1.0 / R_ma) / C_m)
        C_TM_FROM_V = a.const(dt_th * (20.0 / 10.0) / (C_m * R_vm))
        C_ACU20     = a.const(0.00393 * 20.0)
        C_TH_LO     = a.const(-0.05)
        C_TH_HI     = a.const(0.60)
        C_AK_V      = a.const(alpha_K_v);  C_AK_M = a.const(alpha_K_m)
        C_AR_V      = a.const(alpha_Rm_v); C_AR_M = a.const(alpha_Rm_m)
        C_ABL_M     = a.const(alpha_Bl_m)
    else:
        decim = 16
        C_TH_GAIN  = a.const((decim * dt * k_th * Re0 * si * si) / tau_th)
        C_TH_DECAY = a.const(1.0 - (decim * dt) / tau_th)
        C_TH_LO    = a.const(-0.1)
        C_TH_HI    = a.const(0.5)
        C_AL_K     = a.const(alpha_K)
        C_AL_BL    = a.const(alpha_Bl)
        C_AL_RM    = a.const(alpha_Rm)
    C_SI      = a.const(si)
    C_SQ      = a.const(sq)
    C_SV      = a.const(sv)
    C_OBS_XM1 = a.const(float(d["mode_x_gains"][0]) * scales[8])
    C_OBS_XM2 = a.const(float(d["mode_x_gains"][1]) * scales[10])
    C_OBS_VM1 = a.const(float(d["mode_v_gains"][0]) * scales[9] / Mm1)
    C_OBS_VM2 = a.const(float(d["mode_v_gains"][1]) * scales[11] / Mm2)

    def sh_lut(reg: int, amt: int):
        if amt > 0: a.shl(reg, reg, amt)
        elif amt < 0: a.shr(reg, reg, -amt)

    # ========================================================================
    # MAIN ENTRY (PC = 0)
    # ========================================================================
    a.label("main")
    for s in range(4):
        a.ldr(R_U[s], 105 + s)
    a.decskp(255, 2)
    a.call("sync_z_to_hw")

    for sub_i in range(2):
        u_a, u_b = R_U[sub_i * 2], R_U[sub_i * 2 + 1]
        a.call("copy_z_to_zc")
        a.mov(R_UC, u_a)
        a.call("rhs_sub")
        if sub_i == 0:
            a.call("emit_obs")
        a.call("store_zc_hw")
        a.cmd(2)  # HW INIT_K from zc_arr!
        for _it in range(2):
            a.cmd(3)  # HW BUILD_Z1 (sets r_stage=0, writes zc_arr)
            a.call("load_zc_hw")
            a.mov(R_UC, u_a)
            a.call("rhs_sub")
            a.call("store_zc_hw")
            a.cmd(5)  # HW STORE_R stage 0
            a.cmd(4)  # HW BUILD_Z2 (sets r_stage=1, writes zc_arr)
            a.call("load_zc_hw")
            a.mov(R_UC, u_b)
            a.call("rhs_sub")
            a.call("store_zc_hw")
            a.cmd(5)  # HW STORE_R stage 1
            a.cmd(0)  # HW CHORD
        a.cmd(1)  # HW STEP (updates z_arr & zc_arr!)
        a.call("load_z")

    a.decskp(decim - 1, 2)
    a.call("thermal_upd")
    a.halt()

    # Compact vector helpers (18 single-cycle LDR/STR/MOV ops = ~18 cyc!)
    a.label("sync_z_to_hw")
    for k in range(18): a.strp(k, R_Z[k])
    a.ret()

    a.label("copy_z_to_zc")
    for k in range(18): a.mov(R_ZC[k], R_Z[k])
    a.ret()

    a.label("load_z")
    for k in range(18): a.ldr(R_Z[k], k)
    a.ret()

    a.label("load_zc_hw")
    for k in range(18): a.ldr(R_ZC[k], 112 + k)
    a.ret()

    a.label("store_zc_hw")
    for k in range(18): a.strp(112 + k, R_ZC[k])
    a.ret()

    # Thermal update (decimated every 64 or 16 samples)
    a.label("thermal_upd")
    if is_2stage:
        a.mul(T0, R_IN, R_IN); a.mul(T0, T0, R_RE_TH); a.mul(T0, T0, C_TV_PIN)
        a.mul(T1, R_TH, C_TV_SELF); a.add(T0, T0, T1)
        a.mul(T1, R_TM, C_TV_FROM_M); a.add(T2, T0, T1)
        a.mul(T0, R_TM, C_TM_SELF)
        a.mul(T1, R_TH, C_TM_FROM_V); a.add(R_TM, T0, T1)
        a.mov(R_TH, T2)
        a.mul(T0, R_TH, C_ACU20)
        a.rmax(T0, T0, C_TH_LO); a.rmin(T0, T0, C_TH_HI)
        a.add(R_RE_TH, C_ONE, T0)
        a.mul(R_RE_DP, C_RE0_DP, R_RE_TH)
        a.mul(T0, C_AK_V, R_TH); a.mul(T1, C_AK_M, R_TM); a.add(T0, T0, T1)
        a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF); a.add(T0, C_ONE, T0); a.add(R_K0_DP, T0, T1)
        a.mul(R_K0_DP, R_K0_DP, C_K0_BASE)
        a.mul(T0, C_AR_V, R_TH); a.mul(T1, C_AR_M, R_TM); a.add(T0, T0, T1)
        a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF); a.add(T0, C_ONE, T0); a.add(R_RM_TH, T0, T1)
        a.mul(T0, C_ABL_M, R_TM)
        a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF); a.add(T0, C_ONE, T0); a.add(R_BL_TH, T0, T1)
    else:
        a.mul(T0, R_IN, R_IN); a.mul(T0, T0, R_RE_TH); a.mul(T0, T0, C_TH_GAIN)
        a.mul(T1, R_TH, C_TH_DECAY); a.add(R_TH, T0, T1)
        a.rmax(T0, R_TH, C_TH_LO); a.rmin(T0, T0, C_TH_HI)
        a.add(R_RE_TH, C_ONE, T0); a.mul(R_RE_DP, C_RE0_DP, R_RE_TH)
        for c_al, r_out, base_c in [(C_AL_K, R_K0_DP, C_K0_BASE), (C_AL_BL, R_BL_TH, None), (C_AL_RM, R_RM_TH, None)]:
            a.mul(T0, c_al, R_TH); a.mul(T1, T0, T0); a.mul(T1, T1, C_HALF)
            a.add(T0, C_ONE, T0); a.add(r_out, T0, T1)
            if base_c is not None: a.mul(r_out, r_out, base_c)
    a.ret()

    # Observe readout
    a.label("emit_obs")
    a.mul(T0, R_IN, C_SI); a.strp(109, T0)
    a.mul(T1, R_Z[4], C_SQ)
    a.mul(T3, R_Z[8], C_OBS_XM1); a.add(T1, T1, T3)
    a.mul(T3, R_Z[10], C_OBS_XM2); a.add(T1, T1, T3)
    a.strp(110, T1)
    a.mul(T2, R_Z[7], C_PN_TO_VN); a.mul(T2, T2, C_SV)
    a.mul(T3, R_Z[9], C_OBS_VM1); a.add(T2, T2, T3)
    a.mul(T3, R_Z[11], C_OBS_VM2); a.add(T2, T2, T3)
    a.strp(111, T2)
    a.ret()

    # Full RHS subroutine (v2: CMD 7 Pass 1 + CMD_ASYNC 6 overlapped Pass 2 + direct dual-read lerp OP_ACT!)
    a.label("rhs_sub")
    # ---- Pass 1: LUT_ONLY (CMD 7, ~92 cyc!) ----
    a.mul(R_VN, R_ZC[7], C_PN_TO_VN)
    a.add(T0, R_ZC[4], C_Q_OFF); a.mul(T0, T0, C_Q_SC1)
    a.rmax(T0, T0, C_ZERO); a.rmin(T0, T0, C_Q_LIM); a.shr(T0, T0, 7); a.strp(102, T0)
    a.add(T8, R_ZC[4], C_Q_OFF); a.mul(T8, T8, C_Q_SC2)
    a.rmax(T8, T8, C_ZERO); a.rmin(T8, T8, C_2_LIM); a.shr(T8, T8, 7); a.strp(103, T8)
    a.add(T1, R_VN, C_Q_OFF); a.mul(T1, T1, C_Q_SC2)
    a.rmax(T1, T1, C_ZERO); a.rmin(T1, T1, C_2_LIM); a.shr(T1, T1, 7); a.strp(104, T1)
    a.cmd(7)  # LUT_ONLY (~92 cyc; note aux=8|7=0xF is WAIT_CMD in 0xEBA200E1 ISA!)

    a.ldr(R_FK, 54 + 0); sh_lut(R_FK, sh["fk"])
    a.ldr(R_RM, 76 + 1); sh_lut(R_RM, sh["rm"]); a.mul(R_RM, R_RM, R_RM_TH)

    a.ldr(T0, 54 + 2); sh_lut(T0, sh["e0"]); a.mul(R_IN, R_ZC[0], T0)
    a.ldr(T1, 54 + 4); sh_lut(T1, sh["ee"]); a.mul(R_I2N, R_ZC[1], T1)
    a.mul(R_I3N, R_ZC[2], T1); a.mul(R_I3N, R_I3N, C_I3_R)
    a.mul(R_I4N, R_ZC[3], T1); a.mul(R_I4N, R_I4N, C_I4_R)
    a.mul(T0, R_ZC[0], R_ZC[0]); a.ldr(T1, 54 + 3); sh_lut(T1, sh["da0"]); a.mul(R_DHDQ, T0, T1)
    a.mul(T0, R_ZC[1], R_ZC[1])
    a.mul(T1, R_ZC[2], R_ZC[2]); a.mul(T1, T1, C_DAE3_R); a.add(T0, T0, T1)
    a.mul(T1, R_ZC[3], R_ZC[3]); a.mul(T1, T1, C_DAE4_R); a.add(T0, T0, T1)
    a.ldr(T1, 54 + 5); sh_lut(T1, sh["dae"]); a.mul(T0, T0, T1); a.add(R_DHDQ, R_DHDQ, T0)

    # 8 convex saturation terms: NO RMIN/MOV workarounds needed in v2!
    a.mov(T6, C_ZERO)
    for m in range(8):
        a.mul(T0, C_A1[m], R_ZC[0]); a.mul(T1, C_A2[m], R_ZC[1]); a.add(T0, T0, T1)
        a.add(T1, T0, C_SB[m])
        a.act(T2, T1, 0)  # dual-read lerp sigmoid(T1)
        a.act(T5, T1, 1)  # dual-read lerp softplus(T1)
        a.sub(T2, T2, C_SIGB[m])
        a.ldr(T3, 54 + 6 + m); sh_lut(T3, sh["w"]); a.mul(T3, T3, T2)
        a.mul(T4, T3, C_A1[m]); a.add(R_IN, R_IN, T4)
        a.mul(T4, T3, C_A2[m]); a.add(T6, T6, T4)
        a.sub(T5, T5, C_SPB[m])
        a.mul(T3, C_SIGB[m], T0); a.sub(T5, T5, T3)
        a.ldr(T3, 54 + 14 + m); sh_lut(T3, sh["dw"]); a.mul(T3, T3, T5); a.add(R_DHDQ, R_DHDQ, T3)
    a.mul(T6, T6, C_I2_SAT_R); a.add(R_I2N, R_I2N, T6)

    # ---- Pass 2: Launch CMD_ASYNC 6, overlap independent math, then WAIT_CMD! ----
    a.add(T0, R_ZC[5], C_Q_OFF); a.mul(T0, T0, C_Q_SC1)
    a.rmax(T0, T0, C_ZERO); a.rmin(T0, T0, C_Q_LIM); a.shr(T0, T0, 7); a.strp(102, T0)
    a.strp(103, T8)
    a.add(T1, R_IN, C_Q_OFF); a.mul(T1, T1, C_Q_SC2)
    a.rmax(T1, T1, C_ZERO); a.rmin(T1, T1, C_2_LIM); a.shr(T1, T1, 7); a.strp(104, T1)
    a.shr(T0, R_ZC[4], 17); a.strp(98, T0)
    a.shr(T0, R_VN, 17);    a.strp(99, T0)
    a.shr(T0, R_IN, 17);    a.strp(100, T0)
    a.shr(T0, R_UC, 17);    a.strp(101, T0)
    a.cmd_async(6)  # NON-BLOCKING!

    # OVERLAPPED WORK while LUT1D+LUT2D+MLP0+MLP1 run (~140+ cycles hidden!):
    # 1. v4, breakup modes, partial R_DPHI, partial R_DP
    a.sub(T1, R_IN, R_I4N); a.mul(R_V4, C_R4, T1)
    a.mul(R_VM1N, R_ZC[9], C_PM1_TO_VM1); a.mul(R_VM2N, R_ZC[11], C_PM2_TO_VM2)
    a.mul(R_FM1, C_KM1_DP, R_ZC[8]); a.sub(T0, R_VM1N, R_VN); a.mul(T0, T0, C_RM1_DP); a.add(R_FM1, R_FM1, T0)
    a.mul(R_FM2, C_KM2_DP, R_ZC[10]); a.sub(T0, R_VM2N, R_VN); a.mul(T0, T0, C_RM2_DP); a.add(R_FM2, R_FM2, T0)
    a.mul(R_DPHI, R_UC, C_U_DPHI)
    a.mul(T0, R_RE_DP, R_IN); a.sub(R_DPHI, R_DPHI, T0)
    a.mul(T0, R_V4, C_SI_DPHI); a.sub(R_DPHI, R_DPHI, T0)
    a.sub(R_DP, C_ZERO, R_DHDQ)
    a.add(T0, R_ZC[4], R_FK); a.mul(T0, T0, R_K0_DP); a.sub(R_DP, R_DP, T0)
    a.mul(T0, C_K3_DP, R_ZC[6]); a.sub(R_DP, R_DP, T0)
    a.mul(T0, R_RM, R_VN); a.mul(T0, T0, C_SV_DP); a.sub(R_DP, R_DP, T0)
    a.add(R_DP, R_DP, R_FM1); a.add(R_DP, R_DP, R_FM2)
    # 2. Initialize dz_lat[0..5] in T0..T5 with S_skew @ z_lat (30 MACs completely hidden!)
    for j in range(6):
        a.mov(T0 + j, C_ZERO)
    for r in range(6):
        for c in range(r + 1, 6):
            a.mul(T6, C_S[(r, c)], R_ZC[12 + c]); a.add(T0 + r, T0 + r, T6)
            a.mul(T6, C_S[(r, c)], R_ZC[12 + r]); a.sub(T0 + c, T0 + c, T6)
    # 3. Kinematics independent of Pass-2 LUTs
    a.mul(T6, R_VN, C_DQ_V)
    a.mov(R_ZC[4], T6)
    a.mul(T7, R_ZC[6], C_DQC2_Q); a.sub(R_ZC[6], T6, T7)
    a.sub(T7, R_VM1N, R_VN); a.mul(R_ZC[8], T7, C_DQM1_V)
    a.mul(T7, R_FM1, C_DPM1_F); a.sub(R_ZC[9], C_ZERO, T7)
    a.sub(T7, R_VM2N, R_VN); a.mul(R_ZC[10], T7, C_DQM2_V)
    a.mul(T7, R_FM2, C_DPM2_F_H); a.shl(T7, T7, 1); a.sub(R_ZC[11], C_ZERO, T7)
    # Save T6 (= dq) in R_V4? No, keep R_V4 free -> compute dqc1 right after WAIT_CMD!
    a.wait_cmd()

    # Now finish Pass-2 dependent terms: v2, v3, bl, fc1, MLP0/MLP1
    a.ldr(T7, 76 + 2); sh_lut(T7, sh["r2"]); a.sub(T8, R_IN, R_I2N); a.mul(R_V2, T7, T8)
    a.ldr(T7, 76 + 3); sh_lut(T7, sh["r3"]); a.sub(T8, R_IN, R_I3N); a.mul(R_V3, T7, T8)
    a.add(T7, R_V2, R_V3); a.mul(T7, T7, C_SI_DPHI); a.sub(R_DPHI, R_DPHI, T7)
    a.ldr(T7, 76 + 0); sh_lut(T7, sh["bl"]); a.mul(T7, T7, R_BL_TH)
    a.mul(T8, T7, R_VN); a.mul(T8, T8, C_SV_DPHI); a.sub(R_DPHI, R_DPHI, T8)
    a.mul(T8, T7, R_IN); a.mul(T8, T8, C_SI_DP); a.add(R_DP, R_DP, T8)
    a.ldr(T7, 54 + 1); sh_lut(T7, sh["fc"]); a.add(T7, R_ZC[5], T7); a.mul(R_FC1, C_K2_DP, T7)
    a.sub(R_DP, R_DP, R_FC1)
    a.mul(T7, R_FC1, C_DQC1_FC); a.sub(R_ZC[5], R_ZC[4], T7)  # R_ZC[4] holds dq!

    # Latent pH: m0[0..5] -> c_i, m0[6..11] -> c_v, m1[0..5] -> damp (NO RMIN/MOV workarounds!)
    a.mov(T6, C_ZERO)
    for j in range(6):
        a.ldr(T7, 80 + j); a.shl(T7, T7, 17); a.act(R_CI[j], T7, 2)
        a.mul(T8, R_CI[j], R_ZC[12 + j]); a.add(T6, T6, T8)
    a.mul(T6, T6, C_LAT_DPHI); a.sub(R_DPHI, R_DPHI, T6)

    a.mov(T8, C_ZERO)
    for j in range(6):
        a.ldr(T6, 80 + 6 + j); a.shl(T6, T6, 17); a.act(T7, T6, 2)
        a.mul(T6, T7, R_ZC[12 + j]); a.add(T8, T8, T6)
        a.mul(T6, R_CI[j], R_IN); a.mul(T6, T6, C_LAT_CI); a.add(T0 + j, T0 + j, T6)
        a.mul(T6, T7, R_VN); a.mul(T6, T6, C_LAT_CV); a.add(T0 + j, T0 + j, T6)
        a.ldr(T6, 92 + j); a.shl(T6, T6, 17); a.act(T6, T6, 3)
        a.mul(T6, T6, C_DAMP_B[j]); a.rmax(T6, T6, C_DAMP_LO); a.rmin(T6, T6, C_DAMP_HI)
        a.mul(T6, T6, R_ZC[12 + j]); a.sub(T0 + j, T0 + j, T6)
    a.mul(T8, T8, C_LAT_DP); a.sub(R_DP, R_DP, T8)

    a.mov(R_ZC[0], R_DPHI)
    a.mul(R_ZC[1], R_V2, C_SI_DPHI2)
    a.mul(R_ZC[2], R_V3, C_SI_DPHI3)
    a.mul(R_ZC[3], R_V4, C_SI_DPHI4)
    a.mov(R_ZC[7], R_DP)
    for j in range(6):
        a.mov(R_ZC[12 + j], T0 + j)
    a.ret()

    code = a.resolve()
    return code, a.regs


# ============================================================================
# BIT-EXACT PYTHON EMULATOR OF 0xEBA200E0 (ebaz_ph_auto_amaranth.py)
# ============================================================================
class PhAutoEmu:
    """Bit-for-bit emulator of ebaz_ph_auto_amaranth.py (0xEBA200E0)."""

    def __init__(self, code: list[int], regs: np.ndarray, hw: dict):
        self.code = [int(c) for c in code]
        self.regs = regs.astype(np.int64).copy()
        self.act_luts = hw["act_luts"].astype(np.int64)
        self.l1 = hw["l1_i16"].astype(np.int64)
        self.l2 = hw["l2_i16"].astype(np.int64)
        self.silu = hw["silu_i16"].astype(np.int64)
        self.m_inv = hw["m_inv_q27"].astype(np.int64)
        self.h_half = int(hw["h_half_q27"])
        # Unpack m0w (8, 256) and m1w (2, 256) back to dense INT16 matrices for fast bit-exact eval
        self.m0_ws = self._unpack_mlp(hw["m0w"], [(4, 32), (32, 32), (32, 12)], 8)
        self.m0_b = hw["m0b"].astype(np.int64)
        self.m1_ws = self._unpack_mlp(hw["m1w"], [(4, 16), (16, 16), (16, 6)], 2)
        self.m1_b = hw["m1b"].astype(np.int64)
        # Hardware state arrays
        self.z_arr = np.zeros(18, dtype=np.int64)
        self.k_arr = np.zeros(36, dtype=np.int64)
        self.r_mem = np.zeros(36, dtype=np.int64)
        self.l1_out = np.zeros(22, dtype=np.int64)
        self.l2_out = np.zeros(4, dtype=np.int64)
        self.m0_out = np.zeros(12, dtype=np.int64)
        self.m1_out = np.zeros(6, dtype=np.int64)
        self.mlp_in = np.zeros(4, dtype=np.int64)
        self.q_pos = 0
        self.px_pos = 0
        self.py_pos = 0

    @staticmethod
    def _unpack_mlp(packed: np.ndarray, dims: list[tuple[int, int]], n_lanes: int) -> list[np.ndarray]:
        mats = []
        addr = 0
        for idim, odim in dims:
            n_grp = (idim + n_lanes - 1) // n_lanes
            w = np.zeros((odim, idim), dtype=np.int64)
            for oi in range(odim):
                for ig in range(n_grp):
                    for l in range(n_lanes):
                        ii = ig * n_lanes + l
                        if ii < idim:
                            w[oi, ii] = int(packed[l, addr])
                    addr += 1
            mats.append(w)
        return mats

    def _eval_mlp_exact(self, ws: list[np.ndarray], bs: np.ndarray) -> np.ndarray:
        a = self.mlp_in.copy()
        bp = 0
        for li, w in enumerate(ws):
            pre = (w @ a) >> 12
            pre = pre + bs[bp : bp + w.shape[0]]
            bp += w.shape[0]
            if li < 2:
                out = np.empty_like(pre)
                for oi in range(w.shape[0]):
                    pv = int(pre[oi])
                    if pv <= -8192:
                        out[oi] = 0
                    elif pv >= 8192:
                        out[oi] = clip_s16(pv)
                    else:
                        u = pv + 8192
                        if u <= 0:
                            idx, frac = 0, 0
                        elif u >= (511 << 5):
                            idx, frac = 511, 0
                        else:
                            idx, frac = (u >> 5) & 0x1FF, (u & 0x1F) << 11
                        v0 = int(self.silu[idx])
                        v1 = int(self.silu[idx + (1 if idx < 511 else 0)])
                        out[oi] = clip_s16(v0 + (((v1 - v0) * frac + 0x8000) >> 16))
                a = out
            else:
                a = np.clip(pre, -32768, 32767)
        return a

    def _exec_cmd(self, cmd: int):
        if cmd == 0:  # CHORD
            acc = self.m_inv @ self.r_mem
            self.k_arr = np.clip(self.k_arr - ((acc + (1 << 26)) >> 27), -0x80000000, 0x7FFFFFFF)
        elif cmd == 1:  # STEP
            ksum = self.k_arr[:18] + self.k_arr[18:]
            inc = (self.h_half * ksum + (1 << 26)) >> 27
            self.z_arr = np.clip(self.z_arr + inc, -0x80000000, 0x7FFFFFFF)
        elif cmd == 2:  # INIT_K
            self.k_arr[:18] = self.r_mem[:18]
            self.k_arr[18:] = self.r_mem[:18]
        else:  # PAR (LUT1D + LUT2D + MLP0 + MLP1)
            qi, qf = (self.q_pos >> 16) & 0xFF, self.q_pos & 0xFFFF
            v0 = self.l1[:, qi]
            v1 = self.l1[:, (qi + 1) & 0xFF]
            self.l1_out = np.clip(v0 + (((v1 - v0) * qf + 0x8000) >> 16), -32768, 32767)

            pxi, pxf = (self.px_pos >> 16) & 0x3F, self.px_pos & 0xFFFF
            pyi, pyf = (self.py_pos >> 16) & 0x3F, self.py_pos & 0xFFFF
            v00, v01 = self.l2[:, pxi, pyi], self.l2[:, pxi, (pyi + 1) & 0x3F]
            v10, v11 = self.l2[:, (pxi + 1) & 0x3F, pyi], self.l2[:, (pxi + 1) & 0x3F, (pyi + 1) & 0x3F]
            l0 = v00 + (((v01 - v00) * pyf + 0x8000) >> 16)
            l1 = v10 + (((v11 - v10) * pyf + 0x8000) >> 16)
            self.l2_out = np.clip(l0 + (((l1 - l0) * pxf + 0x8000) >> 16), -32768, 32767)

            self.m0_out = self._eval_mlp_exact(self.m0_ws, self.m0_b)
            self.m1_out = self._eval_mlp_exact(self.m1_ws, self.m1_b)

    def run_block(self, u_block_q27: np.ndarray, count_cycles: bool = False) -> tuple[np.ndarray, int]:
        n_smp = u_block_q27.shape[0]
        y_out = np.zeros((n_smp, 3), dtype=np.int32)
        total_cyc = 0
        code = self.code
        regs = self.regs
        act_luts = self.act_luts

        for smp in range(n_smp):
            pc = 0
            ret_pc = 0
            last_op_a = 0
            while True:
                ir = code[pc]
                op = (ir >> 28) & 0xF
                dst = (ir >> 20) & 0xFF
                fa = (ir >> 12) & 0xFF
                fb = (ir >> 4) & 0xFF
                aux = ir & 0xF
                cur_op_a = int(regs[fa])
                cur_op_b = int(regs[fb])
                if op == 0:  # HALT
                    last_op_a = cur_op_a
                    if count_cycles: total_cyc += 4
                    break
                elif op == 1:
                    regs[dst] = clip_s32(cur_op_a + cur_op_b); pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 2:
                    regs[dst] = clip_s32(cur_op_a - cur_op_b); pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 3:
                    regs[dst] = clip_s32((cur_op_a * cur_op_b + (1 << 26)) >> 27); pc += 1
                    if count_cycles: total_cyc += 6
                elif op == 4:
                    # Exact RTL semantics: ac_rp latches from PREVIOUS op_a with 32-bit signed wrap!
                    ac_x = ((last_op_a + (8 << 27) + (1 << 31)) & 0xFFFFFFFF) - (1 << 31)
                    if ac_x <= 0: idx = 0
                    elif ac_x >= (255 << 23): idx = 255
                    else: idx = (ac_x >> 23) & 0xFF
                    regs[dst] = int(act_luts[aux & 3, idx]); pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 5:
                    regs[dst] = cur_op_a if cur_op_a > cur_op_b else cur_op_b; pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 6:
                    regs[dst] = cur_op_a if cur_op_a < cur_op_b else cur_op_b; pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 7:
                    amt = fb & 31
                    if aux & 1: regs[dst] = clip_s32(cur_op_a << amt)
                    else:       regs[dst] = cur_op_a >> amt
                    pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 8:  # LDR
                    if fb < 18: val = int(self.z_arr[fb])
                    elif fb < 54: val = int(self.k_arr[fb - 18])
                    elif fb < 76: val = int(self.l1_out[fb - 54])
                    elif fb < 80: val = int(self.l2_out[fb - 76])
                    elif fb < 92: val = int(self.m0_out[fb - 80])
                    elif fb < 98: val = int(self.m1_out[fb - 92])
                    elif fb >= 105: val = int(u_block_q27[smp, (fb - 105) & 3])
                    else: val = 0
                    regs[dst] = val; pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 9:  # STR
                    v = cur_op_a
                    if dst < 18: self.z_arr[dst] = v
                    elif dst < 54: self.r_mem[dst - 18] = v
                    elif 98 <= dst < 102: self.mlp_in[dst - 98] = clip_s16(v)
                    elif dst == 102: self.q_pos = v & 0xFFFFFF
                    elif dst == 103: self.px_pos = v & 0x3FFFFF
                    elif dst == 104: self.py_pos = v & 0x3FFFFF
                    elif 109 <= dst < 112: y_out[smp, dst - 109] = v
                    pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 10:  # CMD
                    c = aux & 7
                    self._exec_cmd(c); pc += 1
                    if count_cycles:
                        total_cyc += 4 + (243 if c == 0 else (23 if c in (1, 2) else 255))
                elif op == 11:  # MOV
                    regs[dst] = cur_op_a; pc += 1
                    if count_cycles: total_cyc += 5
                elif op == 12:  # CALL
                    ret_pc = pc + 1; pc = ((aux & 3) << 8) | dst
                    if count_cycles: total_cyc += 4
                elif op == 13:  # RET
                    pc = ret_pc
                    if count_cycles: total_cyc += 4
                elif op == 14:  # JMP
                    pc = ((aux & 3) << 8) | dst
                    if count_cycles: total_cyc += 4
                elif op == 15:  # DECSKP
                    pc = (pc + dst) if ((smp & fb) != 0) else (pc + 1)
                    if count_cycles: total_cyc += 4
                last_op_a = cur_op_a
        return y_out, total_cyc


class PhAutoV2Emu(PhAutoEmu):
    """Bit-for-bit emulator of ebaz_ph_auto_v2_amaranth.py (0xEBA200E1)."""

    def __init__(self, code: list[int], regs: np.ndarray, hw: dict):
        super().__init__(code, regs, hw)
        self.zc_arr = np.zeros(18, dtype=np.int64)
        self.a11 = int(hw["a11_q27"])
        self.a12 = int(hw["a12_q27"])
        self.a21 = int(hw["a21_q27"])
        self.a22 = int(hw["a22_q27"])
        self.r_stage = 0

    def _exec_cmd_v2(self, cmd: int) -> int:
        if cmd == 0:  # CHORD
            acc = self.m_inv @ self.r_mem
            self.k_arr = np.clip(self.k_arr - ((acc + (1 << 26)) >> 27), -0x80000000, 0x7FFFFFFF)
            return 243
        elif cmd == 1:  # STEP (updates both z_arr and zc_arr!)
            ksum = self.k_arr[:18] + self.k_arr[18:]
            inc = (self.h_half * ksum + (1 << 26)) >> 27
            self.z_arr = np.clip(self.z_arr + inc, -0x80000000, 0x7FFFFFFF)
            self.zc_arr[:] = self.z_arr
            return 23
        elif cmd == 2:  # INIT_K from zc_arr
            self.k_arr[:18] = self.zc_arr
            self.k_arr[18:] = self.zc_arr
            return 20
        elif cmd == 3:  # BUILD_Z1
            self.r_stage = 0
            acc = self.a11 * self.k_arr[:18] + self.a12 * self.k_arr[18:]
            self.zc_arr = np.clip(self.z_arr + ((acc + (1 << 26)) >> 27), -0x80000000, 0x7FFFFFFF)
            return 22
        elif cmd == 4:  # BUILD_Z2
            self.r_stage = 1
            acc = self.a21 * self.k_arr[:18] + self.a22 * self.k_arr[18:]
            self.zc_arr = np.clip(self.z_arr + ((acc + (1 << 26)) >> 27), -0x80000000, 0x7FFFFFFF)
            return 22
        elif cmd == 5:  # STORE_R
            off = 18 if self.r_stage else 0
            self.r_mem[off : off + 18] = np.clip(self.k_arr[off : off + 18] - self.zc_arr, -0x80000000, 0x7FFFFFFF)
            return 20
        elif cmd == 6:  # FULL_PAR
            super()._exec_cmd(6)
            return 255
        else:           # CMD 7: LUT_ONLY
            qi, qf = (self.q_pos >> 16) & 0xFF, self.q_pos & 0xFFFF
            v0 = self.l1[:, qi]
            v1 = self.l1[:, (qi + 1) & 0xFF]
            self.l1_out = np.clip(v0 + (((v1 - v0) * qf + 0x8000) >> 16), -32768, 32767)
            pxi, pxf = (self.px_pos >> 16) & 0x3F, self.px_pos & 0xFFFF
            pyi, pyf = (self.py_pos >> 16) & 0x3F, self.py_pos & 0xFFFF
            v00, v01 = self.l2[:, pxi, pyi], self.l2[:, pxi, (pyi + 1) & 0x3F]
            v10, v11 = self.l2[:, (pxi + 1) & 0x3F, pyi], self.l2[:, (pxi + 1) & 0x3F, (pyi + 1) & 0x3F]
            l0 = v00 + (((v01 - v00) * pyf + 0x8000) >> 16)
            l1 = v10 + (((v11 - v10) * pyf + 0x8000) >> 16)
            self.l2_out = np.clip(l0 + (((l1 - l0) * pxf + 0x8000) >> 16), -32768, 32767)
            return 92

    def run_block(self, u_block_q27: np.ndarray, count_cycles: bool = False) -> tuple[np.ndarray, int]:
        n_smp = u_block_q27.shape[0]
        y_out = np.zeros((n_smp, 3), dtype=np.int32)
        total_cyc = 0
        code = self.code
        regs = self.regs
        act_luts = self.act_luts
        async_rem = 0

        for smp in range(n_smp):
            pc = 0
            ret_pc = 0
            cyc = 0
            while True:
                ir = code[pc]
                op = (ir >> 28) & 0xF
                dst = (ir >> 20) & 0xFF
                fa = (ir >> 12) & 0xFF
                fb = (ir >> 4) & 0xFF
                aux = ir & 0xF
                cur_op_a = int(regs[fa])
                cur_op_b = int(regs[fb])
                step_cyc = 1
                if op == 0:
                    cyc += 3; break
                elif op == 1:
                    regs[dst] = clip_s32(cur_op_a + cur_op_b); pc += 1
                elif op == 2:
                    regs[dst] = clip_s32(cur_op_a - cur_op_b); pc += 1
                elif op == 3:
                    regs[dst] = clip_s32((cur_op_a * cur_op_b + (1 << 26)) >> 27); pc += 1; step_cyc = 2
                elif op == 4:
                    ac_x = cur_op_a + (8 << 27)
                    if ac_x <= 0:
                        idx, frac = 0, 0
                    elif ac_x >= (255 << 23):
                        idx, frac = 255, 0
                    else:
                        idx, frac = (ac_x >> 23) & 0xFF, (ac_x >> 7) & 0xFFFF
                    v0 = int(act_luts[aux & 3, idx])
                    v1 = int(act_luts[aux & 3, idx + (1 if idx < 255 else 0)])
                    regs[dst] = clip_s32(v0 + (((v1 - v0) * frac + 0x8000) >> 16)); pc += 1; step_cyc = 3
                elif op == 5:
                    regs[dst] = cur_op_a if cur_op_a > cur_op_b else cur_op_b; pc += 1
                elif op == 6:
                    regs[dst] = cur_op_a if cur_op_a < cur_op_b else cur_op_b; pc += 1
                elif op == 7:
                    amt = fb & 31
                    regs[dst] = clip_s32(cur_op_a << amt) if (aux & 1) else (cur_op_a >> amt); pc += 1
                elif op == 8:
                    if fb < 18: val = int(self.z_arr[fb])
                    elif fb < 54: val = int(self.k_arr[fb - 18])
                    elif fb < 76: val = int(self.l1_out[fb - 54])
                    elif fb < 80: val = int(self.l2_out[fb - 76])
                    elif fb < 92: val = int(self.m0_out[fb - 80])
                    elif fb < 98: val = int(self.m1_out[fb - 92])
                    elif 105 <= fb < 109: val = int(u_block_q27[smp, (fb - 105) & 3])
                    elif 112 <= fb < 130: val = int(self.zc_arr[fb - 112])
                    else: val = 0
                    regs[dst] = val; pc += 1
                elif op == 9:
                    v = cur_op_a
                    if dst < 18: self.z_arr[dst] = v
                    elif dst < 54: self.r_mem[dst - 18] = v
                    elif 98 <= dst < 102: self.mlp_in[dst - 98] = clip_s16(v)
                    elif dst == 102: self.q_pos = v & 0xFFFFFF
                    elif dst == 103: self.px_pos = v & 0x3FFFFF
                    elif dst == 104: self.py_pos = v & 0x3FFFFF
                    elif 109 <= dst < 112: y_out[smp, dst - 109] = v
                    elif 112 <= dst < 130: self.zc_arr[dst - 112] = v
                    pc += 1
                elif op == 10:
                    if aux == 0xF:  # WAIT_CMD
                        step_cyc = max(1, async_rem)
                        async_rem = 0
                    elif aux & 8:   # CMD_ASYNC
                        async_rem = self._exec_cmd_v2(aux & 7)
                        step_cyc = 1
                    else:           # Blocking CMD
                        step_cyc = 2 + self._exec_cmd_v2(aux & 7)
                    pc += 1
                elif op == 11:
                    regs[dst] = cur_op_a; pc += 1
                elif op == 12:
                    ret_pc = pc + 1; pc = ((aux & 3) << 8) | dst; step_cyc = 4
                elif op == 13:
                    pc = ret_pc; step_cyc = 4
                elif op == 14:
                    pc = ((aux & 3) << 8) | dst; step_cyc = 4
                elif op == 15:
                    if (smp & fb) != 0:
                        pc = pc + dst; step_cyc = 4
                    else:
                        pc = pc + 1
                if count_cycles:
                    cyc += step_cyc
                    if async_rem > 0 and not (op == 10 and (aux & 8)):
                        async_rem = max(0, async_rem - step_cyc)
            total_cyc += cyc
        return y_out, total_cyc


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", type=Path, default=EXPORT)
    ap.add_argument("--bundle", type=Path, default=OUT_BUNDLE)
    ap.add_argument("--isa", choices=["v1", "v2"], default="v1")
    ap.add_argument("--use-55s", action="store_true", help="Export full 55s (440,000 samples) u_gl_55s into bundle")
    args = ap.parse_args()

    d = np.load(args.export)
    hw = prepare_hardware_tables(d, isa=args.isa)
    code, regs = build_program_v2(d, hw) if args.isa == "v2" else build_program(d, hw)
    is_2stage = "log_therm" in d.files
    fc = 82 if args.isa == "v2" else (117 if is_2stage else 116)
    n_consts = int(np.count_nonzero(regs[fc:]))
    print(f"[ASM {args.isa}] mode={'2-stage Klippel thermal (Tv,Tm)' if is_2stage else '1-stage thermal'} | microcode = {len(code)} / 1024 instructions ({100.0*len(code)/1024:.1f}% of BRAM)")
    print(f"[ASM {args.isa}] constants = {n_consts} / {256 - fc} constant regs")
    print(f"[ASM {args.isa}] shifts    = {hw['shifts']}")

    # Quantize normalized u_gl -> u_n_q27 (N, 4)
    su = float(d["sigma_u"])
    u_src = d["u_gl_55s"] if (args.use_55s and "u_gl_55s" in d.files) else d["u_gl"]
    u_n = u_src.reshape(-1, 4) / su
    u_n_q27 = np.clip(np.round(u_n * Q27), -(1 << 31), (1 << 31) - 1).astype(np.int32)

    # Emulate first 1024 samples bit-exactly AND check vs FP64!
    t0 = time.perf_counter()
    emu = PhAutoV2Emu(code, regs, hw) if args.isa == "v2" else PhAutoEmu(code, regs, hw)
    y_1024_q27, cyc_1024 = emu.run_block(u_n_q27[:1024], count_cycles=True)
    y_1024 = y_1024_q27.astype(np.float64) / Q27
    y_ref = d["y_fp64"][:1024]
    errs = [100.0 * np.sqrt(np.mean((y_1024[:, k] - y_ref[:, k]) ** 2)) / (np.std(y_ref[:, k]) + 1e-12) for k in range(3)]
    cyc_per_smp = cyc_1024 / 1024.0
    print(
        f"[EMU {args.isa} 1024] {time.perf_counter()-t0:.2f}s | vs_FP64: i={errs[0]:.4f}% x={errs[1]:.4f}% v={errs[2]:.4f}% "
        f"(avg={np.mean(errs):.4f}%) | est {cyc_per_smp:.0f} cyc/smp ({cyc_per_smp/50.0:.1f} us @ 50MHz = {50000.0/cyc_per_smp:.2f} kHz)"
    )

    with open(OUT_PROG, "wb") as out:
        out.write(struct.pack("<I", len(code)))
        out.write(np.array(code, dtype=np.uint32).tobytes())
        out.write(regs.tobytes())
        out.write(hw["act_luts"].tobytes())

    with open(args.bundle, "wb") as out:
        if args.isa == "v2":
            out.write(struct.pack("<iiiiiII", hw["h_half_q27"], hw["a11_q27"], hw["a12_q27"], hw["a21_q27"], hw["a22_q27"], len(code), u_n_q27.shape[0]))
        else:
            out.write(struct.pack("<iII", hw["h_half_q27"], len(code), u_n_q27.shape[0]))
        out.write(hw["m_inv_q27"].tobytes())
        out.write(hw["l1_i16"].tobytes())
        out.write(hw["l2_i16"].tobytes())
        out.write(hw["silu_i16"].tobytes())
        out.write(hw["m0w"].tobytes())
        out.write(hw["m0b"].tobytes())
        out.write(hw["m1w"].tobytes())
        out.write(hw["m1b"].tobytes())
        out.write(np.array(code, dtype=np.uint32).tobytes())
        out.write(regs.tobytes())
        out.write(hw["act_luts"].tobytes())
        out.write(u_n_q27.tobytes())
        out.write(y_1024_q27.tobytes())

    print(f"[OK] wrote {OUT_PROG} ({OUT_PROG.stat().st_size} B) and {args.bundle} ({args.bundle.stat().st_size} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
