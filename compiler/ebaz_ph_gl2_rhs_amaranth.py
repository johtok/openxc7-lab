#!/usr/bin/env python3
"""EBAZ4205 PortHamiltonianLoudspeakerV4 Coprocessor (0xEBA200DB):
  6-lane pipelined Q5.27 GL2 Implicit Chord Solver + 1D/2D BRAM LUT Engine + Latent SiLU MLP Engine.

Commands (cmd[2:0]):
  cmd=0: CHORD  — K[0..35] <- K[0..35] - (M_inv_36 @ r[0..35])   (Q5.27, 64-bit Q10.54 accum, 6 lanes)
  cmd=1: STEP   — z[0..17] <- z[0..17] + (h_half * (K[0..17] + K[18..35])) >>> 27  (pipelined for 66+ MHz!)
  cmd=2: INIT_K — K[0..35] <- [r[0..17], r[0..17]]
  cmd=3: LUT1D  — Evaluate 22 channels of 256-pt linear-interp INT16 LUT at q_pos (Q8.16 -> 0..255.999)
                  Channels: 0=fk, 1=fc, 2=e0, 3=da0, 4=ee, 5=dae, 6..13=w[0..7], 14..21=dw[0..7]
  cmd=4: LUT2D  — Evaluate 4 tables of 64x64 bilinear-interp INT16 LUT at (px, py) (Q6.16 -> 0..63.999)
                  Tables: 0=bl, 1=rm, 2=r2, 3=r3
  cmd=5: MLP    — Evaluate latent SiLU MLP on 4-elem feat[0..3] (Q8.24 input or Q1.14 INT16):
                  cfg_mlp_sel=0: lat_port_net    (4 -> 32 -> 32 -> 12)
                  cfg_mlp_sel=1: lat_nl_damp_net (4 -> 16 -> 16 -> 6)
                  Uses 256-pt Q1.14 SiLU LUT (x in [-4, 4]) in BRAM.

All math is exact integer fixed-point for 0-LSB verification in iverilog and on live XC7Z010 silicon.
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


def emit_ph_gl2_rhs_rtlil(mod_name: str, out_path: Path) -> dict[str, int]:
    n_dim = 36
    n_lanes = 6
    n_grp = n_dim // n_lanes        # 6
    m_per_lane = n_grp * n_dim      # 216
    n_state = n_dim // 2            # 18
    n_lut1d = 22                    # fk, fc, e0, da0, ee, dae, w[8], dw[8]
    n_lut2d = 4                     # bl, rm, r2, r3
    lut1d_depth = n_lut1d * 256     # 5,632 INT16 -> 3 RAMB18E1!
    lut2d_depth = n_lut2d * 4096    # 16,384 INT16 -> 8 RAMB18E1! (Wait: 16K x 16b = 32 KB = 16 RAMB18E1)
    # MLP weights packed in one INT16 BRAM (lat_port=1536 + lat_damp=416 = 1952 words -> 2048 depth = 2 RAMB18E1!)
    mlp_w_depth = 2048
    # MLP biases: 32+32+12 + 16+16+6 = 114 words -> 128 depth
    mlp_b_depth = 128
    # SiLU LUT: 256 x 16b Q1.14
    silu_depth = 256

    class EBAZPhGL2Rhs(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.cmd = Signal(3)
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
            # LUT1D / LUT2D / MLP / SiLU write ports
            self.l1_we = Signal()
            self.l1_addr = Signal(range(lut1d_depth))
            self.l1_data = Signal(signed(16))
            self.l2_we = Signal()
            self.l2_addr = Signal(range(lut2d_depth))
            self.l2_data = Signal(signed(16))
            self.mw_we = Signal()
            self.mw_addr = Signal(range(mlp_w_depth))
            self.mw_data = Signal(signed(16))
            self.mb_we = Signal()
            self.mb_addr = Signal(range(mlp_b_depth))
            self.mb_data = Signal(signed(16))
            self.sl_we = Signal()
            self.sl_addr = Signal(range(silu_depth))
            self.sl_data = Signal(signed(16))
            # LUT / MLP input args
            self.q_pos = Signal(24)     # Q8.16 unsigned: integer [23:16] (0..254), frac [15:0]
            self.px_pos = Signal(22)    # Q6.16 unsigned: integer [21:16] (0..62),  frac [15:0]
            self.py_pos = Signal(22)    # Q6.16 unsigned: integer [21:16] (0..62),  frac [15:0]
            self.mlp_sel = Signal()     # 0=lat_port_net (4->32->32->12), 1=lat_nl_damp_net (4->16->16->6)
            self.mlp_in_we = Signal()
            self.mlp_in_addr = Signal(2)
            self.mlp_in_data = Signal(signed(16))
            # Layer shifts (right-shift for Q-format rescale after MAC)
            self.mlp_sh0 = Signal(5)
            self.mlp_sh1 = Signal(5)
            self.mlp_sh2 = Signal(5)
            # Unified output read port (0..21 for LUT1D, 0..3 for LUT2D, 0..11 for MLP)
            self.out_raddr = Signal(5)
            self.out_rdata = Signal(signed(16))
            self.done = Signal()

        def elaborate(self, platform):
            m = Module()

            # ---- Memories ----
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

            m.submodules.l1mem = l1_mem = memory.Memory(shape=signed(16), depth=lut1d_depth, init=[])
            l1_rp = l1_mem.read_port(domain="sync")
            l1_wp = l1_mem.write_port(domain="sync")
            m.d.comb += [l1_wp.en.eq(self.l1_we), l1_wp.addr.eq(self.l1_addr), l1_wp.data.eq(self.l1_data)]

            m.submodules.l2mem = l2_mem = memory.Memory(shape=signed(16), depth=lut2d_depth, init=[])
            l2_rp = l2_mem.read_port(domain="sync")
            l2_wp = l2_mem.write_port(domain="sync")
            m.d.comb += [l2_wp.en.eq(self.l2_we), l2_wp.addr.eq(self.l2_addr), l2_wp.data.eq(self.l2_data)]

            m.submodules.mwmem = mw_mem = memory.Memory(shape=signed(16), depth=mlp_w_depth, init=[])
            mw_rp = mw_mem.read_port(domain="sync")
            mw_wp = mw_mem.write_port(domain="sync")
            m.d.comb += [mw_wp.en.eq(self.mw_we), mw_wp.addr.eq(self.mw_addr), mw_wp.data.eq(self.mw_data)]

            m.submodules.mbmem = mb_mem = memory.Memory(shape=signed(16), depth=mlp_b_depth, init=[])
            mb_rp = mb_mem.read_port(domain="sync")
            mb_wp = mb_mem.write_port(domain="sync")
            m.d.comb += [mb_wp.en.eq(self.mb_we), mb_wp.addr.eq(self.mb_addr), mb_wp.data.eq(self.mb_data)]

            m.submodules.slmem = sl_mem = memory.Memory(shape=signed(16), depth=silu_depth, init=[])
            sl_rp = sl_mem.read_port(domain="sync")
            sl_wp = sl_mem.write_port(domain="sync")
            m.d.comb += [sl_wp.en.eq(self.sl_we), sl_wp.addr.eq(self.sl_addr), sl_wp.data.eq(self.sl_data)]

            # ---- Registers ----
            k_arr = Array([Signal(signed(32), name=f"k{i}") for i in range(n_dim)])
            z_arr = Array([Signal(signed(32), name=f"z{i}") for i in range(n_state)])
            out_arr = Array([Signal(signed(16), name=f"o{i}") for i in range(n_lut1d)])
            mlp_in = Array([Signal(signed(16), name=f"mi{i}") for i in range(4)])
            act0 = Array([Signal(signed(16), name=f"a0_{i}") for i in range(32)])
            act1 = Array([Signal(signed(16), name=f"a1_{i}") for i in range(32)])

            with m.If(self.z_we):
                m.d.sync += z_arr[self.z_addr].eq(self.z_wdata)
            with m.If(self.mlp_in_we):
                m.d.sync += mlp_in[self.mlp_in_addr].eq(self.mlp_in_data)

            m.d.comb += [
                self.z_rdata.eq(z_arr[self.z_raddr]),
                self.k_rdata.eq(k_arr[self.k_raddr]),
                self.out_rdata.eq(out_arr[self.out_raddr]),
            ]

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

            # ---- GL2 chord datapath (6 parallel lanes, pipelined!) ----
            acc = [Signal(signed(64), name=f"acc{l}") for l in range(n_lanes)]
            m_r = [Signal(signed(32), name=f"mr{l}") for l in range(n_lanes)]
            prod_r = [Signal(signed(64), name=f"pr{l}") for l in range(n_lanes)]
            r_r = Signal(signed(32))
            g = Signal(range(n_grp + 1))
            j = Signal(range(n_dim + 1))
            rd_v1 = Signal()
            rd_v2 = Signal()
            rd_v3 = Signal()
            rd_v4 = Signal()
            last_d1 = Signal()
            last_d2 = Signal()
            last_d3 = Signal()
            last_d4 = Signal()
            flush_p = Signal()

            m_addr_cur = Signal(range(m_per_lane))
            m.d.comb += m_addr_cur.eq(g * n_dim + j)
            for l in range(n_lanes):
                m.d.comb += m_rps[l].addr.eq(m_addr_cur)
                m.d.sync += m_r[l].eq(m_rps[l].data)
                m.d.sync += prod_r[l].eq(m_r[l] * r_r)
            m.d.comb += r_rp.addr.eq(j)
            m.d.sync += r_r.eq(r_rp.data)

            j_d1 = Signal(range(n_dim + 1))
            j_d2 = Signal(range(n_dim + 1))
            m.d.sync += [
                j_d1.eq(j), j_d2.eq(j_d1),
                rd_v2.eq(rd_v1), rd_v3.eq(rd_v2), rd_v4.eq(rd_v3),
                last_d2.eq(last_d1), last_d3.eq(last_d2), last_d4.eq(last_d3),
            ]
            m.d.comb += [rd_v1.eq(0), last_d1.eq(0)]

            # ---- Pipelined STEP datapath (3 stages -> 66.67-80+ MHz!) ----
            # Stage 1: k_sum_r <= K[j] + K[j+18], z_old_r <= z[j]
            # Stage 2: z_inc_r <= h_half * k_sum_r
            # Stage 3: z[j_d2] <= clip_s32(z_old_d1 + ((z_inc_r + (1<<26)) >> 27))
            k_sum_r = Signal(signed(33))
            z_old_r = Signal(signed(32))
            z_old_d1 = Signal(signed(32))
            z_inc_r = Signal(signed(65))
            m.d.sync += [
                k_sum_r.eq(k_arr[j] + k_arr[j + n_state]),
                z_old_r.eq(z_arr[j]),
                z_old_d1.eq(z_old_r),
                z_inc_r.eq(self.h_half * k_sum_r),
            ]

            # ---- LUT1D / LUT2D / MLP control registers ----
            ch = Signal(range(n_lut1d + 1))
            sub = Signal(3)
            v00 = Signal(signed(16))
            v01 = Signal(signed(16))
            v10 = Signal(signed(16))
            v11 = Signal(signed(16))
            v0_lerp = Signal(signed(17))
            v1_lerp = Signal(signed(17))
            # Shared Q16 linear-interp product helper: a + ((b-a)*f + 0x8000) >>> 16
            li_a = Signal(signed(17))
            li_b = Signal(signed(17))
            li_f = Signal(17)
            li_diff = Signal(signed(18))
            li_prod = Signal(signed(35))
            li_res = Signal(signed(17))
            m.d.comb += [
                li_diff.eq(li_b - li_a),
                li_prod.eq(li_diff * li_f),
                li_res.eq(li_a + ((li_prod + 0x8000) >> 16)),
            ]

            q_i = self.q_pos[16:24]
            q_f = self.q_pos[0:16]
            px_i = self.px_pos[16:22]
            px_f = self.px_pos[0:16]
            py_i = self.py_pos[16:22]
            py_f = self.py_pos[0:16]

            # MLP state registers
            layer = Signal(2)       # 0, 1, 2
            oi = Signal(6)          # output neuron index (0..31)
            ii = Signal(6)          # input neuron index (0..31)
            w_ptr = Signal(range(mlp_w_depth + 1))
            b_ptr = Signal(range(mlp_b_depth + 1))
            in_dim = Signal(6)
            out_dim = Signal(6)
            sh_cur = Signal(5)
            mac = Signal(signed(40))
            mw_r = Signal(signed(16))
            in_val = Signal(signed(16))
            in_val_r = Signal(signed(16))
            in_val_d1 = Signal(signed(16))
            m_prod_r = Signal(signed(32))
            mb_r = Signal(signed(16))
            silu_idx = Signal(8)

            # Input mux for MLP
            with m.If(layer == 0):
                m.d.comb += in_val.eq(mlp_in[ii[:2]])
            with m.Elif(layer == 1):
                m.d.comb += in_val.eq(act0[ii[:5]])
            with m.Else():
                m.d.comb += in_val.eq(act1[ii[:5]])

            m.d.comb += [
                mw_rp.addr.eq(w_ptr),
                mb_rp.addr.eq(b_ptr),
                sl_rp.addr.eq(silu_idx),
            ]
            m.d.sync += [
                mw_r.eq(mw_rp.data),
                in_val_r.eq(in_val),
                in_val_d1.eq(in_val_r),
                m_prod_r.eq(mw_r * in_val_d1),
                mb_r.eq(mb_rp.data),
            ]

            # Default LUT addresses
            m.d.comb += [
                l1_rp.addr.eq((ch << 8) | q_i),
                l2_rp.addr.eq((ch[:2] << 12) | (px_i << 6) | py_i),
                li_a.eq(0), li_b.eq(0), li_f.eq(0),
                silu_idx.eq(0),
            ]

            # Scaled pre-activation (for SiLU LUT lookup: x in [-4, 4] mapped to [0, 255])
            pre_act = Signal(signed(40))
            m.d.comb += pre_act.eq((mac >> sh_cur) + mb_r)
            # If pre_act is Q1.14 (1.0 = 16384), then [-4, 4] = [-65536, 65536] -> (pre_act + 65536) >> 9 = 0..256
            silu_raw = Signal(signed(40))
            m.d.comb += silu_raw.eq((pre_act + 65536) >> 9)
            with m.If(silu_raw < 0):
                m.d.comb += silu_idx.eq(0)
            with m.Elif(silu_raw > 255):
                m.d.comb += silu_idx.eq(255)
            with m.Else():
                m.d.comb += silu_idx.eq(silu_raw[:8])

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start):
                        m.d.sync += [
                            g.eq(0), j.eq(0), flush_p.eq(0), ch.eq(0), sub.eq(0),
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
                        with m.Elif(self.cmd == 3):
                            m.next = "LUT1D"
                        with m.Elif(self.cmd == 4):
                            m.next = "LUT2D"
                        with m.Else():
                            # Init MLP pointers from mlp_sel
                            m.d.sync += [layer.eq(0), oi.eq(0), ii.eq(0), mac.eq(0), in_dim.eq(4), sh_cur.eq(self.mlp_sh0)]
                            with m.If(self.mlp_sel == 0):
                                m.d.sync += [w_ptr.eq(0), b_ptr.eq(0), out_dim.eq(32)]
                            with m.Else():
                                m.d.sync += [w_ptr.eq(1536), b_ptr.eq(76), out_dim.eq(16)]
                            m.next = "MLP_MAC"

                # ---- cmd=0: CHORD (6 parallel lanes, 242 cyc) ----
                with m.State("CHORD"):
                    with m.If(flush_p):
                        for l in range(n_lanes):
                            row_idx = g * n_lanes + l
                            mv_q27 = (acc[l] + (1 << 26)) >> 27
                            m.d.sync += [
                                k_arr[row_idx].eq(clip_s32(k_arr[row_idx] - mv_q27)),
                                acc[l].eq(0),
                            ]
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

                # ---- cmd=1: Pipelined STEP (3-stage pipeline -> 66.67-80+ MHz!) ----
                with m.State("STEP"):
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        dz_q27 = (z_inc_r + (1 << 26)) >> 27
                        m.d.sync += z_arr[j_d2].eq(clip_s32(z_old_d1 + dz_q27))
                    with m.If(last_d3):
                        m.next = "DONE"

                # ---- cmd=2: INIT_K ----
                with m.State("INIT_K"):
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        m.d.sync += [k_arr[j_d2].eq(r_r), k_arr[j_d2 + n_state].eq(r_r)]
                    with m.If(last_d3):
                        m.next = "DONE"

                # ---- cmd=3: LUT1D (22 channels x 4 cyc = 88 cyc) ----
                with m.State("LUT1D"):
                    with m.If(sub == 0):
                        m.d.comb += l1_rp.addr.eq((ch << 8) | q_i)
                        m.d.sync += sub.eq(1)
                    with m.Elif(sub == 1):
                        m.d.comb += l1_rp.addr.eq((ch << 8) | (q_i + 1))
                        m.d.sync += [v00.eq(l1_rp.data), sub.eq(2)]
                    with m.Elif(sub == 2):
                        m.d.sync += [v01.eq(l1_rp.data), sub.eq(3)]
                    with m.Else():
                        m.d.comb += [li_a.eq(v00), li_b.eq(v01), li_f.eq(q_f)]
                        m.d.sync += [out_arr[ch].eq(clip_s16(li_res)), sub.eq(0)]
                        with m.If(ch == n_lut1d - 1):
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += ch.eq(ch + 1)

                # ---- cmd=4: LUT2D (4 tables x 8 cyc = 32 cyc) ----
                with m.State("LUT2D"):
                    base2 = ch[:2] << 12
                    with m.If(sub == 0):
                        m.d.comb += l2_rp.addr.eq(base2 | (px_i << 6) | py_i)
                        m.d.sync += sub.eq(1)
                    with m.Elif(sub == 1):
                        m.d.comb += l2_rp.addr.eq(base2 | (px_i << 6) | (py_i + 1))
                        m.d.sync += [v00.eq(l2_rp.data), sub.eq(2)]
                    with m.Elif(sub == 2):
                        m.d.comb += l2_rp.addr.eq(base2 | ((px_i + 1) << 6) | py_i)
                        m.d.sync += [v01.eq(l2_rp.data), sub.eq(3)]
                    with m.Elif(sub == 3):
                        m.d.comb += l2_rp.addr.eq(base2 | ((px_i + 1) << 6) | (py_i + 1))
                        m.d.sync += [v10.eq(l2_rp.data), sub.eq(4)]
                    with m.Elif(sub == 4):
                        m.d.sync += [v11.eq(l2_rp.data), sub.eq(5)]
                    with m.Elif(sub == 5):
                        m.d.comb += [li_a.eq(v00), li_b.eq(v01), li_f.eq(py_f)]
                        m.d.sync += [v0_lerp.eq(li_res), sub.eq(6)]
                    with m.Elif(sub == 6):
                        m.d.comb += [li_a.eq(v10), li_b.eq(v11), li_f.eq(py_f)]
                        m.d.sync += [v1_lerp.eq(li_res), sub.eq(7)]
                    with m.Else():
                        m.d.comb += [li_a.eq(v0_lerp), li_b.eq(v1_lerp), li_f.eq(px_f)]
                        m.d.sync += [out_arr[ch].eq(clip_s16(li_res)), sub.eq(0)]
                        with m.If(ch == n_lut2d - 1):
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += ch.eq(ch + 1)

                # ---- cmd=5: Latent SiLU MLP (pipelined MAC -> bias -> SiLU LUT) ----
                with m.State("MLP_MAC"):
                    with m.If(ii < in_dim):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(ii == in_dim - 1)]
                        m.d.sync += [ii.eq(ii + 1), w_ptr.eq(w_ptr + 1)]
                    with m.If(rd_v4):
                        m.d.sync += mac.eq(mac + m_prod_r)
                    with m.If(last_d4):
                        m.d.sync += [rd_v2.eq(0), rd_v3.eq(0), rd_v4.eq(0), last_d2.eq(0), last_d3.eq(0), last_d4.eq(0)]
                        m.next = "MLP_ACT"

                with m.State("MLP_ACT"):
                    # Wait 1 cycle for sl_rp.data (comb silu_idx -> sync BRAM read)
                    with m.If(sub == 0):
                        m.d.sync += sub.eq(1)
                    with m.Else():
                        with m.If(layer == 0):
                            m.d.sync += act0[oi[:5]].eq(sl_rp.data)
                        with m.Elif(layer == 1):
                            m.d.sync += act1[oi[:5]].eq(sl_rp.data)
                        with m.Else():
                            m.d.sync += out_arr[oi[:5]].eq(clip_s16(pre_act))
                        m.d.sync += [sub.eq(0), ii.eq(0), mac.eq(0), b_ptr.eq(b_ptr + 1)]
                        with m.If(oi == out_dim - 1):
                            m.d.sync += oi.eq(0)
                            with m.If(layer == 2):
                                m.next = "DONE"
                            with m.Elif(layer == 0):
                                m.d.sync += [layer.eq(1), sh_cur.eq(self.mlp_sh1)]
                                with m.If(self.mlp_sel == 0):
                                    m.d.sync += [in_dim.eq(32), out_dim.eq(32)]
                                with m.Else():
                                    m.d.sync += [in_dim.eq(16), out_dim.eq(16)]
                                m.next = "MLP_MAC"
                            with m.Else():
                                m.d.sync += [layer.eq(2), sh_cur.eq(self.mlp_sh2)]
                                with m.If(self.mlp_sel == 0):
                                    m.d.sync += [in_dim.eq(32), out_dim.eq(12)]
                                with m.Else():
                                    m.d.sync += [in_dim.eq(16), out_dim.eq(6)]
                                m.next = "MLP_MAC"
                        with m.Else():
                            m.d.sync += oi.eq(oi + 1)
                            m.next = "MLP_MAC"

                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"

            return m

    dut = EBAZPhGL2Rhs()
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
            dut.mw_we, dut.mw_addr, dut.mw_data,
            dut.mb_we, dut.mb_addr, dut.mb_data,
            dut.sl_we, dut.sl_addr, dut.sl_data,
            dut.q_pos, dut.px_pos, dut.py_pos,
            dut.mlp_sel, dut.mlp_in_we, dut.mlp_in_addr, dut.mlp_in_data,
            dut.mlp_sh0, dut.mlp_sh1, dut.mlp_sh2,
            dut.out_raddr, dut.out_rdata, dut.done,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {"rtlil_lines": len(text.splitlines())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_ph_gl2_rhs_core")
    ap.add_argument("--out", default="/tmp/ebaz_ph_gl2_rhs_core.il")
    args = ap.parse_args()
    info = emit_ph_gl2_rhs_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
