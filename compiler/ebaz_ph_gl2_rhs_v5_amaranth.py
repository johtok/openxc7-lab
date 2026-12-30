#!/usr/bin/env python3
"""EBAZ4205 PortHamiltonianLoudspeakerV4 Zero-Bubble Parallel Coprocessor v5 (0xEBA200DF):
  - 6-lane pipelined Q5.27 GL2 Implicit Chord Solver (cmd=0, 1, 2)
  - cmd=6 (FULL_RHS_PAR) runs ALL FOUR nonlinear units CONCURRENTLY:
      * LUT1D (22x256 INT16 linear-interp)     — 90 cyc  (hidden!)
      * LUT2D (4x64x64 INT16 bilinear-interp)  — 34 cyc  (hidden!)
      * MLP0  (8-lane zero-bubble streaming)   — ~235 cyc (3.0x faster than v4's 708 cyc!)
      * MLP1  (4-lane zero-bubble streaming)   — ~130 cyc (hidden!)
  - Dual-read-port 512-pt exact-grid 16/512 [-8,+8] Q5.10 SiLU LUT + linear tail (zero bubbles!)
  - Back-to-back neuron streaming inside each layer (only drains at the 3 layer boundaries!)
  - Target: ~44/80 DSP48E1 (<=48 P&R sweet spot), FULL_RHS_PAR ~235 cyc (4.7 us @ 50 MHz = 212 kHz!),
            FULL 10xRHS+GL2 ~66 us/smp = ~15 kHz RT @ 50 MHz (~10 kHz RT even @ 33.33 MHz!)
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


def emit_ph_gl2_rhs_v5_rtlil(mod_name: str, out_path: Path) -> dict[str, int]:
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

    m0_lanes = 8
    m0_w_depth = 256
    m0_b_depth = 80
    m1_lanes = 4
    m1_w_depth = 128
    m1_b_depth = 48

    class EBAZPhGL2RhsV5(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.cmd = Signal(3)
            self.h_half = Signal(signed(32))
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
            self.l1_we = Signal()
            self.l1_addr = Signal(range(lut1d_depth))
            self.l1_data = Signal(signed(16))
            self.l2_we = Signal()
            self.l2_addr = Signal(range(lut2d_depth))
            self.l2_data = Signal(signed(16))
            self.sl_we = Signal()
            self.sl_addr = Signal(range(silu_depth))
            self.sl_data = Signal(signed(16))
            self.m0w_we = Signal()
            self.m0w_lane = Signal(3)
            self.m0w_addr = Signal(range(m0_w_depth))
            self.m0w_data = Signal(signed(16))
            self.m0b_we = Signal()
            self.m0b_addr = Signal(range(m0_b_depth))
            self.m0b_data = Signal(signed(16))
            self.m1w_we = Signal()
            self.m1w_lane = Signal(2)
            self.m1w_addr = Signal(range(m1_w_depth))
            self.m1w_data = Signal(signed(16))
            self.m1b_we = Signal()
            self.m1b_addr = Signal(range(m1_b_depth))
            self.m1b_data = Signal(signed(16))
            self.q_pos = Signal(24)
            self.px_pos = Signal(22)
            self.py_pos = Signal(22)
            self.mlp_in_we = Signal()
            self.mlp_in_addr = Signal(2)
            self.mlp_in_data = Signal(signed(16))
            self.mlp_sh0 = Signal(5)
            self.mlp_sh1 = Signal(5)
            self.mlp_sh2 = Signal(5)
            self.out_sel = Signal(2)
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

            # ---- Dual-read SiLU LUTs (v0 & v1 in 1 cycle, zero bubbles!) ----
            sl_rp = {}
            for tag in ("m0", "m1"):
                m.submodules[f"sl_{tag}a"] = ma = memory.Memory(shape=signed(16), depth=silu_depth, init=[])
                m.submodules[f"sl_{tag}b"] = mb = memory.Memory(shape=signed(16), depth=silu_depth, init=[])
                wpa = ma.write_port(domain="sync"); wpb = mb.write_port(domain="sync")
                m.d.comb += [
                    wpa.en.eq(self.sl_we), wpa.addr.eq(self.sl_addr), wpa.data.eq(self.sl_data),
                    wpb.en.eq(self.sl_we), wpb.addr.eq(self.sl_addr), wpb.data.eq(self.sl_data),
                ]
                sl_rp[tag] = (ma.read_port(domain="sync"), mb.read_port(domain="sync"))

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

            m.d.comb += [self.z_rdata.eq(z_arr[self.z_raddr]), self.k_rdata.eq(k_arr[self.k_raddr])]
            with m.Switch(self.out_sel):
                with m.Case(0): m.d.comb += self.out_rdata.eq(l1_out[self.out_raddr])
                with m.Case(1): m.d.comb += self.out_rdata.eq(l2_out[self.out_raddr[:2]])
                with m.Case(2): m.d.comb += self.out_rdata.eq(m0_out[self.out_raddr[:4]])
                with m.Case(3): m.d.comb += self.out_rdata.eq(m1_out[self.out_raddr[:3]])

            def clip_s32(val):
                out = Signal(signed(32))
                with m.If(val > 0x7FFFFFFF): m.d.comb += out.eq(0x7FFFFFFF)
                with m.Elif(val < -0x80000000): m.d.comb += out.eq(-0x80000000)
                with m.Else(): m.d.comb += out.eq(val[:32])
                return out

            def clip_s16(val):
                out = Signal(signed(16))
                with m.If(val > 32767): m.d.comb += out.eq(32767)
                with m.Elif(val < -32768): m.d.comb += out.eq(-32768)
                with m.Else(): m.d.comb += out.eq(val[:16])
                return out

            # ================================================================
            # 1. GL2 CHORD / STEP / INIT_K ENGINE (6 parallel lanes)
            # ================================================================
            acc = [Signal(signed(64), name=f"acc{l}") for l in range(n_lanes)]
            m_r = [Signal(signed(32), name=f"mr{l}") for l in range(n_lanes)]
            prod_r = [Signal(signed(64), name=f"pr{l}") for l in range(n_lanes)]
            r_r = Signal(signed(32))
            g = Signal(range(n_grp + 1)); j = Signal(range(n_dim + 1))
            rd_v1 = Signal(); rd_v2 = Signal(); rd_v3 = Signal(); rd_v4 = Signal()
            last_d1 = Signal(); last_d2 = Signal(); last_d3 = Signal(); last_d4 = Signal()
            flush_p = Signal()

            m_addr_cur = Signal(range(m_per_lane))
            m.d.comb += m_addr_cur.eq(g * n_dim + j)
            for l in range(n_lanes):
                m.d.comb += m_rps[l].addr.eq(m_addr_cur)
                m.d.sync += [m_r[l].eq(m_rps[l].data), prod_r[l].eq(m_r[l] * r_r)]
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

            par_go = Signal()
            l1_done = Signal(); l2_done = Signal(); m0_done = Signal(); m1_done = Signal()
            m.d.comb += par_go.eq(0)

            # ================================================================
            # 2. CONCURRENT LUT1D ENGINE (22 x 256 linear-interp, 90 cyc)
            # ================================================================
            q_i = self.q_pos[16:24]; q_f = self.q_pos[0:16]
            l1_ch = Signal(range(n_lut1d)); l1_sub = Signal(2)
            l1_v0 = Signal(signed(16)); l1_v1 = Signal(signed(16))
            l1_prod = Signal(signed(35))
            m.d.comb += [l1_rp.addr.eq((l1_ch << 8) | q_i), l1_prod.eq((l1_v1 - l1_v0) * q_f)]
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
            # 3. CONCURRENT LUT2D ENGINE (4 x 64 x 64 bilinear-interp, 34 cyc)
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
            # ZERO-BUBBLE STREAMING N-LANE MLP WITH DUAL-READ SiLU!
            #   Streams 1 weight-group per cycle continuously across all neurons
            #   in a layer! Only drains at the 3 layer boundaries.
            #   Pipeline:
            #     S0 (issue): drive wp_r, bp_r, iv[l]
            #     S1 (d1):    wr <= w_mem, vr <= iv, br <= b_mem
            #     S2 (d2):    vd <= vr, wr_d <= wr? No: pr <= wr * vd (vd is 1 cyc behind vr -> align!)
            #     S3 (d3):    acc_next = (first_d3 ? 0 : mac) + sum(pr); mac <= acc_next
            #                 if last_d3: drive pre = (acc_next >> sh) + b_d3 -> dual-read SiLU (sl_a/sl_b)!
            #     S4 (d4):    sv0 <= sl_a.data, sv1 <= sl_b.data, pre_d4 <= pre
            #     S5 (d5):    write s_val -> act0/act1/out_arr!
            # ================================================================
            def build_mlp_zb(tag, n_l, w_depth, b_depth, dims, w_we, w_lane, w_addr, w_data,
                             b_we, b_addr, b_data, sl_rps, out_arr, done_sig):
                sl_a, sl_b = sl_rps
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
                ig = Signal(3, name=f"{tag}_ig")
                in_grp = Signal(3, name=f"{tag}_ing")
                odim = Signal(6, name=f"{tag}_od")
                sh_c = Signal(5, name=f"{tag}_sh")
                wp_r = Signal(range(w_depth + 1), name=f"{tag}_wpr")
                bp_r = Signal(range(b_depth + 1), name=f"{tag}_bpr")
                drain_cnt = Signal(3, name=f"{tag}_drn")

                # Pipeline metadata (S0 -> S1 -> S2 -> S3 -> S4 -> S5)
                v0 = Signal(); v1 = Signal(); v2 = Signal(); v3 = Signal()
                f0 = Signal(); f1 = Signal(); f2 = Signal(); f3 = Signal()  # first_ig
                e0 = Signal(); e1 = Signal(); e2 = Signal(); e3 = Signal()  # last_ig
                oi1 = Signal(6); oi2 = Signal(6); oi3 = Signal(6)
                oi4 = Signal(6); oi5 = Signal(6)
                av4 = Signal(); av5 = Signal()
                m.d.comb += [v0.eq(0), f0.eq(0), e0.eq(0)]
                m.d.sync += [
                    v1.eq(v0), v2.eq(v1), v3.eq(v2),
                    f1.eq(f0), f2.eq(f1), f3.eq(f2),
                    e1.eq(e0), e2.eq(e1), e3.eq(e2),
                    oi1.eq(oi), oi2.eq(oi1), oi3.eq(oi2),
                    oi4.eq(oi3), oi5.eq(oi4),
                    av4.eq(v3 & e3), av5.eq(av4),
                ]

                # Aligned weight, input, bias pipeline
                pr = [Signal(signed(32), name=f"{tag}_pr{l}") for l in range(n_l)]
                wr = [Signal(signed(16), name=f"{tag}_wr{l}") for l in range(n_l)]
                vr = [Signal(signed(16), name=f"{tag}_vr{l}") for l in range(n_l)]
                vd = [Signal(signed(16), name=f"{tag}_vd{l}") for l in range(n_l)]
                for l in range(n_l):
                    iv = Signal(signed(16))
                    idx = (ig * n_l) + l
                    with m.If(ly == 0): m.d.comb += iv.eq(mlp_in[l] if l < 4 else 0)
                    with m.Elif(ly == 1): m.d.comb += iv.eq(act0[idx[:5]])
                    with m.Else(): m.d.comb += iv.eq(act1[idx[:5]])
                    m.d.comb += w_rps[l].addr.eq(wp_r)
                    m.d.sync += [wr[l].eq(w_rps[l].data), vr[l].eq(iv), vd[l].eq(vr[l]), pr[l].eq(wr[l] * vd[l])]

                b1 = Signal(signed(16)); b2 = Signal(signed(16)); b3 = Signal(signed(16))
                m.d.comb += b_rp.addr.eq(bp_r)
                m.d.sync += [b1.eq(b_rp.data), b2.eq(b1), b3.eq(b2)]

                # S3: accumulate and form pre-activation immediately on last_ig!
                psum = Signal(signed(36))
                m.d.comb += psum.eq(sum(pr))
                mac = Signal(signed(40), name=f"{tag}_mac")
                acc_next = Signal(signed(40))
                with m.If(f3): m.d.comb += acc_next.eq(psum)
                with m.Else(): m.d.comb += acc_next.eq(mac + psum)
                with m.If(v3): m.d.sync += mac.eq(acc_next)

                pre3 = Signal(signed(40))
                m.d.comb += pre3.eq((acc_next >> sh_c) + b2)
                u3 = Signal(signed(40))
                m.d.comb += u3.eq(pre3 + 8192)
                s_idx3 = Signal(9); s_fr3 = Signal(16)
                with m.If(u3 <= 0): m.d.comb += [s_idx3.eq(0), s_fr3.eq(0)]
                with m.Elif(u3 >= (511 << 5)): m.d.comb += [s_idx3.eq(511), s_fr3.eq(0)]
                with m.Else(): m.d.comb += [s_idx3.eq(u3[5:14]), s_fr3.eq(u3[0:5] << 11)]
                m.d.comb += [
                    sl_a.addr.eq(s_idx3),
                    sl_b.addr.eq(s_idx3 + (s_idx3 < 511)),
                ]

                # S4: latch dual SiLU entries + pre-act + frac
                sv0 = Signal(signed(16)); sv1 = Signal(signed(16))
                pre4 = Signal(signed(40)); fr4 = Signal(16)
                m.d.sync += [sv0.eq(sl_a.data), sv1.eq(sl_b.data), pre4.eq(pre3), fr4.eq(s_fr3)]

                # Wait: BRAM sync read has 1-cycle latency from sl_a.addr (driven in S3) to sl_a.data (sampled in S4 edge!)
                # At edge S3->S4: sl_a.addr was s_idx3, so sl_a.data becomes valid DURING S4, latched into sv0 at edge S4->S5!
                # So in S5 (av5==1), sv0, sv1, pre4, fr4 are ALL valid and written to act0/act1/out_arr!
                # Wait: pre4 and fr4 need ONE extra delay to match sv0/sv1!
                pre5 = Signal(signed(40)); fr5 = Signal(16)
                m.d.sync += [pre5.eq(pre4), fr5.eq(fr4)]
                s_prod = Signal(signed(35))
                m.d.comb += s_prod.eq((sv1 - sv0) * fr5)
                s_val = Signal(signed(16))
                with m.If(pre5 <= -8192): m.d.comb += s_val.eq(0)
                with m.Elif(pre5 >= 8192): m.d.comb += s_val.eq(clip_s16(pre5))
                with m.Else(): m.d.comb += s_val.eq(clip_s16(sv0 + ((s_prod + 0x8000) >> 16)))

                with m.If(av5):
                    with m.If(ly == 0): m.d.sync += act0[oi5[:5]].eq(s_val)
                    with m.Elif(ly == 1): m.d.sync += act1[oi5[:5]].eq(s_val)
                    with m.Else(): m.d.sync += out_arr[oi5[:4]].eq(clip_s16(pre5))

                with m.FSM(name=f"{tag}_fsm"):
                    with m.State("IDLE"):
                        m.d.sync += done_sig.eq(1)
                        with m.If(par_go):
                            m.d.sync += [
                                done_sig.eq(0), ly.eq(0), oi.eq(0), ig.eq(0),
                                in_grp.eq(1), odim.eq(dims[0][1]), sh_c.eq(self.mlp_sh0),
                                wp_r.eq(0), bp_r.eq(0), mac.eq(0), drain_cnt.eq(0),
                                v1.eq(0), v2.eq(0), v3.eq(0), av4.eq(0), av5.eq(0),
                            ]
                            m.next = "STREAM"
                    with m.State("STREAM"):
                        m.d.comb += [v0.eq(1), f0.eq(ig == 0), e0.eq(ig == in_grp - 1)]
                        m.d.sync += wp_r.eq(wp_r + 1)
                        with m.If(ig == in_grp - 1):
                            m.d.sync += [ig.eq(0), bp_r.eq(bp_r + 1)]
                            with m.If(oi == odim - 1):
                                m.d.sync += [oi.eq(0), drain_cnt.eq(0)]
                                m.next = "DRAIN"
                            with m.Else():
                                m.d.sync += oi.eq(oi + 1)
                        with m.Else():
                            m.d.sync += ig.eq(ig + 1)
                    with m.State("DRAIN"):
                        # Drain 6 pipeline cycles so the last neuron's av5 write completes before next layer!
                        with m.If(drain_cnt == 5):
                            with m.If(ly == 2):
                                m.d.sync += done_sig.eq(1)
                                m.next = "IDLE"
                            with m.Elif(ly == 0):
                                m.d.sync += [ly.eq(1), sh_c.eq(self.mlp_sh1), in_grp.eq(4), odim.eq(dims[1][1])]
                                m.next = "STREAM"
                            with m.Else():
                                m.d.sync += [ly.eq(2), sh_c.eq(self.mlp_sh2), in_grp.eq(4), odim.eq(dims[2][1])]
                                m.next = "STREAM"
                        with m.Else():
                            m.d.sync += drain_cnt.eq(drain_cnt + 1)

            build_mlp_zb("m0", m0_lanes, m0_w_depth, m0_b_depth, [(4, 32), (32, 32), (32, 12)],
                         self.m0w_we, self.m0w_lane, self.m0w_addr, self.m0w_data,
                         self.m0b_we, self.m0b_addr, self.m0b_data, sl_rp["m0"], m0_out, m0_done)
            build_mlp_zb("m1", m1_lanes, m1_w_depth, m1_b_depth, [(4, 16), (16, 16), (16, 6)],
                         self.m1w_we, self.m1w_lane, self.m1w_addr, self.m1w_data,
                         self.m1b_we, self.m1b_addr, self.m1b_data, sl_rp["m1"], m1_out, m1_done)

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
                        with m.If(self.cmd == 0): m.next = "CHORD"
                        with m.Elif(self.cmd == 1): m.next = "STEP"
                        with m.Elif(self.cmd == 2): m.next = "INIT_K"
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
                    with m.If(last_d3): m.next = "DONE"
                with m.State("INIT_K"):
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        m.d.sync += [k_arr[j_d2].eq(r_r), k_arr[j_d2 + n_state].eq(r_r)]
                    with m.If(last_d3): m.next = "DONE"
                with m.State("PAR_WAIT"):
                    with m.If(l1_done & l2_done & m0_done & m1_done):
                        m.next = "DONE"
                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"

            return m

    dut = EBAZPhGL2RhsV5()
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
    ap.add_argument("--name", default="ebaz_ph_gl2_rhs_v5_core")
    ap.add_argument("--out", default="/tmp/ebaz_ph_gl2_rhs_v5_core.il")
    args = ap.parse_args()
    info = emit_ph_gl2_rhs_v5_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
