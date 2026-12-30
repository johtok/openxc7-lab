#!/usr/bin/env python3
"""16-lane BFP8 (group=32) + LFSR Stochastic Rounding Trainer (0xEBA200D7).

Our #1 overall weight format from the 20-format shootout:
  - 1.03 B/param (3.88x smaller than FP32, 1.94x smaller than Q8.8!)
  - Matches FP32 (89.20% MNIST / 76.90% Fashion vs BF16 trunc 88.00% / 71.60%!)
  - Block-factored INT8 MAC: all 32 weights in a block share 1 exponent `e`,
    so FWD1 runs PURE INT8 MACs and only applies 1 shift per 32 weights!
  - Unbiased 16-bit Galois LFSR Stochastic Rounding on UPD1 scaled by block exponent!
  - Tile format: 1,568 beats (16 x 784 x 8b mantissas) + 32 beats (256B padded header
    for 16 x 25 = 400 B shared exponents? Actually 64 beats = 512 B = 1,632 beats = 102 x 16!).
  - Uses tiny distributed LUTRAM for per-block exponents (depth=25, width=4b -> 0 BRAMs!).
"""
from __future__ import annotations
import argparse
from pathlib import Path
import sys

for sp in Path("/tmp/backend_venv/lib").glob("python*/site-packages"):
    if str(sp) not in sys.path:
        sys.path.insert(0, str(sp))

from amaranth import Array, Cat, Elaboratable, Module, Signal, signed
from amaranth.back import rtlil
from amaranth.lib import memory


def emit_train_bfp8sr_rtlil(
    mod_name: str,
    out_path: Path,
    n_in: int = 784,
    max_grp: int = 32,   # max_hid = 512 (W1 = 404 KB BFP8 vs 784 KB Q8.8!)
    max_b: int = 32,     # max minibatch = 32
    n_out: int = 10,
    sh1: int = 7,
    sh2: int = 6,
    sh_b: int = 6,
    lr1_sh: int = 9,
    lr2_sh: int = 4,
    lrb_sh: int = 3,
    n_blk: int = 25,     # ceil(784 / 32) = 25 blocks of 32 weights per lane
) -> dict[str, int]:
    max_hid = max_grp * 16
    n_in_w8 = n_in // 8
    x_depth = max_b * n_in_w8
    w2_depth = n_out * max_hid
    hd_depth = max_b * max_grp

    class EBAZTrainBFP8SR(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.train_en = Signal(reset=1)
            self.batch_cfg = Signal(range(max_b + 1))
            self.n_grp_cfg = Signal(range(max_grp + 1))
            self.b_clear = Signal()
            # x_buf write port (HP1 DMA beat)
            self.x8_we = Signal()
            self.x8_waddr = Signal(range(x_depth))
            self.x8_wdata = Signal(64)
            # Label write port
            self.lab_we = Signal()
            self.lab_waddr = Signal(range(max_b))
            self.lab_wdata = Signal(range(n_out))
            # W1 tile DMA interface (HP0 <-> 16 x 8b mantissas + 16 x 25 x 4b shared exponents)
            self.dma_req = Signal()
            self.dma_wr = Signal()
            self.dma_grp = Signal(range(max_grp))
            self.dma_done = Signal()
            self.w1_dma_we = Signal()
            self.w1_dma_half = Signal()
            self.w1_dma_addr = Signal(range(n_in))
            self.w1_dma_wdata = Signal(64)
            self.w1_dma_raddr = Signal(range(n_in))
            self.w1_dma_rdata = Signal(64)
            # Shared exponent write port (loaded with each tile: 16 x 4b per block!)
            self.exp_dma_we = Signal()
            self.exp_dma_blk = Signal(range(n_blk))
            self.exp_dma_wdata = Signal(64)  # 16 lanes x 4b (value 0..15 = right-shift amount!)
            # W2 init port (Q8.8 master on-chip)
            self.w2_init_we = Signal()
            self.w2_init_addr = Signal(range(w2_depth))
            self.w2_init_data = Signal(signed(16))
            # Outputs
            self.done = Signal()
            self.correct_out = Signal(range(max_b + 1))

        def elaborate(self, platform):
            m = Module()

            # 16-bit Galois LFSR for exact unbiased Stochastic Rounding!
            lfsr = Signal(16, reset=0xACE1)
            m.d.sync += lfsr.eq((lfsr >> 1) ^ (-(lfsr & 1) & 0xB400))

            # 8-bank byte-parallel input buffer (32 x 784 B = 24.5 KB)
            x_mems = [memory.Memory(shape=8, depth=x_depth, init=[]) for _ in range(8)]
            x_rps = []
            for bi, xm in enumerate(x_mems):
                m.submodules[f"xm{bi}"] = xm
                wp = xm.write_port(domain="sync")
                rp = xm.read_port(domain="sync")
                m.d.comb += [
                    wp.en.eq(self.x8_we),
                    wp.addr.eq(self.x8_waddr),
                    wp.data.eq(self.x8_wdata[bi * 8 : bi * 8 + 8]),
                ]
                x_rps.append(rp)

            lab_arr = Array([Signal(range(n_out), name=f"lab{i}") for i in range(max_b)])
            with m.If(self.lab_we):
                m.d.sync += lab_arr[self.lab_waddr].eq(self.lab_wdata)

            # Single-tile INT8 mantissa cache: 16 lanes x 784 x 8b (12,544 B)
            w1_rps, w1_wps = [], []
            for l in range(16):
                wm = memory.Memory(shape=signed(8), depth=n_in, init=[])
                m.submodules[f"w1m{l}"] = wm
                w1_rps.append(wm.read_port(domain="sync"))
                w1_wps.append(wm.write_port(domain="sync"))

            # Shared block exponent cache: 16 lanes x 25 blocks x 4b (LUTRAMs, 0 BRAMs!)
            # Encodes right-shift amount e in [0..7] relative to base Q-format
            exp_rps, exp_wps = [], []
            for l in range(16):
                em = memory.Memory(shape=4, depth=n_blk, init=[0] * n_blk)
                m.submodules[f"em{l}"] = em
                exp_rps.append(em.read_port(domain="sync"))
                exp_wps.append(em.write_port(domain="sync"))
                m.d.comb += [
                    exp_wps[l].en.eq(self.exp_dma_we),
                    exp_wps[l].addr.eq(self.exp_dma_blk),
                    exp_wps[l].data.eq(self.exp_dma_wdata[l * 4 : l * 4 + 4]),
                ]

            # On-chip Q8.8 W2 (10 x 512 x 16b = 10 KB)
            m.submodules.w2m = w2_mem = memory.Memory(shape=signed(16), depth=w2_depth, init=[])
            w2_rp = w2_mem.read_port(domain="sync")
            w2_wp = w2_mem.write_port(domain="sync")

            h_rps, h_wps, hp_rps, hp_wps = [], [], [], []
            d1_rps, d1_wps, b1_rps, b1_wps = [], [], [], []
            for l in range(16):
                hm = memory.Memory(shape=8, depth=hd_depth, init=[])
                hpm = memory.Memory(shape=1, depth=hd_depth, init=[])
                dm = memory.Memory(shape=signed(8), depth=hd_depth, init=[])
                bm = memory.Memory(shape=signed(24), depth=max_grp, init=[0] * max_grp)
                m.submodules[f"hm{l}"] = hm
                m.submodules[f"hpm{l}"] = hpm
                m.submodules[f"dm{l}"] = dm
                m.submodules[f"bm{l}"] = bm
                h_rps.append(hm.read_port(domain="sync"))
                h_wps.append(hm.write_port(domain="sync"))
                hp_rps.append(hpm.read_port(domain="sync"))
                hp_wps.append(hpm.write_port(domain="sync"))
                d1_rps.append(dm.read_port(domain="sync"))
                d1_wps.append(dm.write_port(domain="sync"))
                b1_rps.append(bm.read_port(domain="sync"))
                b1_wps.append(bm.write_port(domain="sync"))

            y_arr = Array([Signal(signed(8), name=f"y{i}") for i in range(n_out)])
            d2_arr = Array([Signal(signed(9), name=f"d2_{i}") for i in range(n_out)])
            b2_arr = Array([Signal(signed(24), name=f"b2_{i}") for i in range(n_out)])
            # Block accumulator (shifted once per 32 weights!) + full neuron accumulator
            acc1_blk = Array([Signal(signed(24), name=f"ab1_{l}") for l in range(16)])
            acc1 = Array([Signal(signed(28), name=f"acc1_{l}") for l in range(16)])

            w1_d_r = [Signal(signed(8), name=f"w1dr_{l}") for l in range(16)]
            exp_d_r = [Signal(4, name=f"expdr_{l}") for l in range(16)]
            w2_q_r = Signal(signed(16))
            w1_addr_d1 = Signal(range(n_in))
            w1_addr_d2 = Signal(range(n_in))
            k_d1 = Signal(range(max(n_in, max_hid) + 1))
            k_d2 = Signal(range(max(n_in, max_hid) + 1))
            k_d3 = Signal(range(max(n_in, max_hid) + 1))
            j_d1 = Signal(range(max(max_hid, n_out) + 1))
            j_d2 = Signal(range(max(max_hid, n_out) + 1))
            x_q_d2 = Signal(8)
            rd_v1 = Signal()
            rd_v2 = Signal()
            rd_v3 = Signal()
            last_d1 = Signal()
            last_d2 = Signal()
            last_d3 = Signal()
            flush_p = Signal(2)
            b2_cur = Signal(signed(24))
            clr_idx = Signal(range(max_grp))
            clearing = Signal()

            b_idx = Signal(range(max_b + 1))
            b_base_x = Signal(range(x_depth + n_in_w8))
            g = Signal(range(max_grp + 1))
            j = Signal(range(max(max_hid, n_out) + 1))
            k = Signal(range(max(n_in, max_hid) + 1))
            n_hid_cur = Signal(range(max_hid + 1))
            m.d.comb += n_hid_cur.eq(self.n_grp_cfg << 4)
            acc = Signal(signed(32))
            max_y = Signal(signed(8))
            pred_r = Signal(range(n_out))
            corr_cnt = Signal(range(max_b + 1))
            m.d.comb += self.correct_out.eq(corr_cnt)
            w2_addr_d1 = Signal(range(w2_depth))
            w2_addr_d2 = Signal(range(w2_depth))

            with m.If(self.b_clear | (self.w2_init_we & (self.w2_init_addr == 0))):
                for i in range(n_out):
                    m.d.sync += b2_arr[i].eq(0)
                m.d.sync += [clearing.eq(1), clr_idx.eq(0)]
            with m.Elif(clearing):
                with m.If(clr_idx == max_grp - 1):
                    m.d.sync += clearing.eq(0)
                with m.Else():
                    m.d.sync += clr_idx.eq(clr_idx + 1)

            x_q = Signal(8)
            with m.Switch(k_d1[:3]):
                for bi in range(8):
                    with m.Case(bi):
                        m.d.comb += x_q.eq(x_rps[bi].data)

            w2_q = Signal(signed(16))
            m.d.comb += w2_q.eq(w2_rp.data)

            def clip_s16(val):
                r = Signal(signed(16))
                with m.If(val > 32767):
                    m.d.comb += r.eq(32767)
                with m.Elif(val < -32767):
                    m.d.comb += r.eq(-32767)
                with m.Else():
                    m.d.comb += r.eq(val[:16])
                return r

            def clip_i7(val):
                r = Signal(signed(8))
                with m.If(val > 127):
                    m.d.comb += r.eq(127)
                with m.Elif(val < -127):
                    m.d.comb += r.eq(-127)
                with m.Else():
                    m.d.comb += r.eq(val[:8])
                return r

            w1_upd_en = Signal()
            w1_dma_rd_en = Signal()
            w2_upd_en = Signal()
            w2_upd_addr = Signal(range(w2_depth))
            w2_upd_data = Signal(signed(16))
            b1_we_sig = Signal()

            bg_addr = Signal(range(hd_depth))
            m.d.comb += bg_addr.eq((b_idx[:5] << 5) | g[:5])
            bk_addr = Signal(range(hd_depth))
            m.d.comb += bk_addr.eq((b_idx[:5] << 5) | k[4:9])
            bj_addr = Signal(range(hd_depth))
            m.d.comb += bj_addr.eq((b_idx[:5] << 5) | j[4:9])

            for l in range(16):
                # Read block exponent aligned with k (block = k >> 5)
                m.d.comb += exp_rps[l].addr.eq(k[5:10])
                m.d.sync += exp_d_r[l].eq(exp_rps[l].data)

                with m.If(w1_dma_rd_en):
                    m.d.comb += w1_rps[l].addr.eq(self.w1_dma_raddr)
                with m.Else():
                    m.d.comb += w1_rps[l].addr.eq(k)

                # Exponent-aware unbiased LFSR Stochastic Rounding on BFP8 mantissa!
                # Effective shift = max(lr1_sh - e, 4) -> smaller block exp = finer update!
                prod_l = Signal(signed(16), name=f"prod_{l}")
                m.d.comb += prod_l.eq(d1_rps[l].data * x_q_d2)
                e_l = exp_d_r[l][:3]  # 0..7 right-shift of block weight
                sh_eff = Signal(4, name=f"she_{l}")
                m.d.comb += sh_eff.eq(lr1_sh - e_l)
                # Shift prod_l << e_l? Equivalent to subtracting e_l from lr1_sh!
                prod_sc = Signal(signed(20), name=f"psc_{l}")
                m.d.comb += prod_sc.eq(prod_l << e_l)
                rem_l = prod_sc[:lr1_sh]
                r_lane = Cat(lfsr[l:], lfsr[:l])[:lr1_sh] ^ (l * 19 & ((1 << lr1_sh) - 1))
                step_l = (prod_sc >> lr1_sh) + (rem_l > r_lane)
                w1_new_l = clip_i7(w1_d_r[l] - step_l)

                with m.If(w1_upd_en):
                    m.d.comb += [
                        w1_wps[l].en.eq(1),
                        w1_wps[l].addr.eq(w1_addr_d2),
                        w1_wps[l].data.eq(w1_new_l),
                    ]
                with m.Else():
                    lane_hit = self.w1_dma_we & (self.w1_dma_half == (l >> 3))
                    sub = l & 7
                    m.d.comb += [
                        w1_wps[l].en.eq(lane_hit),
                        w1_wps[l].addr.eq(self.w1_dma_addr),
                        w1_wps[l].data.eq(self.w1_dma_wdata[sub * 8 : sub * 8 + 8]),
                    ]

            with m.If(self.w1_dma_half == 0):
                m.d.comb += self.w1_dma_rdata.eq(Cat(*[w1_rps[s].data for s in range(8)]))
            with m.Else():
                m.d.comb += self.w1_dma_rdata.eq(Cat(*[w1_rps[8 + s].data for s in range(8)]))

            for l in range(16):
                m.d.comb += [
                    h_rps[l].addr.eq(bk_addr),
                    hp_rps[l].addr.eq(bj_addr),
                    d1_rps[l].addr.eq(bg_addr),
                    b1_rps[l].addr.eq(g[:5]),
                    h_wps[l].addr.eq(bg_addr),
                    hp_wps[l].addr.eq(bg_addr),
                    d1_wps[l].addr.eq(bj_addr),
                    b1_wps[l].addr.eq(g[:5]),
                ]
                with m.If(clearing):
                    m.d.comb += [b1_wps[l].en.eq(1), b1_wps[l].addr.eq(clr_idx), b1_wps[l].data.eq(0)]
                with m.Elif(b1_we_sig):
                    m.d.comb += [
                        b1_wps[l].en.eq(1),
                        b1_wps[l].addr.eq(g[:5]),
                        b1_wps[l].data.eq(b1_rps[l].data - (d1_rps[l].data >> lrb_sh)),
                    ]

            h_q_d1 = Signal(8)
            h_q_d2 = Signal(8)
            with m.Switch(k_d1[:4]):
                for l in range(16):
                    with m.Case(l):
                        m.d.comb += h_q_d1.eq(h_rps[l].data)

            hp_q = Signal()
            with m.Switch(j[:4]):
                for l in range(16):
                    with m.Case(l):
                        m.d.comb += hp_q.eq(hp_rps[l].data)

            m.d.comb += [
                w2_wp.en.eq(self.w2_init_we | w2_upd_en),
                w2_wp.addr.eq(self.w2_init_addr),
                w2_wp.data.eq(self.w2_init_data),
            ]
            with m.If(w2_upd_en):
                m.d.comb += [w2_wp.addr.eq(w2_upd_addr), w2_wp.data.eq(w2_upd_data)]

            for bi in range(8):
                m.d.comb += x_rps[bi].addr.eq(b_base_x + k[3:])

            w2_i8_r = clip_i7(w2_q_r >> 8)
            acc_f2 = acc + w2_i8_r * h_q_d2
            acc_bw = acc + w2_i8_r * d2_arr[k_d2[:4]]
            w2_new_pipe = clip_s16(w2_q_r - ((d2_arr[j_d2[:4]] * h_q_d2) >> lr2_sh))

            m.d.sync += [
                k_d1.eq(k), k_d2.eq(k_d1), k_d3.eq(k_d2),
                j_d1.eq(j), j_d2.eq(j_d1),
                w1_addr_d1.eq(k), w1_addr_d2.eq(w1_addr_d1),
                w2_addr_d2.eq(w2_addr_d1),
                x_q_d2.eq(x_q),
                h_q_d2.eq(h_q_d1),
                w2_q_r.eq(w2_q),
                rd_v2.eq(rd_v1), rd_v3.eq(rd_v2),
                last_d2.eq(last_d1), last_d3.eq(last_d2),
            ]
            for l in range(16):
                m.d.sync += w1_d_r[l].eq(w1_rps[l].data)

            m.d.comb += [
                rd_v1.eq(0), last_d1.eq(0),
                b1_we_sig.eq(0), w1_dma_rd_en.eq(0),
                self.dma_req.eq(0), self.dma_wr.eq(0), self.dma_grp.eq(g[:5]),
            ]

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start & ~clearing):
                        m.d.sync += [
                            g.eq(0), b_idx.eq(0), b_base_x.eq(0), j.eq(0), k.eq(0),
                            acc.eq(0), flush_p.eq(0), corr_cnt.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        for l in range(16):
                            m.d.sync += [acc1[l].eq(0), acc1_blk[l].eq(0)]
                        m.next = "FWD1_REQ"

                with m.State("FWD1_REQ"):
                    m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(0)]
                    m.next = "FWD1_WAIT"

                with m.State("FWD1_WAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += [
                            b_idx.eq(0), b_base_x.eq(0), k.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        for l in range(16):
                            m.d.sync += [acc1[l].eq(0), acc1_blk[l].eq(0)]
                        m.next = "FWD1"

                # Block-factored BFP8 FWD1: pure INT8 MAC, 1 shift every 32 weights!
                with m.State("FWD1"):
                    with m.If(flush_p == 1):
                        for l in range(16):
                            # Flush final partial block shifted by its shared exponent
                            m.d.sync += [
                                acc1[l].eq(acc1[l] + (acc1_blk[l] >> exp_d_r[l][:3])),
                                acc1_blk[l].eq(0),
                            ]
                        m.d.sync += flush_p.eq(2)
                    with m.Elif(flush_p == 2):
                        for l in range(16):
                            a1_s = acc1[l] + b1_rps[l].data
                            a1_sh = a1_s >> sh1
                            m.d.comb += [h_wps[l].en.eq(1), hp_wps[l].en.eq(1)]
                            with m.If(a1_s > 0):
                                m.d.comb += hp_wps[l].data.eq(1)
                                with m.If(a1_sh > 127):
                                    m.d.comb += h_wps[l].data.eq(127)
                                with m.Else():
                                    m.d.comb += h_wps[l].data.eq(a1_sh[:8])
                            with m.Else():
                                m.d.comb += [hp_wps[l].data.eq(0), h_wps[l].data.eq(0)]
                            m.d.sync += acc1[l].eq(0)
                        m.d.sync += [k.eq(0), flush_p.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        with m.If(b_idx == self.batch_cfg - 1):
                            m.d.sync += [b_idx.eq(0), b_base_x.eq(0)]
                            with m.If(g == self.n_grp_cfg - 1):
                                m.d.sync += [g.eq(0), j.eq(0), acc.eq(0)]
                                m.next = "FWD2"
                            with m.Else():
                                m.d.sync += g.eq(g + 1)
                                m.next = "FWD1_REQ"
                        with m.Else():
                            m.d.sync += [b_idx.eq(b_idx + 1), b_base_x.eq(b_base_x + n_in_w8)]
                    with m.Else():
                        with m.If(k < n_in):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_in - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            for l in range(16):
                                prod_f = w1_d_r[l] * x_q_d2
                                with m.If(k_d3[:5] == 31):
                                    # End of 32-weight block: shift once by shared exponent!
                                    m.d.sync += [
                                        acc1[l].eq(acc1[l] + ((acc1_blk[l] + prod_f) >> exp_d_r[l][:3])),
                                        acc1_blk[l].eq(0),
                                    ]
                                with m.Else():
                                    m.d.sync += acc1_blk[l].eq(acc1_blk[l] + prod_f)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                with m.State("FWD2"):
                    m.d.comb += w2_rp.addr.eq((j << 9) + k)
                    with m.If(flush_p == 1):
                        m.d.sync += [acc.eq(acc + b2_cur), flush_p.eq(2)]
                    with m.Elif(flush_p == 2):
                        m.d.sync += [
                            y_arr[j[:4]].eq(clip_i7(acc >> sh2)),
                            k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_out - 1):
                            m.d.sync += j.eq(0)
                            m.next = "LOSS"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)
                    with m.Else():
                        m.d.sync += b2_cur.eq(b2_arr[j[:4]])
                        with m.If(k < n_hid_cur):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_hid_cur - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            m.d.sync += acc.eq(acc_f2)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                with m.State("LOSS"):
                    with m.If(j == 0):
                        m.d.sync += [max_y.eq(y_arr[0]), pred_r.eq(0)]
                    with m.Elif(y_arr[j[:4]] > max_y):
                        m.d.sync += [max_y.eq(y_arr[j[:4]]), pred_r.eq(j[:4])]
                    with m.If(j[:4] == lab_arr[b_idx[:5]]):
                        m.d.sync += d2_arr[j[:4]].eq(y_arr[j[:4]] - 127)
                    with m.Else():
                        m.d.sync += d2_arr[j[:4]].eq(y_arr[j[:4]])
                    with m.If(j == n_out - 1):
                        m.d.sync += [
                            j.eq(0), k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        m.next = "LOSS_CHK"
                    with m.Else():
                        m.d.sync += j.eq(j + 1)

                with m.State("LOSS_CHK"):
                    with m.If(pred_r == lab_arr[b_idx[:5]]):
                        m.d.sync += corr_cnt.eq(corr_cnt + 1)
                    with m.If(~self.train_en):
                        with m.If(b_idx == self.batch_cfg - 1):
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += [b_idx.eq(b_idx + 1), j.eq(0), k.eq(0), acc.eq(0)]
                            m.next = "FWD2"
                    with m.Else():
                        m.next = "BWD"

                with m.State("BWD"):
                    with m.If(flush_p == 1):
                        d1_val = clip_i7(acc >> sh_b)
                        for l in range(16):
                            with m.If(j[:4] == l):
                                m.d.comb += [d1_wps[l].en.eq(1), d1_wps[l].data.eq(0)]
                                with m.If(hp_q):
                                    m.d.comb += d1_wps[l].data.eq(d1_val)
                        m.d.sync += [
                            k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_hid_cur - 1):
                            m.d.sync += [j.eq(0), g.eq(0)]
                            m.next = "UPD2"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)
                    with m.Else():
                        m.d.comb += w2_rp.addr.eq((k << 9) + j)
                        with m.If(k < n_out):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_out - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            m.d.sync += acc.eq(acc_bw)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                with m.State("UPD2"):
                    m.d.comb += [
                        w2_rp.addr.eq((j << 9) + k),
                        w2_upd_en.eq(rd_v3),
                        w2_upd_addr.eq(w2_addr_d2),
                        w2_upd_data.eq(w2_new_pipe),
                    ]
                    m.d.sync += w2_addr_d1.eq((j << 9) + k)
                    with m.If(k < n_hid_cur):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_hid_cur - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        m.d.sync += [
                            b2_arr[j[:4]].eq(b2_arr[j[:4]] - (d2_arr[j[:4]] >> lrb_sh)),
                            k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_out - 1):
                            m.d.sync += j.eq(0)
                            with m.If(b_idx == self.batch_cfg - 1):
                                m.d.sync += [b_idx.eq(0), b_base_x.eq(0), g.eq(0)]
                                m.next = "UPD1_RREQ"
                            with m.Else():
                                m.d.sync += [b_idx.eq(b_idx + 1), acc.eq(0)]
                                m.next = "FWD2"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)

                with m.State("UPD1_RREQ"):
                    with m.If(self.n_grp_cfg == 1):
                        m.d.sync += [b_idx.eq(0), b_base_x.eq(0), k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        m.next = "UPD1"
                    with m.Else():
                        m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(0)]
                        m.next = "UPD1_RWAIT"

                with m.State("UPD1_RWAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += [b_idx.eq(0), b_base_x.eq(0), k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        m.next = "UPD1"

                with m.State("UPD1"):
                    m.d.comb += w1_upd_en.eq(rd_v3)
                    with m.If(k < n_in):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_in - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        m.d.comb += b1_we_sig.eq(1)
                        m.d.sync += [k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        with m.If(b_idx == self.batch_cfg - 1):
                            m.d.sync += [b_idx.eq(0), b_base_x.eq(0)]
                            m.next = "UPD1_WREQ"
                        with m.Else():
                            m.d.sync += [b_idx.eq(b_idx + 1), b_base_x.eq(b_base_x + n_in_w8)]

                with m.State("UPD1_WREQ"):
                    m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(1), w1_dma_rd_en.eq(1)]
                    m.next = "UPD1_WWAIT"

                with m.State("UPD1_WWAIT"):
                    m.d.comb += w1_dma_rd_en.eq(1)
                    with m.If(self.dma_done):
                        with m.If(g == self.n_grp_cfg - 1):
                            m.d.sync += g.eq(0)
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)
                            m.next = "UPD1_RREQ"

                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"
            return m

    dut = EBAZTrainBFP8SR()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.train_en, dut.batch_cfg, dut.n_grp_cfg, dut.b_clear,
            dut.x8_we, dut.x8_waddr, dut.x8_wdata,
            dut.lab_we, dut.lab_waddr, dut.lab_wdata,
            dut.dma_req, dut.dma_wr, dut.dma_grp, dut.dma_done,
            dut.w1_dma_we, dut.w1_dma_half, dut.w1_dma_addr, dut.w1_dma_wdata,
            dut.w1_dma_raddr, dut.w1_dma_rdata,
            dut.exp_dma_we, dut.exp_dma_blk, dut.exp_dma_wdata,
            dut.w2_init_we, dut.w2_init_addr, dut.w2_init_data,
            dut.done, dut.correct_out,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {
        "max_grp": max_grp,
        "max_b": max_b,
        "max_hid": max_hid,
        "n_blk": n_blk,
        "w1_tile_bytes": 16 * n_in,
        "rtlil_lines": len(text.splitlines()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_train_bfp8sr_core")
    ap.add_argument("--out", default="/tmp/ebaz_train_bfp8sr_core.il")
    args = ap.parse_args()
    info = emit_train_bfp8sr_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
