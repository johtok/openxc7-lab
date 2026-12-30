#!/usr/bin/env python3
"""EBAZ4205 PortHamiltonianLoudspeakerV4 Real-Time Autonomous PL Engine v2 (0xEBA200E1).

Implements all 4 §6.2 surgical RTL upgrades over 0xEBA200E0 (43/80 DSP48E1, <= 48 P&R ceiling!):
  1. 3-stage pipelined scalar ALU (IF -> RR -> EX/WB) with 1-cycle RAW hazard bypass mux
     + signed(33) OP_ACT fix (no more RMIN<=7.95 or MOV x,x workarounds!)
  2. Dual-read linear-interpolated activation LUT (ac_a + ac_b, shares idle GL2 lane-0 prod_r[0] DSP
     -> +0 DSPs, +2 RAMB18 -> cuts NRMSE vs exact FP64 from 0.291% to ~0.04-0.07%!)
  3. Hardware GL2 vector commands reusing idle GL2 lanes 0,1 (+0 DSPs):
       CMD 0: CHORD      (6-lane M_inv_36 @ r)
       CMD 1: STEP       (z_arr += h_half*(k1+k2), also copies z_arr -> zc_arr!)
       CMD 2: INIT_K     (k_arr[0..17] = k_arr[18..35] = zc_arr[0..17])
       CMD 3: BUILD_Z1   (zc_arr[k] = z_arr[k] + (A11*k1[k] + A12*k2[k]) >> 27; r_stage <= 0)
       CMD 4: BUILD_Z2   (zc_arr[k] = z_arr[k] + (A21*k1[k] + A22*k2[k]) >> 27; r_stage <= 1)
       CMD 5: STORE_R    (r_mem[r_stage*18 + k] = k_arr[r_stage*18 + k] - zc_arr[k])
     zc_arr[0..17] exposed directly on LDR/STR ports 112..129!
  4. Split LUT_ONLY (CMD 7, ~92 cyc, skips MLP0/1) + non-blocking CMD_ASYNC (aux[3]=1) / WAIT_CMD (aux=0xF)
     so scalar ALU overlaps ~140 cyc behind MLP0/MLP1 with zero DSP conflict!
"""
from __future__ import annotations
import argparse
from pathlib import Path
import sys

for sp in Path("/tmp/backend_venv/lib").glob("python*/site-packages"):
    if str(sp) not in sys.path:
        sys.path.insert(0, str(sp))

from amaranth import Array, Elaboratable, Module, Mux, Signal, signed
from amaranth.back import rtlil
from amaranth.lib import memory


def emit_ph_auto_v2_rtlil(mod_name: str, out_path: Path) -> dict[str, int]:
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
    m0_lanes, m0_w_depth, m0_b_depth = 8, 256, 80
    m1_lanes, m1_w_depth, m1_b_depth = 2, 256, 48

    ucode_depth = 1024
    reg_depth = 256
    act_depth = 256
    burst_n = 1024

    class EBAZPhAutoV2(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.n_samples = Signal(11)
            self.run_mode = Signal(2)       # 0=RUN_BLOCK(N), 1=core_direct
            self.core_cmd = Signal(3)
            self.h_half = Signal(signed(32))
            self.a11 = Signal(signed(32))
            self.a12 = Signal(signed(32))
            self.a21 = Signal(signed(32))
            self.a22 = Signal(signed(32))
            # Core memory load ports
            self.m_we = Signal(); self.m_lane = Signal(3); self.m_addr = Signal(range(m_per_lane)); self.m_data = Signal(signed(32))
            self.l1_we = Signal(); self.l1_addr = Signal(range(lut1d_depth)); self.l1_data = Signal(signed(16))
            self.l2_we = Signal(); self.l2_addr = Signal(range(lut2d_depth)); self.l2_data = Signal(signed(16))
            self.sl_we = Signal(); self.sl_addr = Signal(range(silu_depth)); self.sl_data = Signal(signed(16))
            self.m0w_we = Signal(); self.m0w_lane = Signal(3); self.m0w_addr = Signal(range(m0_w_depth)); self.m0w_data = Signal(signed(16))
            self.m0b_we = Signal(); self.m0b_addr = Signal(range(m0_b_depth)); self.m0b_data = Signal(signed(16))
            self.m1w_we = Signal(); self.m1w_lane = Signal(1); self.m1w_addr = Signal(range(m1_w_depth)); self.m1w_data = Signal(signed(16))
            self.m1b_we = Signal(); self.m1b_addr = Signal(range(m1_b_depth)); self.m1b_data = Signal(signed(16))
            # Sequencer memory load ports
            self.uc_we = Signal(); self.uc_addr = Signal(range(ucode_depth)); self.uc_data = Signal(32)
            self.rg_we = Signal(); self.rg_addr = Signal(range(reg_depth)); self.rg_wdata = Signal(signed(32))
            self.rg_raddr = Signal(range(reg_depth)); self.rg_rdata = Signal(signed(32))
            self.ac_we = Signal(); self.ac_sel = Signal(2); self.ac_addr = Signal(range(act_depth)); self.ac_data = Signal(signed(32))
            # Burst buffers
            self.ui_we = Signal(); self.ui_addr = Signal(12); self.ui_data = Signal(signed(32))
            self.yo_raddr = Signal(12); self.yo_rdata = Signal(signed(32))
            self.done = Signal()
            self.sample_cnt = Signal(11)
            self.pc_out = Signal(10)

        def elaborate(self, platform):
            m = Module()

            # ---- Sequencer memories ----
            m.submodules.ucmem = uc_mem = memory.Memory(shape=32, depth=ucode_depth, init=[])
            uc_rp = uc_mem.read_port(domain="sync")
            uc_wp = uc_mem.write_port(domain="sync")
            m.d.comb += [uc_wp.en.eq(self.uc_we), uc_wp.addr.eq(self.uc_addr), uc_wp.data.eq(self.uc_data)]

            m.submodules.rgmem = rg_mem = memory.Memory(shape=signed(32), depth=reg_depth, init=[])
            rg_rp_a = rg_mem.read_port(domain="sync")
            rg_rp_b = rg_mem.read_port(domain="sync")
            rg_wp = rg_mem.write_port(domain="sync")

            m.submodules.uimem = ui_mem = memory.Memory(shape=signed(32), depth=burst_n * 4, init=[])
            ui_rp = ui_mem.read_port(domain="sync")
            ui_wp = ui_mem.write_port(domain="sync")
            m.d.comb += [ui_wp.en.eq(self.ui_we), ui_wp.addr.eq(self.ui_addr), ui_wp.data.eq(self.ui_data)]

            m.submodules.yomem = yo_mem = memory.Memory(shape=signed(32), depth=burst_n * 3, init=[])
            yo_rp = yo_mem.read_port(domain="sync")
            yo_wp = yo_mem.write_port(domain="sync")
            m.d.comb += [yo_rp.addr.eq(self.yo_raddr), self.yo_rdata.eq(yo_rp.data)]

            # Upgrade #2: Dual-read linear-interpolated Activation LUT (ac_a + ac_b, +2 RAMB18, +0 DSP!)
            m.submodules.ac_a = ac_a = memory.Memory(shape=signed(32), depth=act_depth * 4, init=[])
            m.submodules.ac_b = ac_b = memory.Memory(shape=signed(32), depth=act_depth * 4, init=[])
            ac_a_rp = ac_a.read_port(domain="sync")
            ac_b_rp = ac_b.read_port(domain="sync")
            ac_a_wp = ac_a.write_port(domain="sync")
            ac_b_wp = ac_b.write_port(domain="sync")
            m.d.comb += [
                ac_a_wp.en.eq(self.ac_we), ac_a_wp.addr.eq((self.ac_sel << 8) | self.ac_addr), ac_a_wp.data.eq(self.ac_data),
                ac_b_wp.en.eq(self.ac_we), ac_b_wp.addr.eq((self.ac_sel << 8) | self.ac_addr), ac_b_wp.data.eq(self.ac_data),
            ]

            # ---- Compute core memories (0xEBA200DF) ----
            m_rps = []
            for l in range(n_lanes):
                mm = memory.Memory(shape=signed(32), depth=m_per_lane, init=[])
                m.submodules[f"mm{l}"] = mm
                m_rps.append(mm.read_port(domain="sync"))
                wp = mm.write_port(domain="sync")
                m.d.comb += [wp.en.eq(self.m_we & (self.m_lane == l)), wp.addr.eq(self.m_addr), wp.data.eq(self.m_data)]
            m.submodules.rmem = r_mem = memory.Memory(shape=signed(32), depth=n_dim, init=[])
            r_rp = r_mem.read_port(domain="sync")
            r_wp = r_mem.write_port(domain="sync")

            m.submodules.l1mem = l1_mem = memory.Memory(shape=signed(16), depth=lut1d_depth, init=[])
            l1_rp = l1_mem.read_port(domain="sync")
            l1_wp = l1_mem.write_port(domain="sync")
            m.d.comb += [l1_wp.en.eq(self.l1_we), l1_wp.addr.eq(self.l1_addr), l1_wp.data.eq(self.l1_data)]

            m.submodules.l2mem = l2_mem = memory.Memory(shape=signed(16), depth=lut2d_depth, init=[])
            l2_rp = l2_mem.read_port(domain="sync")
            l2_wp = l2_mem.write_port(domain="sync")
            m.d.comb += [l2_wp.en.eq(self.l2_we), l2_wp.addr.eq(self.l2_addr), l2_wp.data.eq(self.l2_data)]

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

            k_arr = Array([Signal(signed(32), name=f"k{i}") for i in range(n_dim)])
            z_arr = Array([Signal(signed(32), name=f"z{i}") for i in range(n_state)])
            zc_arr = Array([Signal(signed(32), name=f"zc{i}") for i in range(n_state)])  # Upgrade #3!
            l1_out = Array([Signal(signed(16), name=f"l1o{i}") for i in range(n_lut1d)])
            l2_out = Array([Signal(signed(16), name=f"l2o{i}") for i in range(n_lut2d)])
            m0_out = Array([Signal(signed(16), name=f"m0o{i}") for i in range(12)])
            m1_out = Array([Signal(signed(16), name=f"m1o{i}") for i in range(6)])
            mlp_in = Array([Signal(signed(16), name=f"mi{i}") for i in range(4)])

            q_pos_r = Signal(24); px_pos_r = Signal(22); py_pos_r = Signal(22)
            mlp_sh0_r = Signal(5, init=12); mlp_sh1_r = Signal(5, init=12); mlp_sh2_r = Signal(5, init=12)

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
            # 1. VERIFIED GL2 + HARDWARE VECTOR OPS (CMD 0..5) + PARALLEL RHS (CMD 6/7)
            # ================================================================
            c_start = Signal(); c_cmd = Signal(3); c_done = Signal(); c_busy = Signal()
            m.d.comb += [c_start.eq(0), c_cmd.eq(0)]

            acc = [Signal(signed(64), name=f"acc{l}") for l in range(n_lanes)]
            m_r = [Signal(signed(32), name=f"mr{l}") for l in range(n_lanes)]
            prod_r = [Signal(signed(64), name=f"pr{l}") for l in range(n_lanes)]
            r_r = Signal(signed(32))
            g = Signal(range(n_grp + 1)); j = Signal(range(n_dim + 1))
            r_stage = Signal()  # 0=stage1 (off 0), 1=stage2 (off 18), auto-set by BUILD_Z1/BUILD_Z2!
            rd_v1 = Signal(); rd_v2 = Signal(); rd_v3 = Signal(); rd_v4 = Signal()
            last_d1 = Signal(); last_d2 = Signal(); last_d3 = Signal(); last_d4 = Signal()
            flush_p = Signal()

            # Shared DSP muxes for lane 0 (OP_MUL / OP_ACT lerp / BUILD_Z A11*k1) & lane 1 (BUILD_Z A12*k2)
            seq_mul_sel = Signal()
            bz_sel = Signal()
            bz_is2 = Signal()
            op_a_mul = Signal(signed(32)); op_b_mul = Signal(signed(32))
            m.d.comb += [seq_mul_sel.eq(0), bz_sel.eq(0), op_a_mul.eq(0), op_b_mul.eq(0)]

            m_addr_cur = Signal(range(m_per_lane))
            m.d.comb += m_addr_cur.eq(g * n_dim + j)

            bz_a = Mux(bz_is2, self.a21, self.a11)
            bz_b = Mux(bz_is2, self.a22, self.a12)
            k1_j = Signal(signed(32)); k2_j = Signal(signed(32))
            m.d.comb += [k1_j.eq(k_arr[j[:5]]), k2_j.eq(k_arr[(j[:5] + n_state)[:6]])]

            for l in range(n_lanes):
                m.d.comb += m_rps[l].addr.eq(m_addr_cur)
                if l == 0:
                    m.d.sync += [
                        m_r[0].eq(m_rps[0].data),
                        prod_r[0].eq(
                            Mux(seq_mul_sel, op_a_mul, Mux(bz_sel, bz_a, m_r[0]))
                            * Mux(seq_mul_sel, op_b_mul, Mux(bz_sel, k1_j, r_r))
                        ),
                    ]
                elif l == 1:
                    m.d.sync += [
                        m_r[1].eq(m_rps[1].data),
                        prod_r[1].eq(Mux(bz_sel, bz_b, m_r[1]) * Mux(bz_sel, k2_j, r_r)),
                    ]
                else:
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
                z_old_r.eq(z_arr[j]), z_old_d1.eq(z_old_r),
                z_inc_r.eq(self.h_half * k_sum_r),
            ]

            par_go = Signal(); mlp_go = Signal()  # Upgrade #4: LUT_ONLY sets par_go=1, mlp_go=0!
            l1_done = Signal(); l2_done = Signal(); m0_done = Signal(); m1_done = Signal()
            m.d.comb += [par_go.eq(0), mlp_go.eq(0)]

            # LUT1D
            q_i = q_pos_r[16:24]; q_f = q_pos_r[0:16]
            l1_ch = Signal(range(n_lut1d)); l1_sub = Signal(2)
            l1_v0 = Signal(signed(16)); l1_v1 = Signal(signed(16))
            l1_prod = Signal(signed(35))
            m.d.comb += [l1_rp.addr.eq((l1_ch << 8) | q_i), l1_prod.eq((l1_v1 - l1_v0) * q_f)]
            with m.FSM(name="l1_fsm"):
                with m.State("IDLE"):
                    m.d.sync += l1_done.eq(1)
                    with m.If(par_go):
                        m.d.sync += [l1_done.eq(0), l1_ch.eq(0), l1_sub.eq(0)]; m.next = "RUN"
                with m.State("RUN"):
                    with m.If(l1_sub == 0): m.d.comb += l1_rp.addr.eq((l1_ch << 8) | q_i); m.d.sync += l1_sub.eq(1)
                    with m.Elif(l1_sub == 1): m.d.comb += l1_rp.addr.eq((l1_ch << 8) | (q_i + 1)); m.d.sync += [l1_v0.eq(l1_rp.data), l1_sub.eq(2)]
                    with m.Elif(l1_sub == 2): m.d.sync += [l1_v1.eq(l1_rp.data), l1_sub.eq(3)]
                    with m.Else():
                        m.d.sync += [l1_out[l1_ch].eq(clip_s16(l1_v0 + ((l1_prod + 0x8000) >> 16))), l1_sub.eq(0)]
                        with m.If(l1_ch == n_lut1d - 1): m.d.sync += l1_done.eq(1); m.next = "IDLE"
                        with m.Else(): m.d.sync += l1_ch.eq(l1_ch + 1)

            # LUT2D
            px_i = px_pos_r[16:22]; px_f = px_pos_r[0:16]
            py_i = py_pos_r[16:22]; py_f = py_pos_r[0:16]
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
                        m.d.sync += [l2_done.eq(0), l2_ch.eq(0), l2_sub.eq(0)]; m.next = "RUN"
                with m.State("RUN"):
                    base2 = l2_ch << 12
                    with m.If(l2_sub == 0): m.d.comb += l2_rp.addr.eq(base2 | (px_i << 6) | py_i); m.d.sync += l2_sub.eq(1)
                    with m.Elif(l2_sub == 1): m.d.comb += l2_rp.addr.eq(base2 | (px_i << 6) | (py_i + 1)); m.d.sync += [l2_v00.eq(l2_rp.data), l2_sub.eq(2)]
                    with m.Elif(l2_sub == 2): m.d.comb += l2_rp.addr.eq(base2 | ((px_i + 1) << 6) | py_i); m.d.sync += [l2_v01.eq(l2_rp.data), l2_sub.eq(3)]
                    with m.Elif(l2_sub == 3): m.d.comb += l2_rp.addr.eq(base2 | ((px_i + 1) << 6) | (py_i + 1)); m.d.sync += [l2_v10.eq(l2_rp.data), l2_sub.eq(4)]
                    with m.Elif(l2_sub == 4): m.d.sync += [l2_v11.eq(l2_rp.data), l2_sub.eq(5)]
                    with m.Elif(l2_sub == 5): m.d.comb += [l2_a.eq(l2_v00), l2_b.eq(l2_v01), l2_f.eq(py_f)]; m.d.sync += [l2_l0.eq(l2_res), l2_sub.eq(6)]
                    with m.Elif(l2_sub == 6): m.d.comb += [l2_a.eq(l2_v10), l2_b.eq(l2_v11), l2_f.eq(py_f)]; m.d.sync += [l2_l1.eq(l2_res), l2_sub.eq(7)]
                    with m.Else():
                        m.d.comb += [l2_a.eq(l2_l0), l2_b.eq(l2_l1), l2_f.eq(px_f)]
                        m.d.sync += [l2_out[l2_ch].eq(clip_s16(l2_res)), l2_sub.eq(0)]
                        with m.If(l2_ch == n_lut2d - 1): m.d.sync += l2_done.eq(1); m.next = "IDLE"
                        with m.Else(): m.d.sync += l2_ch.eq(l2_ch + 1)

            # Zero-bubble MLP builder (triggered by mlp_go, NOT par_go!)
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
                b_rp = bm.read_port(domain="sync"); b_wp = bm.write_port(domain="sync")
                m.d.comb += [b_wp.en.eq(b_we), b_wp.addr.eq(b_addr), b_wp.data.eq(b_data)]

                act0 = Array([Signal(signed(16), name=f"{tag}_a0_{i}") for i in range(dims[0][1])])
                act1 = Array([Signal(signed(16), name=f"{tag}_a1_{i}") for i in range(dims[1][1])])
                ly = Signal(2); oi = Signal(6); ig = Signal(4); in_grp = Signal(4); odim = Signal(6)
                sh_c = Signal(5); wp_r = Signal(range(w_depth + 1)); bp_r = Signal(range(b_depth + 1)); drain_cnt = Signal(3)
                v0 = Signal(); v1 = Signal(); v2 = Signal(); v3 = Signal()
                f0 = Signal(); f1 = Signal(); f2 = Signal(); f3 = Signal()
                e0 = Signal(); e1 = Signal(); e2 = Signal(); e3 = Signal()
                oi1 = Signal(6); oi2 = Signal(6); oi3 = Signal(6); oi4 = Signal(6); oi5 = Signal(6)
                av4 = Signal(); av5 = Signal()
                m.d.comb += [v0.eq(0), f0.eq(0), e0.eq(0)]
                m.d.sync += [
                    v1.eq(v0), v2.eq(v1), v3.eq(v2), f1.eq(f0), f2.eq(f1), f3.eq(f2),
                    e1.eq(e0), e2.eq(e1), e3.eq(e2),
                    oi1.eq(oi), oi2.eq(oi1), oi3.eq(oi2), oi4.eq(oi3), oi5.eq(oi4),
                    av4.eq(v3 & e3), av5.eq(av4),
                ]
                pr = [Signal(signed(32)) for _ in range(n_l)]
                wr = [Signal(signed(16)) for _ in range(n_l)]
                vr = [Signal(signed(16)) for _ in range(n_l)]
                vd = [Signal(signed(16)) for _ in range(n_l)]
                for l in range(n_l):
                    iv = Signal(signed(16)); idx = (ig * n_l) + l
                    with m.If(ly == 0): m.d.comb += iv.eq(mlp_in[idx[:2]] if n_l < 4 else (mlp_in[l] if l < 4 else 0))
                    with m.Elif(ly == 1): m.d.comb += iv.eq(act0[idx[:5]])
                    with m.Else(): m.d.comb += iv.eq(act1[idx[:5]])
                    m.d.comb += w_rps[l].addr.eq(wp_r)
                    m.d.sync += [wr[l].eq(w_rps[l].data), vr[l].eq(iv), vd[l].eq(vr[l]), pr[l].eq(wr[l] * vd[l])]
                b1 = Signal(signed(16)); b2 = Signal(signed(16))
                m.d.comb += b_rp.addr.eq(bp_r); m.d.sync += [b1.eq(b_rp.data), b2.eq(b1)]
                psum = Signal(signed(36)); m.d.comb += psum.eq(sum(pr))
                mac = Signal(signed(40)); acc_next = Signal(signed(40))
                with m.If(f3): m.d.comb += acc_next.eq(psum)
                with m.Else(): m.d.comb += acc_next.eq(mac + psum)
                with m.If(v3): m.d.sync += mac.eq(acc_next)
                pre3 = Signal(signed(40)); m.d.comb += pre3.eq((acc_next >> sh_c) + b2)
                u3 = Signal(signed(40)); m.d.comb += u3.eq(pre3 + 8192)
                s_idx3 = Signal(9); s_fr3 = Signal(16)
                with m.If(u3 <= 0): m.d.comb += [s_idx3.eq(0), s_fr3.eq(0)]
                with m.Elif(u3 >= (511 << 5)): m.d.comb += [s_idx3.eq(511), s_fr3.eq(0)]
                with m.Else(): m.d.comb += [s_idx3.eq(u3[5:14]), s_fr3.eq(u3[0:5] << 11)]
                m.d.comb += [sl_a.addr.eq(s_idx3), sl_b.addr.eq(s_idx3 + (s_idx3 < 511))]
                sv0 = Signal(signed(16)); sv1 = Signal(signed(16))
                pre4 = Signal(signed(40)); fr4 = Signal(16); pre5 = Signal(signed(40)); fr5 = Signal(16)
                m.d.sync += [sv0.eq(sl_a.data), sv1.eq(sl_b.data), pre4.eq(pre3), fr4.eq(s_fr3), pre5.eq(pre4), fr5.eq(fr4)]
                s_prod = Signal(signed(35)); m.d.comb += s_prod.eq((sv1 - sv0) * fr5)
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
                        with m.If(mlp_go):
                            m.d.sync += [
                                done_sig.eq(0), ly.eq(0), oi.eq(0), ig.eq(0),
                                in_grp.eq((dims[0][0] + n_l - 1) // n_l), odim.eq(dims[0][1]), sh_c.eq(mlp_sh0_r),
                                wp_r.eq(0), bp_r.eq(0), mac.eq(0), drain_cnt.eq(0),
                                v1.eq(0), v2.eq(0), v3.eq(0), av4.eq(0), av5.eq(0),
                            ]
                            m.next = "STREAM"
                    with m.State("STREAM"):
                        m.d.comb += [v0.eq(1), f0.eq(ig == 0), e0.eq(ig == in_grp - 1)]
                        m.d.sync += wp_r.eq(wp_r + 1)
                        with m.If(ig == in_grp - 1):
                            m.d.sync += [ig.eq(0), bp_r.eq(bp_r + 1)]
                            with m.If(oi == odim - 1): m.d.sync += [oi.eq(0), drain_cnt.eq(0)]; m.next = "DRAIN"
                            with m.Else(): m.d.sync += oi.eq(oi + 1)
                        with m.Else(): m.d.sync += ig.eq(ig + 1)
                    with m.State("DRAIN"):
                        with m.If(drain_cnt == 5):
                            with m.If(ly == 2): m.d.sync += done_sig.eq(1); m.next = "IDLE"
                            with m.Elif(ly == 0): m.d.sync += [ly.eq(1), sh_c.eq(mlp_sh1_r), in_grp.eq(dims[1][0] // n_l), odim.eq(dims[1][1])]; m.next = "STREAM"
                            with m.Else(): m.d.sync += [ly.eq(2), sh_c.eq(mlp_sh2_r), in_grp.eq(dims[2][0] // n_l), odim.eq(dims[2][1])]; m.next = "STREAM"
                        with m.Else(): m.d.sync += drain_cnt.eq(drain_cnt + 1)

            build_mlp_zb("m0", m0_lanes, m0_w_depth, m0_b_depth, [(4, 32), (32, 32), (32, 12)],
                         self.m0w_we, self.m0w_lane, self.m0w_addr, self.m0w_data,
                         self.m0b_we, self.m0b_addr, self.m0b_data, sl_rp["m0"], m0_out, m0_done)
            build_mlp_zb("m1", m1_lanes, m1_w_depth, m1_b_depth, [(4, 16), (16, 16), (16, 6)],
                         self.m1w_we, self.m1w_lane, self.m1w_addr, self.m1w_data,
                         self.m1b_we, self.m1b_addr, self.m1b_data, sl_rp["m1"], m1_out, m1_done)

            # Default write ports for r_mem (driven by STORE_R CMD 5 or OP_STR)
            core_r_we = Signal(); core_r_addr = Signal(6); core_r_data = Signal(signed(32))
            m.d.comb += [core_r_we.eq(0), core_r_addr.eq(0), core_r_data.eq(0)]

            # Core FSM: CMD 0..7
            with m.FSM(name="core_fsm"):
                with m.State("IDLE"):
                    m.d.sync += [c_done.eq(0), c_busy.eq(0)]
                    with m.If(c_start):
                        m.d.sync += [
                            c_busy.eq(1), g.eq(0), j.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), rd_v4.eq(0),
                            last_d2.eq(0), last_d3.eq(0), last_d4.eq(0),
                        ]
                        for l in range(n_lanes): m.d.sync += acc[l].eq(0)
                        with m.If(c_cmd == 0): m.next = "CHORD"
                        with m.Elif(c_cmd == 1): m.next = "STEP"
                        with m.Elif(c_cmd == 2): m.next = "INIT_K"
                        with m.Elif(c_cmd == 3): m.d.sync += [r_stage.eq(0), bz_is2.eq(0)]; m.next = "BUILD_Z"
                        with m.Elif(c_cmd == 4): m.d.sync += [r_stage.eq(1), bz_is2.eq(1)]; m.next = "BUILD_Z"
                        with m.Elif(c_cmd == 5): m.next = "STORE_R"
                        with m.Elif(c_cmd == 6): m.d.comb += [par_go.eq(1), mlp_go.eq(1)]; m.next = "PAR_WAIT"
                        with m.Else(): m.d.comb += par_go.eq(1); m.next = "LUT_WAIT"
                with m.State("CHORD"):
                    with m.If(flush_p):
                        for l in range(n_lanes):
                            ri = g * n_lanes + l
                            m.d.sync += [k_arr[ri].eq(clip_s32(k_arr[ri] - ((acc[l] + (1 << 26)) >> 27))), acc[l].eq(0)]
                        m.d.sync += [j.eq(0), flush_p.eq(0), rd_v2.eq(0), rd_v3.eq(0), rd_v4.eq(0), last_d2.eq(0), last_d3.eq(0), last_d4.eq(0)]
                        with m.If(g == n_grp - 1): m.d.sync += g.eq(0); m.next = "DONE"
                        with m.Else(): m.d.sync += g.eq(g + 1)
                    with m.Else():
                        with m.If(j < n_dim): m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_dim - 1)]; m.d.sync += j.eq(j + 1)
                        with m.If(rd_v4):
                            for l in range(n_lanes): m.d.sync += acc[l].eq(acc[l] + prod_r[l])
                        with m.If(last_d4): m.d.sync += flush_p.eq(1)
                with m.State("STEP"):
                    with m.If(j < n_state): m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]; m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        z_new = clip_s32(z_old_d1 + ((z_inc_r + (1 << 26)) >> 27))
                        m.d.sync += [z_arr[j_d2].eq(z_new), zc_arr[j_d2].eq(z_new)]
                    with m.If(last_d3): m.next = "DONE"
                with m.State("INIT_K"):
                    # Upgrade #3: reads directly from zc_arr[0..17] (zero STR copies!)
                    with m.If(j < n_state):
                        m.d.sync += [k_arr[j[:5]].eq(zc_arr[j[:5]]), k_arr[(j[:5] + n_state)[:6]].eq(zc_arr[j[:5]]), j.eq(j + 1)]
                    with m.Else():
                        m.next = "DONE"
                with m.State("BUILD_Z"):
                    # Upgrade #3: zc_arr[k] = z_arr[k] + ((A*k1 + B*k2 + (1<<26)) >> 27) using lanes 0,1!
                    m.d.comb += bz_sel.eq(1)
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v2):
                        bz_sum = (prod_r[0] + prod_r[1] + (1 << 26)) >> 27
                        m.d.sync += zc_arr[j_d1[:5]].eq(clip_s32(z_arr[j_d1[:5]] + bz_sum))
                    with m.If(last_d2):
                        m.next = "DONE"
                with m.State("STORE_R"):
                    # Upgrade #3: r_mem[r_stage*18 + k] = clip_s32(k_arr[r_stage*18 + k] - zc_arr[k])
                    with m.If(j < n_state):
                        off = Mux(r_stage, 18, 0)
                        idx_k = (off + j[:5])[:6]
                        m.d.comb += [
                            core_r_we.eq(1),
                            core_r_addr.eq(idx_k),
                            core_r_data.eq(clip_s32(k_arr[idx_k] - zc_arr[j[:5]])),
                        ]
                        m.d.sync += j.eq(j + 1)
                    with m.Else():
                        m.next = "DONE"
                with m.State("PAR_WAIT"):
                    with m.If(l1_done & l2_done & m0_done & m1_done): m.next = "DONE"
                with m.State("LUT_WAIT"):
                    with m.If(l1_done & l2_done): m.next = "DONE"
                with m.State("DONE"):
                    m.d.sync += [c_done.eq(1), c_busy.eq(0)]; m.next = "IDLE"

            # ================================================================
            # 2. UPGRADE #1: 3-STAGE PIPELINED 1 cyc/inst SCALAR ALU (IF->RR->EX/WB)
            #    WITH RAW HAZARD BYPASS & UPGRADE #2 DUAL-READ LERP OP_ACT!
            #    Ports: 0..17=z_arr, 18..53=r_mem(W)/k_arr(R), 54..75=l1_out, 76..79=l2_out,
            #           80..91=m0_out, 92..97=m1_out, 98..101=mlp_in, 102..104=q/px/py_pos,
            #           105..108=u_in[s*4+0..3], 109..111=y_out[s*3+0..2], 112..129=zc_arr[0..17]!
            # ================================================================
            pc = Signal(10); ret_pc = Signal(10); smp = Signal(11)
            m.d.comb += [self.pc_out.eq(pc), self.sample_cnt.eq(smp)]

            # Pipeline regs: RR stage (ir_rr, pc_rr) and EX stage (ir_ex, pc_ex)
            rr_v = Signal(); ir_rr = Signal(32); pc_rr = Signal(10)
            ex_v = Signal(); ir_ex = Signal(32); pc_ex = Signal(10)
            seq_active = Signal()

            # Fields of RR & EX
            rr_fa = ir_rr[12:20]; rr_fb = ir_rr[4:12]
            ex_op = ir_ex[28:32]; ex_dst = ir_ex[20:28]; ex_fa = ir_ex[12:20]; ex_fb = ir_ex[4:12]; ex_aux = ir_ex[0:4]

            # Register file read ports (driven in RR!)
            m.d.comb += [
                rg_rp_a.addr.eq(Mux(seq_active, rr_fa, self.rg_raddr)),
                rg_rp_b.addr.eq(rr_fb),
                self.rg_rdata.eq(rg_rp_a.data),
            ]
            # Writeback forwarding signals (1-cycle RAW hazard bypass!)
            ex_wb_en = Signal(); ex_wb_dst = Signal(8); ex_wb_data = Signal(signed(32))
            ex_commit = Signal()
            m.d.comb += [ex_wb_en.eq(0), ex_wb_dst.eq(ex_dst), ex_wb_data.eq(0), ex_commit.eq(0)]

            # Bypassed operands available in EX!
            prev_we = Signal(); prev_dst = Signal(8); prev_data = Signal(signed(32))
            ex_a = Signal(signed(32)); ex_b = Signal(signed(32))
            m.d.comb += [
                ex_a.eq(Mux(prev_we & (prev_dst == ex_fa), prev_data, rg_rp_a.data)),
                ex_b.eq(Mux(prev_we & (prev_dst == ex_fb), prev_data, rg_rp_b.data)),
            ]

            # Activation LUT dual-read address (Upgrade #2: signed(33) exact [-8,+8]!)
            ac_x33 = Signal(signed(33))
            m.d.comb += ac_x33.eq(ex_a + (8 << 27))
            ac_idx = Signal(8); ac_frac = Signal(16)
            with m.If(ac_x33 <= 0):
                m.d.comb += [ac_idx.eq(0), ac_frac.eq(0)]
            with m.Elif(ac_x33 >= (255 << 23)):
                m.d.comb += [ac_idx.eq(255), ac_frac.eq(0)]
            with m.Else():
                m.d.comb += [ac_idx.eq(ac_x33[23:31]), ac_frac.eq(ac_x33[7:23])]
            m.d.comb += [
                ac_a_rp.addr.eq((ex_aux[:2] << 8) | ac_idx),
                ac_b_rp.addr.eq((ex_aux[:2] << 8) | (ac_idx + (ac_idx < 255))),
            ]
            ac_v0_r = Signal(signed(32)); ac_v1_r = Signal(signed(32)); ac_fr_r = Signal(16)

            # LDR port read mux (ui_rp driven from RR so data is valid in EX!)
            ldr_val = Signal(signed(32))
            m.d.comb += [ldr_val.eq(0), ui_rp.addr.eq((smp << 2) | (rr_fb - 105)[:2])]
            with m.If(ex_fb < 18): m.d.comb += ldr_val.eq(z_arr[ex_fb[:5]])
            with m.Elif(ex_fb < 54): m.d.comb += ldr_val.eq(k_arr[(ex_fb - 18)[:6]])
            with m.Elif(ex_fb < 76): m.d.comb += ldr_val.eq(l1_out[(ex_fb - 54)[:5]])
            with m.Elif(ex_fb < 80): m.d.comb += ldr_val.eq(l2_out[(ex_fb - 76)[:2]])
            with m.Elif(ex_fb < 92): m.d.comb += ldr_val.eq(m0_out[(ex_fb - 80)[:4]])
            with m.Elif(ex_fb < 98): m.d.comb += ldr_val.eq(m1_out[(ex_fb - 92)[:3]])
            with m.Elif((ex_fb >= 105) & (ex_fb < 109)): m.d.comb += ldr_val.eq(ui_rp.data)
            with m.Elif((ex_fb >= 112) & (ex_fb < 130)): m.d.comb += ldr_val.eq(zc_arr[(ex_fb - 112)[:5]])

            # Default memory write ports
            # uc_rp.addr tracks pc_rr + 1 in RUN/stall states so uc_rp.data is ALWAYS uc[pc_rr + 1]!
            uc_addr_mux = Signal(10)
            m.d.comb += [
                uc_addr_mux.eq(pc),
                rg_wp.en.eq(Mux(seq_active, ex_wb_en, self.rg_we)),
                rg_wp.addr.eq(Mux(seq_active, ex_wb_dst, self.rg_addr)),
                rg_wp.data.eq(Mux(seq_active, ex_wb_data, self.rg_wdata)),
                r_wp.en.eq(core_r_we), r_wp.addr.eq(core_r_addr), r_wp.data.eq(core_r_data),
                yo_wp.en.eq(0), yo_wp.addr.eq(0), yo_wp.data.eq(0),
                uc_rp.addr.eq(uc_addr_mux),
                seq_active.eq(0),
            ]

            with m.If(ex_commit):
                m.d.sync += [prev_we.eq(ex_wb_en), prev_dst.eq(ex_wb_dst), prev_data.eq(ex_wb_data)]

            with m.FSM(name="seq_fsm"):
                with m.State("IDLE"):
                    m.d.sync += [self.done.eq(0), rr_v.eq(0), ex_v.eq(0), prev_we.eq(0)]
                    with m.If(self.start):
                        with m.If(self.run_mode == 1):
                            m.d.comb += [c_start.eq(1), c_cmd.eq(self.core_cmd)]
                            m.next = "DIRECT_WAIT"
                        with m.Else():
                            m.d.sync += [pc.eq(0), smp.eq(0)]
                            m.next = "FLUSH"
                with m.State("DIRECT_WAIT"):
                    with m.If(c_done):
                        m.d.sync += self.done.eq(1); m.next = "IDLE"
                with m.State("FLUSH"):
                    # uc_rp.addr = pc (new_pc) -> valid uc[new_pc] in PRIME
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc)]
                    m.d.sync += [rr_v.eq(0), ex_v.eq(0), prev_we.eq(0), pc_rr.eq(pc)]
                    m.next = "PRIME"
                with m.State("PRIME"):
                    # uc_rp.data == uc[new_pc]; drive uc_rp.addr = new_pc + 1 for PRIME2
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 1)]
                    m.d.sync += [ir_rr.eq(uc_rp.data), rr_v.eq(1), ex_v.eq(0)]
                    m.next = "PRIME2"
                with m.State("PRIME2"):
                    # ir_rr == uc[new_pc], uc_rp.data == uc[new_pc+1]; drive new_pc + 2
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 2)]
                    m.d.sync += [ir_ex.eq(ir_rr), pc_ex.eq(pc_rr), ex_v.eq(rr_v), ir_rr.eq(uc_rp.data), pc_rr.eq(pc_rr + 1), rr_v.eq(1)]
                    m.next = "RUN"
                with m.State("RUN"):
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 1)]
                    def advance_pipe():
                        m.d.comb += [ex_commit.eq(1), uc_addr_mux.eq(pc_rr + 2)]
                        m.d.sync += [ir_ex.eq(ir_rr), pc_ex.eq(pc_rr), ex_v.eq(rr_v), ir_rr.eq(uc_rp.data), pc_rr.eq(pc_rr + 1), rr_v.eq(1)]

                    def flush_to(new_pc):
                        m.d.sync += [pc.eq(new_pc), rr_v.eq(0), ex_v.eq(0), prev_we.eq(0)]
                        m.next = "FLUSH"

                    with m.If(~ex_v):
                        advance_pipe()
                    with m.Elif(ex_op == 0):  # HALT
                        with m.If(smp + 1 >= self.n_samples):
                            m.d.sync += [self.done.eq(1), prev_we.eq(0)]; m.next = "IDLE"
                        with m.Else():
                            m.d.sync += [smp.eq(smp + 1)]
                            flush_to(0)
                    with m.Elif(ex_op == 12):  # CALL
                        m.d.sync += ret_pc.eq(pc_ex + 1)
                        flush_to((ex_aux[:2] << 8) | ex_dst)
                    with m.Elif(ex_op == 13):  # RET
                        flush_to(ret_pc)
                    with m.Elif(ex_op == 14):  # JMP
                        flush_to((ex_aux[:2] << 8) | ex_dst)
                    with m.Elif(ex_op == 15):  # DECSKP
                        with m.If((smp & ex_fb) != 0):
                            flush_to(pc_ex + ex_dst)
                        with m.Else():
                            advance_pipe()
                    with m.Elif(ex_op == 10):  # CMD / CMD_ASYNC / WAIT_CMD
                        with m.If(ex_aux == 0xF):  # WAIT_CMD
                            with m.If(c_busy):
                                pass
                            with m.Else():
                                advance_pipe()
                        with m.Elif(ex_aux[3]):    # CMD_ASYNC (non-blocking!)
                            m.d.comb += [c_start.eq(1), c_cmd.eq(ex_aux[:3])]
                            advance_pipe()
                        with m.Else():             # Blocking CMD
                            m.d.comb += [c_start.eq(1), c_cmd.eq(ex_aux[:3])]
                            m.next = "CMD_WAIT"
                    with m.Elif(ex_op == 3):   # OP_MUL (2-cyc via idle GL2 lane-0 prod_r[0])
                        m.d.comb += [seq_mul_sel.eq(1), op_a_mul.eq(ex_a), op_b_mul.eq(ex_b)]
                        m.next = "MUL_WB"
                    with m.Elif(ex_op == 4):   # OP_ACT (dual-read lerp via ac_a/ac_b + prod_r[0]!)
                        m.d.sync += ac_fr_r.eq(ac_frac)
                        m.next = "ACT_RD"
                    with m.Else():             # Single-cycle ALU / LDR / STR / MOV!
                        with m.If(ex_op == 1):
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(clip_s32(ex_a + ex_b))]
                        with m.Elif(ex_op == 2):
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(clip_s32(ex_a - ex_b))]
                        with m.Elif(ex_op == 5):
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(Mux(ex_a > ex_b, ex_a, ex_b))]
                        with m.Elif(ex_op == 6):
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(Mux(ex_a < ex_b, ex_a, ex_b))]
                        with m.Elif(ex_op == 7):
                            sh_res = Signal(signed(32))
                            with m.If(ex_aux[0]): m.d.comb += sh_res.eq(clip_s32(ex_a << ex_fb[:5]))
                            with m.Else(): m.d.comb += sh_res.eq(ex_a >> ex_fb[:5])
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(sh_res)]
                        with m.Elif(ex_op == 8):   # LDR
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(ldr_val)]
                        with m.Elif(ex_op == 11):  # MOV
                            m.d.comb += [ex_wb_en.eq(1), ex_wb_data.eq(ex_a)]
                        with m.Elif(ex_op == 9):   # STR
                            with m.If(ex_dst < 18): m.d.sync += z_arr[ex_dst[:5]].eq(ex_a)
                            with m.Elif(ex_dst < 54): m.d.comb += [r_wp.en.eq(1), r_wp.addr.eq((ex_dst - 18)[:6]), r_wp.data.eq(ex_a)]
                            with m.Elif((ex_dst >= 98) & (ex_dst < 102)): m.d.sync += mlp_in[(ex_dst - 98)[:2]].eq(clip_s16(ex_a))
                            with m.Elif(ex_dst == 102): m.d.sync += q_pos_r.eq(ex_a[:24])
                            with m.Elif(ex_dst == 103): m.d.sync += px_pos_r.eq(ex_a[:22])
                            with m.Elif(ex_dst == 104): m.d.sync += py_pos_r.eq(ex_a[:22])
                            with m.Elif((ex_dst >= 109) & (ex_dst < 112)):
                                m.d.comb += [yo_wp.en.eq(1), yo_wp.addr.eq(smp * 3 + (ex_dst - 109)[:2]), yo_wp.data.eq(ex_a)]
                            with m.Elif((ex_dst >= 112) & (ex_dst < 130)):
                                m.d.sync += zc_arr[(ex_dst - 112)[:5]].eq(ex_a)
                        advance_pipe()
                with m.State("MUL_WB"):
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 2), ex_commit.eq(1), ex_wb_en.eq(1), ex_wb_data.eq(clip_s32((prod_r[0] + (1 << 26)) >> 27))]
                    m.d.sync += [ir_ex.eq(ir_rr), pc_ex.eq(pc_rr), ex_v.eq(rr_v), ir_rr.eq(uc_rp.data), pc_rr.eq(pc_rr + 1), rr_v.eq(1)]
                    m.next = "RUN"
                with m.State("ACT_RD"):
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 1), seq_mul_sel.eq(1), op_a_mul.eq(ac_b_rp.data - ac_a_rp.data), op_b_mul.eq(ac_fr_r)]
                    m.d.sync += ac_v0_r.eq(ac_a_rp.data)
                    m.next = "ACT_WB"
                with m.State("ACT_WB"):
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 2), ex_commit.eq(1), ex_wb_en.eq(1), ex_wb_data.eq(clip_s32(ac_v0_r + ((prod_r[0] + 0x8000) >> 16)))]
                    m.d.sync += [ir_ex.eq(ir_rr), pc_ex.eq(pc_rr), ex_v.eq(rr_v), ir_rr.eq(uc_rp.data), pc_rr.eq(pc_rr + 1), rr_v.eq(1)]
                    m.next = "RUN"
                with m.State("CMD_WAIT"):
                    m.d.comb += [seq_active.eq(1), uc_addr_mux.eq(pc_rr + 1)]
                    with m.If(c_done):
                        m.d.comb += [ex_commit.eq(1), uc_addr_mux.eq(pc_rr + 2)]
                        m.d.sync += [ir_ex.eq(ir_rr), pc_ex.eq(pc_rr), ex_v.eq(rr_v), ir_rr.eq(uc_rp.data), pc_rr.eq(pc_rr + 1), rr_v.eq(1)]
                        m.next = "RUN"

            return m

    dut = EBAZPhAutoV2()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.n_samples, dut.run_mode, dut.core_cmd, dut.h_half,
            dut.a11, dut.a12, dut.a21, dut.a22,
            dut.m_we, dut.m_lane, dut.m_addr, dut.m_data,
            dut.l1_we, dut.l1_addr, dut.l1_data,
            dut.l2_we, dut.l2_addr, dut.l2_data,
            dut.sl_we, dut.sl_addr, dut.sl_data,
            dut.m0w_we, dut.m0w_lane, dut.m0w_addr, dut.m0w_data,
            dut.m0b_we, dut.m0b_addr, dut.m0b_data,
            dut.m1w_we, dut.m1w_lane, dut.m1w_addr, dut.m1w_data,
            dut.m1b_we, dut.m1b_addr, dut.m1b_data,
            dut.uc_we, dut.uc_addr, dut.uc_data,
            dut.rg_we, dut.rg_addr, dut.rg_wdata, dut.rg_raddr, dut.rg_rdata,
            dut.ac_we, dut.ac_sel, dut.ac_addr, dut.ac_data,
            dut.ui_we, dut.ui_addr, dut.ui_data,
            dut.yo_raddr, dut.yo_rdata,
            dut.done, dut.sample_cnt, dut.pc_out,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {"rtlil_lines": len(text.splitlines())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_ph_auto_v2_core")
    ap.add_argument("--out", default="/tmp/ebaz_ph_auto_v2_core.il")
    args = ap.parse_args()
    info = emit_ph_auto_v2_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
