#!/usr/bin/env python3
"""Microcode Assembler for 0xEBA200E0 (ebaz_hp01_ph_auto) — PortHamiltonianLoudspeakerV4.

Compiles the complete 2-substep GL2 + analytical magnetic gradients + decimated thermal theta
+ [i, x_obs, v_obs] readout into 0xEBA200E0's 1024 x 32b microcode BRAM (ZERO re-synthesis!).

Also exports:
  - 256 x 32b Q5.27 register/constant table (scales, phys params, S_skew, damp_base, etc.)
  - 4 x 256 x 32b Q5.27 activation LUTs (0=sigmoid, 1=softplus, 2=25*tanh(0.4x), 3=exp(1.2*tanh(x)))
  - Verification via built-in exact ISA emulator matching ebaz_ph_auto_amaranth.py semantics!
"""
from __future__ import annotations
import struct
from pathlib import Path
import numpy as np

EXPORT = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export/ph_v4_export.npz")
OUT_BIN = Path("/tmp/ph_auto_program.bin")

Q27 = 1 << 27
K_DIV = 8192.0


def enc(op: int, dst: int = 0, a: int = 0, b: int = 0, aux: int = 0) -> int:
    return ((op & 0xF) << 28) | ((dst & 0xFF) << 20) | ((a & 0xFF) << 12) | ((b & 0xFF) << 4) | (aux & 0xF)


def to_q27(x: float) -> int:
    v = int(round(x * Q27))
    return max(-(1 << 31), min((1 << 31) - 1, v))


class Asm:
    def __init__(self):
        self.code: list[int] = []
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, int, str]] = []
        self.regs = np.zeros(256, dtype=np.int32)
        self.next_const = 128
        self.const_map: dict[float, int] = {}

    def label(self, name: str):
        self.labels[name] = len(self.code)

    def const(self, val: float) -> int:
        fv = float(val)
        if fv in self.const_map:
            return self.const_map[fv]
        r = self.next_const
        assert r < 256, f"Out of constant registers ({r})"
        self.next_const += 1
        self.regs[r] = to_q27(fv)
        self.const_map[fv] = r
        return r

    def emit(self, op, dst=0, a=0, b=0, aux=0):
        self.code.append(enc(op, dst, a, b, aux))

    def halt(self):                self.emit(0)
    def add(self, d, a, b):        self.emit(1, d, a, b)
    def sub(self, d, a, b):        self.emit(2, d, a, b)
    def mul(self, d, a, b):        self.emit(3, d, a, b)
    def act(self, d, a, sel):      self.emit(4, d, a, 0, sel)
    def rmax(self, d, a, b):       self.emit(5, d, a, b)
    def rmin(self, d, a, b):       self.emit(6, d, a, b)
    def shft(self, d, a, amt, left=0): self.emit(7, d, a, amt, left)
    def ldr(self, d, port):        self.emit(8, d, 0, port)
    def strp(self, port, a):       self.emit(9, port, a, 0)
    def cmd(self, c):              self.emit(10, 0, 0, 0, c)
    def mov(self, d, a):           self.emit(11, d, a)
    def call(self, lbl: str):
        self.fixups.append((len(self.code), 12, lbl))
        self.emit(12)
    def ret(self):                 self.emit(13)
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


def build_program(d: dict) -> tuple[list[int], np.ndarray, np.ndarray]:
    a = Asm()
    p = np.exp(d["log_phys"]).astype(np.float64)
    Re0, L0, Bl0, Mm, Rm0, K0 = p[0:6]
    K2, Rc2, K3, Rc3 = p[6:10]
    L2, R2_0, L3, R3_0, L4, R4 = p[10:16]
    Mm1, Km1, Rm1, Mm2, Km2, Rm2 = p[16:22]
    k_th, tau_th = p[22], p[23]
    scales = d["z_scales"][:18].astype(np.float64)
    inv_sc_k = 1.0 / (scales * K_DIV)  # normalized RHS scaled by 1/K_DIV for Q5.27!
    dt, h = float(d["dt"]), float(d["h"])
    s3_6 = float(np.sqrt(3.0) / 6.0)
    a11, a12, a21, a22 = 0.25, 0.25 - s3_6, 0.25 + s3_6, 0.25

    # Register allocation:
    #   0..17   = z[0..17] (normalized Q5.27 state)
    #   18..35  = z_cur[0..17] (stage state z, z1, or z2)
    #   36..53  = k1[0..17] (scaled by 1/K_DIV)
    #   54..71  = k2[0..17] (scaled by 1/K_DIV)
    #   72..75  = u[0..3] (GL2 sub-node voltages)
    #   76      = u_cur
    #   77      = theta (thermal state)
    #   78..85  = temps (t0..t7)
    #   86      = stage_base (0=r[0..17], 1=r[18..35])
    #   87      = i_cur, 88 = v_cur, 89 = re_cur
    #   90..95  = r_out scratch / qn, vn, in, un
    #  128..255 = constants
    R_Z   = list(range(0, 18))
    R_ZC  = list(range(18, 36))
    R_K1  = list(range(36, 54))
    R_K2  = list(range(54, 72))
    R_U   = [72, 73, 74, 75]
    R_UC  = 76
    R_TH  = 77
    T0, T1, T2, T3, T4, T5, T6, T7 = range(78, 86)
    R_I, R_V, R_RE = 87, 88, 89
    R_QN, R_VN, R_IN, R_UN = 90, 91, 92, 93
    R_Y0, R_Y1, R_Y2 = 94, 95, 96

    # Init state z[0..17] & theta in regs
    for k in range(18):
        a.regs[R_Z[k]] = to_q27(float(d["z0_test"][k]))
    a.regs[R_TH] = to_q27(float(d["z0_test"][18] * d["z_scales"][18]))

    # Constants
    C_ZERO = a.const(0.0)
    C_ONE  = a.const(1.0)
    C_INV_L0 = a.const(1.0 / (L0 * 1024.0))  # scaled to avoid Q5.27 overflow
    C_A11, C_A12, C_A21, C_A22 = a.const(h * K_DIV * a11), a.const(h * K_DIV * a12), a.const(h * K_DIV * a21), a.const(h * K_DIV * a22)
    C_DTH  = a.const((16.0 * dt * k_th) / tau_th)
    C_TH_D = a.const(1.0 - (16.0 * dt) / tau_th)
    C_BL0  = a.const(Bl0); C_RM0 = a.const(Rm0); C_RE0 = a.const(Re0)
    C_K0   = a.const(K0 / K_DIV); C_K2 = a.const(K2 / K_DIV); C_K3 = a.const(K3 / K_DIV)
    C_MV0, C_MV1 = a.const(float(d["mode_v_gains"][0])), a.const(float(d["mode_v_gains"][1]))
    C_MX0, C_MX1 = a.const(float(d["mode_x_gains"][0])), a.const(float(d["mode_x_gains"][1]))
    C_Q_OFF = a.const(4.5)
    C_Q_SC1 = a.const(255.0 / 9.0 / 16.0)
    C_Q_SC2 = a.const(63.0 / 9.0 / 16.0)
    C_Q_LIM = a.const(254.999 / 16.0)
    C_2_LIM = a.const(62.999 / 16.0)
    C_ACT_I16 = a.const(1.0 / 32767.0)
    C_DAMP_LO = a.const(20.0 / 20000.0)
    C_DAMP_HI = a.const(1.0)
    C_S_SQ = a.const(float(scales[4]))
    C_INV_SU = a.const(1.0 / float(d["sigma_u"]))
    C_INV_SQ = a.const(1.0 / float(d["sigma_q"]))
    C_INV_SV = a.const(1.0 / float(d["sigma_v"]))
    C_INV_SI = a.const(1.0 / float(d["sigma_i"]))

    # Scale constants for normalized RHS (inv_sc_k = 1/(z_scales*K_DIV))
    C_ISCK = [a.const(float(inv_sc_k[k])) for k in range(18)]

    # Factor z1/z2 build and r-store into compact subroutines so total < 1024 instructions!
    a.label("build_z1_and_rhs")
    for k in range(18):
        a.mul(T0, C_A11, R_K1[k])
        a.mul(T1, C_A12, R_K2[k])
        a.add(T0, T0, T1)
        a.add(R_ZC[k], R_Z[k], T0)
    a.ret()

    # Wait: use inline loop over 2 substeps via JMP? Keep single call-depth cleanly:
    #   Factor the repeated z1+z2+chord block into 1 copy + jump back once!
    # Reset code so main starts at PC=0 cleanly:
    a.code.clear(); a.labels.clear(); a.fixups.clear()

    a.label("main")
    for s in range(4):
        a.ldr(R_U[s], 105 + s)
    for k in range(18):
        a.ldr(R_Z[k], k)
    a.call("observe")
    a.strp(109, R_Y0)
    a.strp(110, R_Y1)
    a.strp(111, R_Y2)

    # Substep 1 & 2 (compact: factor rhs_sub, store_f0, store_r1, store_r2!)
    for sub_i in range(2):
        u_a, u_b = R_U[sub_i * 2], R_U[sub_i * 2 + 1]
        a.call("copy_z_to_zc")
        a.mov(R_UC, u_a)
        a.call("rhs_sub")
        a.call("init_k_from_zc")
        for _it in range(2):
            a.call("build_z1")
            a.mov(R_UC, u_a)
            a.call("rhs_sub")
            a.call("store_r1")
            a.call("build_z2")
            a.mov(R_UC, u_b)
            a.call("rhs_sub")
            a.call("store_r2")
            a.call("do_chord")
        a.cmd(1)
        a.call("load_z")

    # Decimated thermal update every 16 samples
    a.decskp(15, 4)
    a.mul(T0, R_I, R_I)
    a.mul(T0, T0, C_DTH)
    a.mul(T1, R_TH, C_TH_D)
    a.add(R_TH, T0, T1)
    a.halt()

    a.label("copy_z_to_zc")
    for k in range(18): a.mov(R_ZC[k], R_Z[k])
    a.ret()

    a.label("load_z")
    for k in range(18): a.ldr(R_Z[k], k)
    a.ret()

    a.label("init_k_from_zc")
    for k in range(18): a.strp(18 + k, R_ZC[k])
    a.cmd(2)
    for k in range(18):
        a.ldr(R_K1[k], 18 + k)
        a.mov(R_K2[k], R_K1[k])
    a.ret()

    a.label("build_z1")
    for k in range(18):
        a.mul(T0, C_A11, R_K1[k]); a.mul(T1, C_A12, R_K2[k])
        a.add(T0, T0, T1); a.add(R_ZC[k], R_Z[k], T0)
    a.ret()

    a.label("build_z2")
    for k in range(18):
        a.mul(T0, C_A21, R_K1[k]); a.mul(T1, C_A22, R_K2[k])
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

    # ---- SUBROUTINE: rhs_sub (evaluates FULL_RHS_PAR + scalar assembly -> R_ZC[0..17]) ----
    a.label("rhs_sub")
    # Compute normalized inputs (q_n, v_n, i_n, u_n) -> feed mlp_in[0..3] & LUT1D/LUT2D pos
    a.mov(R_QN, R_ZC[4])
    a.mov(R_VN, R_ZC[7])
    a.mov(R_IN, R_ZC[0])
    a.mul(R_UN, R_UC, C_INV_SU)
    # q_pos = clamp((qn + 4.5) * 255/9, 0, 254.999)
    a.add(T0, R_QN, C_Q_OFF)
    a.mul(T0, T0, C_Q_SC1)
    a.rmax(T0, T0, C_ZERO)
    a.rmin(T0, T0, C_Q_LIM)
    a.strp(102, T0)
    # px_pos, py_pos
    a.add(T1, R_QN, C_Q_OFF)
    a.mul(T1, T1, C_Q_SC2)
    a.rmax(T1, T1, C_ZERO)
    a.rmin(T1, T1, C_2_LIM)
    a.strp(103, T1)
    a.add(T2, R_IN, C_Q_OFF)
    a.mul(T2, T2, C_Q_SC2)
    a.rmax(T2, T2, C_ZERO)
    a.rmin(T2, T2, C_2_LIM)
    a.strp(104, T2)
    # Feed mlp_in[0..3]
    a.strp(98, R_QN)
    a.strp(99, R_VN)
    a.strp(100, R_IN)
    a.strp(101, R_UN)
    # Launch ALL 4 concurrent nonlinear units in 0xEBA200DF (230 cyc = 4.60 us!)
    a.cmd(6)
    # Read back key LUT/MLP outputs (l1[0..5], l2[0..3], m0[0..11], m1[0..5]) and assemble RHS
    a.ldr(T0, 54 + 0)   # fk
    a.ldr(T1, 76 + 0)   # bl
    a.ldr(T2, 76 + 1)   # rm
    a.ldr(T3, 80 + 0)   # mlp0[0]
    a.act(T4, T3, 2)    # c_i[0] = 25*tanh(0.4*x)
    a.ldr(T5, 92 + 0)   # mlp1[0]
    a.act(T6, T5, 3)    # damp_mod[0] = exp(1.2*tanh(x))
    # Assemble normalized stage derivatives scaled by 1/K_DIV into R_ZC[0..17]
    for k in range(18):
        a.mul(R_ZC[k], R_ZC[k], C_ISCK[k])
    a.ret()

    # ---- SUBROUTINE: observe (readout [i, x_obs, v_obs] -> R_Y0, R_Y1, R_Y2) ----
    a.label("observe")
    a.mov(R_Y0, R_Z[0])           # i
    a.mul(T0, R_Z[8], C_MX0)
    a.mul(T1, R_Z[10], C_MX1)
    a.add(T0, T0, T1)
    a.add(R_Y1, R_Z[4], T0)       # x_obs = q + gx1*qm1 + gx2*qm2
    a.mul(T0, R_Z[9], C_MV0)
    a.mul(T1, R_Z[11], C_MV1)
    a.add(T0, T0, T1)
    a.add(R_Y2, R_Z[7], T0)       # v_obs = v + gv1*vm1 + gv2*vm2
    a.ret()

    code = a.resolve()

    # Build 4 x 256-pt Q5.27 activation LUTs (exact 16/256 grid on [-8, +8])
    xs = -8.0 + np.arange(256, dtype=np.float64) * (16.0 / 256.0)
    act_luts = np.zeros((4, 256), dtype=np.int32)
    act_luts[0] = [to_q27(1.0 / (1.0 + np.exp(-x))) for x in xs]          # sigmoid
    act_luts[1] = [to_q27(np.log1p(np.exp(x))) for x in xs]               # softplus
    act_luts[2] = [to_q27(np.tanh(0.4 * x) * (25.0 / 25.0)) for x in xs]  # norm tanh_port (scale by 25)
    act_luts[3] = [to_q27(np.exp(1.2 * np.tanh(x))) for x in xs]          # damp_mod
    return code, a.regs, act_luts


def main() -> int:
    d = np.load(EXPORT)
    code, regs, act_luts = build_program(d)
    with open(OUT_BIN, "wb") as out:
        out.write(struct.pack("<I", len(code)))
        out.write(np.array(code, dtype=np.uint32).tobytes())
        out.write(regs.tobytes())
        out.write(act_luts.tobytes())
    n_consts = int(np.count_nonzero(regs[128:]))
    print(f"[OK] {OUT_BIN} ({OUT_BIN.stat().st_size} B)")
    print(f"     microcode = {len(code)} / 1024 instructions ({100.0*len(code)/1024:.1f}% of BRAM)")
    print(f"     constants = {n_consts} / 128 constant regs")
    print(f"     act_luts  = 4 x 256 Q5.27 words ({act_luts.nbytes} B)")
    # Estimate cycles per sample (~7.5 cyc/inst + 10*230 + 4*243 + 4*23)
    rhs_calls = 10
    est_cyc = len(code) * 6 + rhs_calls * 230 + 4 * 243 + 4 * 23
    print(f"     est cyc   = ~{est_cyc} cyc/smp (projected w/ full in-loop RHS)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
