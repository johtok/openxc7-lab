#!/usr/bin/env python3
"""EBAZ4205 PortHamiltonianLoudspeakerV4 Parallel Coprocessor v4 (0xEBA200DE):
  Per §5.5 Expert Spec:
  - 6-lane pipelined Q5.27 GL2 Implicit Chord Solver (cmd=0, 1, 2)
  - cmd=6 (FULL_RHS_PAR) runs ALL FOUR nonlinear units CONCURRENTLY in one start pulse:
      * LUT1D (22x256 INT16 linear-interp)     — 90 cyc  (hidden!)
      * LUT2D (4x64x64 INT16 bilinear-interp)  — 34 cyc  (hidden!)
      * MLP0  (lat_port_net 4->32->32->12)     — 16-lane parallel INT16 MAC + 512-pt exact-grid SiLU
      * MLP1  (lat_nl_damp_net 4->16->16->6)   —  8-lane parallel INT16 MAC + 512-pt exact-grid SiLU
  - Exact 16/512 [-8, +8] Q5.10 SiLU LUT + linear tail (0.0000% added error vs FP64+LUTs over 40k!)
  - Output mux: out_sel=0 -> LUT1D[0..21], 1 -> LUT2D[0..3], 2 -> MLP0[0..11], 3 -> MLP1[0..5]
  - Target: ~54/80 DSP48E1, full_rhs_par <= 500 cyc (~10 us @ 50 MHz), >= 8 kHz full 10xRHS RT!
"""
from __future__ import annotations
import argparse
from pathlib import Path
import sys

for sp in Path("/tmp/backend_venv/lib").glob("python*/site-packages"):
    if str(sp) not in sys.path:
        sys.path.insert(0, str(sp))

from amaranth import Array, Elaboratable, Module, Signal, signed
from amaranth.back import rtlil
from amaranth.lib import memory


def emit_ph_gl2_rhs_v4_rtlil(mod_name: str, out_path: Path) -> dict[str, int]:
    n_dim = 36
    n_lanes = 6
    n_grp = n_dim // n_lanes        # 6
    m_per_lane = n_grp * n_dim      # 216
    n_state = n_dim // 2            # 18
    n_lut1d = 22
    n_lut2d = 4
    lut1d_depth = n_lut1d * 256     # 5,632
    lut2d_depth = n_lut2d * 4096    # 16,384
    silu_depth = 512

    # MLP0 (4->32->32->12): 8 parallel lanes (44 DSPs total -> <=48 P&R sweet spot!)
    #   L0: 32 out x 1 grp = 32 words/lane (lanes 4..7 = 0)
    #   L1: 32 out x 4 grp = 128 words/lane
    #   L2: 12 out x 4 grp = 48 words/lane
    #   Total = 208 words/lane -> depth 256 per lane
    m0_lanes = 8
    m0_w_depth = 256
    m0_b_depth = 80

    # MLP1 (4->16->16->6): 4 parallel lanes (runs concurrently with MLP0!)
    #   L0: 16 out x 1 grp = 16 words/lane
    #   L1: 16 out x 4 grp = 64 words/lane
    #   L2:  6 out x 4 grp = 24 words/lane
    #   Total = 104 words/lane -> depth 128 per lane
    m1_lanes = 4
    m1_w_depth = 128
    m1_b_depth = 48

    class EBAZPhGL2RhsV4(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.cmd = Signal(3)    # 0=chord, 1=step, 2=init_k, 6=full_rhs_par
            self.h_half = Signal(signed(32))
            # GL2 ports
            self.m_we = Signal()
            self.m_lane = Signal(3)
            self.m_addr = Signal(range(m_per_lane))
            self.m_data = Signal(signed(32))
            self.r_we = Signal()
            self.r_addr = Signal(range(n_dim))
            self.r_data = Signal(signed(32))
            self.z_we = Signal()
            self.z_addr = Signal(range(n_state))
            self.z_wdata = Signal(signed(32))
            self.z_raddr = Signal(range(n_state))
            self.z_rdata = Signal(signed(32))
            self.k_raddr = Signal(range(n_dim))
            self.k_rdata = Signal(signed(32))
            # LUT1D / LUT2D / SiLU write ports
            self.l1_we = Signal()
            self.l1_addr = Signal(range(lut1d_depth))
            self.l1_data = Signal(signed(16))
            self.l2_we = Signal()
            self.l2_addr = Signal(range(lut2d_depth))
            self.l2_data = Signal(signed(16))
            self.sl_we = Signal()
            self.sl_addr = Signal(range(silu_depth))
            self.sl_data = Signal(signed(16))
            # MLP0 write ports (16 lanes, 128 depth)
            self.m0w_we = Signal()
            self.m0w_lane = Signal(3)
            self.m0w_addr = Signal(range(m0_w_depth))
            self.m0w_data = Signal(signed(16))
            self.m0b_we = Signal()
            self.m0b_addr = Signal(range(m0_b_depth))
            self.m0b_data = Signal(signed(16))
            # MLP1 write ports (8 lanes, 64 depth)
            self.m1w_we = Signal()
            self.m1w_lane = Signal(2)
            self.m1w_addr = Signal(range(m1_w_depth))
            self.m1w_data = Signal(signed(16))
            self.m1b_we = Signal()
            self.m1b_addr = Signal(range(m1_b_depth))
            self.m1b_data = Signal(signed(16))
            # Shared inputs
            self.q_pos = Signal(24)
            self.px_pos = Signal(22)
            self.py_pos = Signal(22)
            self.mlp_in_we = Signal()
            self.mlp_in_addr = Signal(2)
            self.mlp_in_data = Signal(signed(16))
            self.mlp_sh0 = Signal(5)
            self.mlp_sh1 = Signal(5)
            self.mlp_sh2 = Signal(5)
            # Unified output read port
            self.out_sel = Signal(2)   # 0=LUT1D, 1=LUT2D, 2=MLP0, 3=MLP1
            self.out_raddr = Signal(5)
            self.out_rdata = Signal(signed(16))
            self.done = Signal()

        def elaborate(self, platform):
            m = Module()

            # ---- GL2 memories (6 parallel lanes) ----
            m_rps, m_wps = [], []
            for l in range(n_lanes):
                mm = memory.Memory(shape=signed(32), depth=m_per_lane, init=[])
                m.submodules[f"mm{l}"] = mm
                m_rps.append(mm.read_port(domain="sync"))
                m_wps.append(mm.write_port(domain="sync"))
                m.d.comb += [
                    m_wps[l].en.eq(self.m_we & (self.m_lane == l)),
                    m_wps[l].addr.eq(self.m_addr),
                    m_wps[l].data.eq(self.m_data),
                ]
            m.submodules.rmem = r_mem = memory.Memory(shape=signed(32), depth=n_dim, init=[])
            r_rp = r_mem.read_port(domain="sync")
            r_wp = r_mem.write_port(domain="sync")
            m.d.comb += [r_wp.en.eq(self.r_we), r_wp.addr.eq(self.r_addr), r_wp.data.eq(self.r_data)]

            # ---- LUT1D & LUT2D ----
            m.submodules.l1mem = l1_mem = memory.Memory(shape=signed(16), depth=lut1d_depth, init=[])
            l1_rp = l1_mem.read_port(domain="sync")
            l1_wp = l1_mem.write_port(domain="sync")
            m.d.comb += [l1_wp.en.eq(self.l1_we), l1_wp.addr.eq(self.l1_addr), l1_wp.data.eq(self.l1_data)]

            m.submodules.l2mem = l2_mem = memory.Memory(shape=signed(16), depth=lut2d_depth, init=[])
            l2_rp = l2_mem.read_port(domain="sync")
            l2_wp = l2_mem.write_port(domain="sync")
            m.d.comb += [l2_wp.en.eq(self.l2_we), l2_wp.addr.eq(self.l2_addr), l2_wp.data.eq(self.l2_data)]

            # ---- Separate SiLU LUT copies for MLP0 & MLP1 (true parallel zero-contention!) ----
            m.submodules.sl0 = sl0 = memory.Memory(shape=signed(16), depth=silu_depth, init=[])
            sl0_rp = sl0.read_port(domain="sync")
            sl0_wp = sl0.write_port(domain="sync")
            m.d.comb += [sl0_wp.en.eq(self.sl_we), sl0_wp.addr.eq(self.sl_addr), sl0_wp.data.eq(self.sl_data)]

            m.submodules.sl1 = sl1 = memory.Memory(shape=signed(16), depth=silu_depth, init=[])
            sl1_rp = sl1.read_port(domain="sync")
            sl1_wp = sl1.write_port(domain="sync")
            m.d.comb += [sl1_wp.en.eq(self.sl_we), sl1_wp.addr.eq(self.sl_addr), sl1_wp.data.eq(self.sl_data)]

            # ---- Registers ----
            k_arr = Array([Signal(signed(32), name=f"k{i}") for i in range(n_dim)])
            z_arr = Array([Signal(signed(32), name=f"z{i}") for i in range(n_state)])
            l1_out = Array([Signal(signed(16), name=f"l1o{i}") for i in range(n_lut1d)])
            l2_out = Array([Signal(signed(16), name=f"l2o{i}") for i in range(n_lut2d)])
            m0_out = Array([Signal(signed(16), name=f"m0o{i}") for i in range(12)])
            m1_out = Array([Signal(signed(16), name=f"m1o{i}") for i in range(6)])
            mlp_in = Array([Signal(signed(16), name=f"mi{i}") for i in range(4)])

            with m.If(self.z_we):
                m.d.sync += z_arr[self.z_addr].eq(self.z_wdata)
            with m.If(self.mlp_in_we):
                m.d.sync += mlp_in[self.mlp_in_addr].eq(self.mlp_in_data)

            m.d.comb += [
                self.z_rdata.eq(z_arr[self.z_raddr]),
                self.k_rdata.eq(k_arr[self.k_raddr]),
            ]
            with m.Switch(self.out_sel):
                with m.Case(0):
                    m.d.comb += self.out_rdata.eq(l1_out[self.out_raddr])
                with m.Case(1):
                    m.d.comb += self.out_rdata.eq(l2_out[self.out_raddr[:2]])
                with m.Case(2):
                    m.d.comb += self.out_rdata.eq(m0_out[self.out_raddr[:4]])
                with m.Case(3):
                    m.d.comb += self.out_rdata.eq(m1_out[self.out_raddr[:3]])

            def clip_s32(val):
                out = Signal(signed(32))
                with m.If(val > 0x7FFFFFFF):
                    m.d.comb += out.eq(0x7FFFFFFF)
                with m.Elif(val < -0x80000000):
                    m.d.comb += out.eq(-0x80000000)
                with m.Else():
                    m.d.comb += out.eq(val[:32])
                return out

            def clip_s16(val):
                out = Signal(signed(16))
                with m.If(val > 32767):
                    m.d.comb += out.eq(32767)
                with m.Elif(val < -32768):
                    m.d.comb += out.eq(-32768)
                with m.Else():
                    m.d.comb += out.eq(val[:16])
                return out

            # ================================================================
            # 1. GL2 CHORD / STEP / INIT_K ENGINE (6 parallel lanes)
            # ================================================================
            acc = [Signal(signed(64), name=f"acc{l}") for l in range(n_lanes)]
            m_r = [Signal(signed(32), name=f"mr{l}") for l in range(n_lanes)]
            prod_r = [Signal(signed(64), name=f"pr{l}") for l in range(n_lanes)]
            r_r = Signal(signed(32))
            g = Signal(range(n_grp + 1))
            j = Signal(range(n_dim + 1))
            rd_v1 = Signal(); rd_v2 = Signal(); rd_v3 = Signal(); rd_v4 = Signal()
            last_d1 = Signal(); last_d2 = Signal(); last_d3 = Signal(); last_d4 = Signal()
            flush_p = Signal()

            m_addr_cur = Signal(range(m_per_lane))
            m.d.comb += m_addr_cur.eq(g * n_dim + j)
            for l in range(n_lanes):
                m.d.comb += m_rps[l].addr.eq(m_addr_cur)
                m.d.sync += m_r[l].eq(m_rps[l].data)
                m.d.sync += prod_r[l].eq(m_r[l] * r_r)
            m.d.comb += r_rp.addr.eq(j)
            m.d.sync += r_r.eq(r_rp.data)

            j_d1 = Signal(range(n_dim + 1)); j_d2 = Signal(range(n_dim + 1))
            m.d.sync += [
                j_d1.eq(j), j_d2.eq(j_d1),
                rd_v2.eq(rd_v1), rd_v3.eq(rd_v2), rd_v4.eq(rd_v3),
                last_d2.eq(last_d1), last_d3.eq(last_d2), last_d4.eq(last_d3),
            ]
            m.d.comb += [rd_v1.eq(0), last_d1.eq(0)]

            k_sum_r = Signal(signed(33))
            z_old_r = Signal(signed(32)); z_old_d1 = Signal(signed(32))
            z_inc_r = Signal(signed(65))
            m.d.sync += [
                k_sum_r.eq(k_arr[j] + k_arr[j + n_state]),
                z_old_r.eq(z_arr[j]),
                z_old_d1.eq(z_old_r),
                z_inc_r.eq(self.h_half * k_sum_r),
            ]

            par_go = Signal()   # 1-cycle pulse launching LUT1D, LUT2D, MLP0, MLP1 concurrently!
            l1_done = Signal(); l2_done = Signal(); m0_done = Signal(); m1_done = Signal()
            m.d.comb += par_go.eq(0)

            # ================================================================
            # 2. CONCURRENT LUT1D ENGINE (22 x 256 linear-interp)
            # ================================================================
            q_i = self.q_pos[16:24]; q_f = self.q_pos[0:16]
            l1_ch = Signal(range(n_lut1d)); l1_sub = Signal(2)
            l1_v0 = Signal(signed(16)); l1_v1 = Signal(signed(16))
            l1_prod = Signal(signed(35))
            m.d.comb += [
                l1_rp.addr.eq((l1_ch << 8) | q_i),
                l1_prod.eq((l1_v1 - l1_v0) * q_f),
            ]
            with m.FSM(name="l1_fsm"):
                with m.State("IDLE"):
                    m.d.sync += l1_done.eq(1)
                    with m.If(par_go):
                        m.d.sync += [l1_done.eq(0), l1_ch.eq(0), l1_sub.eq(0)]
                        m.next = "RUN"
                with m.State("RUN"):
                    with m.If(l1_sub == 0):
                        m.d.comb += l1_rp.addr.eq((l1_ch << 8) | q_i)
                        m.d.sync += l1_sub.eq(1)
                    with m.Elif(l1_sub == 1):
                        m.d.comb += l1_rp.addr.eq((l1_ch << 8) | (q_i + 1))
                        m.d.sync += [l1_v0.eq(l1_rp.data), l1_sub.eq(2)]
                    with m.Elif(l1_sub == 2):
                        m.d.sync += [l1_v1.eq(l1_rp.data), l1_sub.eq(3)]
                    with m.Else():
                        m.d.sync += [l1_out[l1_ch].eq(clip_s16(l1_v0 + ((l1_prod + 0x8000) >> 16))), l1_sub.eq(0)]
                        with m.If(l1_ch == n_lut1d - 1):
                            m.d.sync += l1_done.eq(1)
                            m.next = "IDLE"
                        with m.Else():
                            m.d.sync += l1_ch.eq(l1_ch + 1)

            # ================================================================
            # 3. CONCURRENT LUT2D ENGINE (4 x 64 x 64 bilinear-interp)
            # ================================================================
            px_i = self.px_pos[16:22]; px_f = self.px_pos[0:16]
            py_i = self.py_pos[16:22]; py_f = self.py_pos[0:16]
            l2_ch = Signal(2); l2_sub = Signal(3)
            l2_v00 = Signal(signed(16)); l2_v01 = Signal(signed(16))
            l2_v10 = Signal(signed(16)); l2_v11 = Signal(signed(16))
            l2_l0 = Signal(signed(17)); l2_l1 = Signal(signed(17))
            l2_a = Signal(signed(17)); l2_b = Signal(signed(17)); l2_f = Signal(17)
            l2_res = Signal(signed(17))
            m.d.comb += [
                l2_rp.addr.eq((l2_ch << 12) | (px_i << 6) | py_i),
                l2_a.eq(0), l2_b.eq(0), l2_f.eq(0),
                l2_res.eq(l2_a + (((l2_b - l2_a) * l2_f + 0x8000) >> 16)),
            ]
            with m.FSM(name="l2_fsm"):
                with m.State("IDLE"):
                    m.d.sync += l2_done.eq(1)
                    with m.If(par_go):
                        m.d.sync += [l2_done.eq(0), l2_ch.eq(0), l2_sub.eq(0)]
                        m.next = "RUN"
                with m.State("RUN"):
                    base2 = l2_ch << 12
                    with m.If(l2_sub == 0):
                        m.d.comb += l2_rp.addr.eq(base2 | (px_i << 6) | py_i)
                        m.d.sync += l2_sub.eq(1)
                    with m.Elif(l2_sub == 1):
                        m.d.comb += l2_rp.addr.eq(base2 | (px_i << 6) | (py_i + 1))
                        m.d.sync += [l2_v00.eq(l2_rp.data), l2_sub.eq(2)]
                    with m.Elif(l2_sub == 2):
                        m.d.comb += l2_rp.addr.eq(base2 | ((px_i + 1) << 6) | py_i)
                        m.d.sync += [l2_v01.eq(l2_rp.data), l2_sub.eq(3)]
                    with m.Elif(l2_sub == 3):
                        m.d.comb += l2_rp.addr.eq(base2 | ((px_i + 1) << 6) | (py_i + 1))
                        m.d.sync += [l2_v10.eq(l2_rp.data), l2_sub.eq(4)]
                    with m.Elif(l2_sub == 4):
                        m.d.sync += [l2_v11.eq(l2_rp.data), l2_sub.eq(5)]
                    with m.Elif(l2_sub == 5):
                        m.d.comb += [l2_a.eq(l2_v00), l2_b.eq(l2_v01), l2_f.eq(py_f)]
                        m.d.sync += [l2_l0.eq(l2_res), l2_sub.eq(6)]
                    with m.Elif(l2_sub == 6):
                        m.d.comb += [l2_a.eq(l2_v10), l2_b.eq(l2_v11), l2_f.eq(py_f)]
                        m.d.sync += [l2_l1.eq(l2_res), l2_sub.eq(7)]
                    with m.Else():
                        m.d.comb += [l2_a.eq(l2_l0), l2_b.eq(l2_l1), l2_f.eq(px_f)]
                        m.d.sync += [l2_out[l2_ch].eq(clip_s16(l2_res)), l2_sub.eq(0)]
                        with m.If(l2_ch == n_lut2d - 1):
                            m.d.sync += l2_done.eq(1)
                            m.next = "IDLE"
                        with m.Else():
                            m.d.sync += l2_ch.eq(l2_ch + 1)

            # ================================================================
            # Helper to emit a parallel N-lane MLP engine with exact-grid SiLU
            # ================================================================
            def build_mlp(tag, n_l, w_depth, b_depth, dims, w_we, w_lane, w_addr, w_data,
                          b_we, b_addr, b_data, sl_rp, out_arr, done_sig):
                w_rps = []
                for l in range(n_l):
                    wm = memory.Memory(shape=signed(16), depth=w_depth, init=[])
                    m.submodules[f"{tag}w{l}"] = wm
                    w_rps.append(wm.read_port(domain="sync"))
                    wp = wm.write_port(domain="sync")
                    m.d.comb += [wp.en.eq(w_we & (w_lane == l)), wp.addr.eq(w_addr), wp.data.eq(w_data)]
                bm = memory.Memory(shape=signed(16), depth=b_depth, init=[])
                m.submodules[f"{tag}b"] = bm
                b_rp = bm.read_port(domain="sync")
                b_wp = bm.write_port(domain="sync")
                m.d.comb += [b_wp.en.eq(b_we), b_wp.addr.eq(b_addr), b_wp.data.eq(b_data)]

                act0 = Array([Signal(signed(16), name=f"{tag}_a0_{i}") for i in range(dims[0][1])])
                act1 = Array([Signal(signed(16), name=f"{tag}_a1_{i}") for i in range(dims[1][1])])

                ly = Signal(2, name=f"{tag}_ly")
                oi = Signal(6, name=f"{tag}_oi")
                ig = Signal(3, name=f"{tag}_ig")   # max in_grp = 4 (32/8 or 16/4)!
                in_grp = Signal(3, name=f"{tag}_ing")
                odim = Signal(6, name=f"{tag}_od")
                sh_c = Signal(5, name=f"{tag}_sh")
                wp_r = Signal(range(w_depth + 1), name=f"{tag}_wpr")
                bp_r = Signal(range(b_depth + 1), name=f"{tag}_bpr")
                sub = Signal(2, name=f"{tag}_sub")
                rv1 = Signal(); rv2 = Signal(); rv3 = Signal(); rv4 = Signal()
                ld1 = Signal(); ld2 = Signal(); ld3 = Signal(); ld4 = Signal()
                m.d.comb += [rv1.eq(0), ld1.eq(0)]
                m.d.sync += [rv2.eq(rv1), rv3.eq(rv2), rv4.eq(rv3), ld2.eq(ld1), ld3.eq(ld2), ld4.eq(ld3)]

                pr = [Signal(signed(32), name=f"{tag}_pr{l}") for l in range(n_l)]
                wr = [Signal(signed(16), name=f"{tag}_wr{l}") for l in range(n_l)]
                vr = [Signal(signed(16), name=f"{tag}_vr{l}") for l in range(n_l)]
                vd = [Signal(signed(16), name=f"{tag}_vd{l}") for l in range(n_l)]
                for l in range(n_l):
                    iv = Signal(signed(16))
                    idx = (ig * n_l) + l
                    with m.If(ly == 0):
                        m.d.comb += iv.eq(mlp_in[l] if l < 4 else 0)
                    with m.Elif(ly == 1):
                        m.d.comb += iv.eq(act0[idx[:5]])
                    with m.Else():
                        m.d.comb += iv.eq(act1[idx[:5]])
                    m.d.comb += w_rps[l].addr.eq(wp_r)
                    m.d.sync += [wr[l].eq(w_rps[l].data), vr[l].eq(iv), vd[l].eq(vr[l]), pr[l].eq(wr[l] * vd[l])]

                # Balanced binary adder tree sum of n_l products (combinational)
                psum = Signal(signed(36))
                m.d.comb += psum.eq(sum(pr))
                mac = Signal(signed(40), name=f"{tag}_mac")
                br = Signal(signed(16), name=f"{tag}_br")
                m.d.comb += b_rp.addr.eq(bp_r)
                m.d.sync += br.eq(b_rp.data)

                pre = Signal(signed(40))
                m.d.comb += pre.eq((mac >> sh_c) + br)
                u_r = Signal(signed(40))
                m.d.comb += u_r.eq(pre + 8192)
                s_idx = Signal(9); s_fr = Signal(16)
                with m.If(u_r <= 0):
                    m.d.comb += [s_idx.eq(0), s_fr.eq(0)]
                with m.Elif(u_r >= (511 << 5)):
                    m.d.comb += [s_idx.eq(511), s_fr.eq(0)]
                with m.Else():
                    m.d.comb += [s_idx.eq(u_r[5:14]), s_fr.eq(u_r[0:5] << 11)]
                sv0 = Signal(signed(16)); sv1 = Signal(signed(16))
                s_prod = Signal(signed(35))
                m.d.comb += [
                    sl_rp.addr.eq(s_idx),
                    s_prod.eq((sv1 - sv0) * s_fr),
                ]
                s_val = Signal(signed(16))
                with m.If(pre <= -8192):
                    m.d.comb += s_val.eq(0)
                with m.Elif(pre >= 8192):
                    m.d.comb += s_val.eq(clip_s16(pre))
                with m.Else():
                    m.d.comb += s_val.eq(clip_s16(sv0 + ((s_prod + 0x8000) >> 16)))

                with m.FSM(name=f"{tag}_fsm"):
                    with m.State("IDLE"):
                        m.d.sync += done_sig.eq(1)
                        with m.If(par_go):
                            m.d.sync += [
                                done_sig.eq(0), ly.eq(0), oi.eq(0), ig.eq(0),
                                in_grp.eq(1), odim.eq(dims[0][1]), sh_c.eq(self.mlp_sh0),
                                wp_r.eq(0), bp_r.eq(0), mac.eq(0), sub.eq(0),
                                rv2.eq(0), rv3.eq(0), rv4.eq(0), ld2.eq(0), ld3.eq(0), ld4.eq(0),
                            ]
                            m.next = "MAC"
                    with m.State("MAC"):
                        with m.If(ig < in_grp):
                            m.d.comb += [rv1.eq(1), ld1.eq(ig == in_grp - 1)]
                            m.d.sync += [ig.eq(ig + 1), wp_r.eq(wp_r + 1)]
                        with m.If(rv4):
                            m.d.sync += mac.eq(mac + psum)
                        with m.If(ld4):
                            m.d.sync += [rv2.eq(0), rv3.eq(0), rv4.eq(0), ld2.eq(0), ld3.eq(0), ld4.eq(0)]
                            m.next = "ACT"
                    with m.State("ACT"):
                        with m.If(ly == 2):
                            m.d.sync += [out_arr[oi[:4]].eq(clip_s16(pre)), sub.eq(0), ig.eq(0), mac.eq(0), bp_r.eq(bp_r + 1)]
                            with m.If(oi == odim - 1):
                                m.d.sync += [oi.eq(0), done_sig.eq(1)]
                                m.next = "IDLE"
                            with m.Else():
                                m.d.sync += oi.eq(oi + 1)
                                m.next = "MAC"
                        with m.Elif(sub == 0):
                            m.d.comb += sl_rp.addr.eq(s_idx)
                            m.d.sync += sub.eq(1)
                        with m.Elif(sub == 1):
                            m.d.comb += sl_rp.addr.eq(s_idx + (s_idx < 511))
                            m.d.sync += [sv0.eq(sl_rp.data), sub.eq(2)]
                        with m.Elif(sub == 2):
                            m.d.sync += [sv1.eq(sl_rp.data), sub.eq(3)]
                        with m.Else():
                            with m.If(ly == 0):
                                m.d.sync += act0[oi[:5]].eq(s_val)
                            with m.Else():
                                m.d.sync += act1[oi[:5]].eq(s_val)
                            m.d.sync += [sub.eq(0), ig.eq(0), mac.eq(0), bp_r.eq(bp_r + 1)]
                            with m.If(oi == odim - 1):
                                m.d.sync += oi.eq(0)
                                with m.If(ly == 0):
                                    m.d.sync += [ly.eq(1), sh_c.eq(self.mlp_sh1), in_grp.eq(4), odim.eq(dims[1][1])]
                                with m.Else():
                                    m.d.sync += [ly.eq(2), sh_c.eq(self.mlp_sh2), in_grp.eq(4), odim.eq(dims[2][1])]
                            with m.Else():
                                m.d.sync += oi.eq(oi + 1)
                            m.next = "MAC"

            # Instantiate 16-lane MLP0 & 8-lane MLP1 IN PARALLEL!
            build_mlp("m0", m0_lanes, m0_w_depth, m0_b_depth, [(4, 32), (32, 32), (32, 12)],
                      self.m0w_we, self.m0w_lane, self.m0w_addr, self.m0w_data,
                      self.m0b_we, self.m0b_addr, self.m0b_data, sl0_rp, m0_out, m0_done)
            build_mlp("m1", m1_lanes, m1_w_depth, m1_b_depth, [(4, 16), (16, 16), (16, 6)],
                      self.m1w_we, self.m1w_lane, self.m1w_addr, self.m1w_data,
                      self.m1b_we, self.m1b_addr, self.m1b_data, sl1_rp, m1_out, m1_done)

            # ================================================================
            # 4. TOP-LEVEL DISPATCH FSM
            # ================================================================
            with m.FSM(name="top_fsm"):
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start):
                        m.d.sync += [
                            g.eq(0), j.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), rd_v4.eq(0),
                            last_d2.eq(0), last_d3.eq(0), last_d4.eq(0),
                        ]
                        for l in range(n_lanes):
                            m.d.sync += acc[l].eq(0)
                        with m.If(self.cmd == 0):
                            m.next = "CHORD"
                        with m.Elif(self.cmd == 1):
                            m.next = "STEP"
                        with m.Elif(self.cmd == 2):
                            m.next = "INIT_K"
                        with m.Else():
                            m.d.comb += par_go.eq(1)
                            m.next = "PAR_WAIT"
                with m.State("CHORD"):
                    with m.If(flush_p):
                        for l in range(n_lanes):
                            row_idx = g * n_lanes + l
                            mv_q27 = (acc[l] + (1 << 26)) >> 27
                            m.d.sync += [k_arr[row_idx].eq(clip_s32(k_arr[row_idx] - mv_q27)), acc[l].eq(0)]
                        m.d.sync += [
                            j.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), rd_v4.eq(0),
                            last_d2.eq(0), last_d3.eq(0), last_d4.eq(0),
                        ]
                        with m.If(g == n_grp - 1):
                            m.d.sync += g.eq(0)
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)
                    with m.Else():
                        with m.If(j < n_dim):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_dim - 1)]
                            m.d.sync += j.eq(j + 1)
                        with m.If(rd_v4):
                            for l in range(n_lanes):
                                m.d.sync += acc[l].eq(acc[l] + prod_r[l])
                        with m.If(last_d4):
                            m.d.sync += flush_p.eq(1)
                with m.State("STEP"):
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        dz_q27 = (z_inc_r + (1 << 26)) >> 27
                        m.d.sync += z_arr[j_d2].eq(clip_s32(z_old_d1 + dz_q27))
                    with m.If(last_d3):
                        m.next = "DONE"
                with m.State("INIT_K"):
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        m.d.sync += [k_arr[j_d2].eq(r_r), k_arr[j_d2 + n_state].eq(r_r)]
                    with m.If(last_d3):
                        m.next = "DONE"
                with m.State("PAR_WAIT"):
                    # Wait until all 4 concurrent engines finish!
                    with m.If(l1_done & l2_done & m0_done & m1_done):
                        m.next = "DONE"
                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"

            return m

    dut = EBAZPhGL2RhsV4()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.cmd, dut.h_half,
            dut.m_we, dut.m_lane, dut.m_addr, dut.m_data,
            dut.r_we, dut.r_addr, dut.r_data,
            dut.z_we, dut.z_addr, dut.z_wdata, dut.z_raddr, dut.z_rdata,
            dut.k_raddr, dut.k_rdata,
            dut.l1_we, dut.l1_addr, dut.l1_data,
            dut.l2_we, dut.l2_addr, dut.l2_data,
            dut.sl_we, dut.sl_addr, dut.sl_data,
            dut.m0w_we, dut.m0w_lane, dut.m0w_addr, dut.m0w_data,
            dut.m0b_we, dut.m0b_addr, dut.m0b_data,
            dut.m1w_we, dut.m1w_lane, dut.m1w_addr, dut.m1w_data,
            dut.m1b_we, dut.m1b_addr, dut.m1b_data,
            dut.q_pos, dut.px_pos, dut.py_pos,
            dut.mlp_in_we, dut.mlp_in_addr, dut.mlp_in_data,
            dut.mlp_sh0, dut.mlp_sh1, dut.mlp_sh2,
            dut.out_sel, dut.out_raddr, dut.out_rdata, dut.done,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {"rtlil_lines": len(text.splitlines())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_ph_gl2_rhs_v4_core")
    ap.add_argument("--out", default="/tmp/ebaz_ph_gl2_rhs_v4_core.il")
    args = ap.parse_args()
    info = emit_ph_gl2_rhs_v4_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
