#!/usr/bin/env python3
"""16-lane DDR3-Weight-Streaming Q8.8 FWD+BWD+SGD Trainer in Amaranth HDL (0xEBA200D3).

Breaks the XC7Z010's 270 KB BRAM ceiling!
  - Constant PL footprint for ANY n_hid = 16 * n_grp (up to MAX_GRP=16 -> n_hid=256,
    406 KB Q8.8 weights = 1.5x LARGER than ALL BRAM on the entire XC7Z010!)
  - On-chip cache holds ONLY 1 tile of 16 hidden neurons:
      W1 tile: 16 x 784 x 16b = 25,088 B (~8 RAMB36E1)
      W2:      10 x 256 x 16b =  5,120 B (~2 RAMB36E1)
      h / hp / d1 / b1: 16 banked tiny memories (depth=MAX_GRP=16, LUTRAMs!)
  - Autonomous tile DMA handshake with wrapper's HP0 64-bit AXI3 engine:
      FWD1 loop (g=0..n_grp-1): dma_req(read, g) -> 16-lane pipelined FWD1
      FWD2 -> LOSS -> BWD -> UPD2 (all on-chip W2)
      UPD1 loop (g=0..n_grp-1): dma_req(read, g) -> 16-lane pipelined UPD1 -> dma_req(write, g)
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


def emit_train_ddr_rtlil(
    mod_name: str,
    out_path: Path,
    n_in: int = 784,
    max_grp: int = 16,   # max_hid = 16 * 16 = 256 (406 KB Q8.8 > 270 KB BRAM!)
    n_out: int = 10,
    sh1: int = 7,
    sh2: int = 6,
    sh_b: int = 6,
    lr1_sh: int = 5,
    lr2_sh: int = 4,
    lrb_sh: int = 3,
) -> dict[str, int]:
    max_hid = max_grp * 16
    n_in_w8 = n_in // 8
    w2_depth = n_out * max_hid

    class EBAZTrainDDR(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.train_en = Signal(reset=1)
            self.label = Signal(range(n_out))
            self.n_grp_cfg = Signal(range(max_grp + 1))  # runtime 1..max_grp
            self.b_clear = Signal()                       # pulse to zero b1/b2
            # 8-byte parallel x write port (HP1 DMA beat)
            self.x8_we = Signal()
            self.x8_waddr = Signal(range(n_in_w8))
            self.x8_wdata = Signal(64)
            # W1 tile DMA interface (HP0 <-> 16 W1 lanes)
            self.dma_req = Signal()
            self.dma_wr = Signal()                        # 0=read DDR3->W1, 1=write W1->DDR3
            self.dma_grp = Signal(range(max_grp))
            self.dma_done = Signal()
            # Wrapper writes/reads 4 lanes at a time (64b = 4 x int16!)
            self.w1_dma_we = Signal()
            self.w1_dma_q = Signal(2)                     # 0..3 -> lanes q*4 .. q*4+3
            self.w1_dma_addr = Signal(range(n_in))
            self.w1_dma_wdata = Signal(64)
            self.w1_dma_raddr = Signal(range(n_in))
            self.w1_dma_rdata = Signal(64)
            # W2 init port (addr==0 clears b1/b2 too!)
            self.w2_init_we = Signal()
            self.w2_init_addr = Signal(range(w2_depth))
            self.w2_init_data = Signal(signed(16))
            self.done = Signal()
            self.pred = Signal(range(n_out))

        def elaborate(self, platform):
            m = Module()

            # 8-bank byte-parallel input buffer (98 x 8b each)
            x_mems = [memory.Memory(shape=8, depth=n_in_w8, init=[]) for _ in range(8)]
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

            # Single-tile W1 cache: 16 lanes x 784 x 16b (25,088 B = ~8 RAMB36E1!)
            w1_rps, w1_wps = [], []
            for l in range(16):
                wm = memory.Memory(shape=signed(16), depth=n_in, init=[])
                m.submodules[f"w1m{l}"] = wm
                w1_rps.append(wm.read_port(domain="sync"))
                w1_wps.append(wm.write_port(domain="sync"))

            # On-chip W2 (10 x 256 x 16b = 5,120 B = ~2 RAMB36E1!)
            m.submodules.w2m = w2_mem = memory.Memory(shape=signed(16), depth=w2_depth, init=[])
            w2_rp = w2_mem.read_port(domain="sync")
            w2_wp = w2_mem.write_port(domain="sync")

            # Banked tiny memories for h/hp/d1/b1 (16 banks x max_grp deep -> LUTRAMs, zero FF bloat!)
            h_rps, h_wps, hp_rps, hp_wps = [], [], [], []
            d1_rps, d1_wps, b1_rps, b1_wps = [], [], [], []
            for l in range(16):
                hm = memory.Memory(shape=8, depth=max_grp, init=[])
                hpm = memory.Memory(shape=1, depth=max_grp, init=[])
                dm = memory.Memory(shape=signed(8), depth=max_grp, init=[])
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
            acc1 = Array([Signal(signed(28), name=f"acc1_{l}") for l in range(16)])

            # Pipeline regs
            w1_d_r = [Signal(signed(16), name=f"w1dr_{l}") for l in range(16)]
            w2_q_r = Signal(signed(16))
            w1_addr_d1 = Signal(range(n_in))
            w1_addr_d2 = Signal(range(n_in))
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

            g = Signal(range(max_grp + 1))
            j = Signal(range(max(max_hid, n_out) + 1))
            k = Signal(range(max(n_in, max_hid) + 1))
            n_hid_cur = Signal(range(max_hid + 1))
            m.d.comb += n_hid_cur.eq(self.n_grp_cfg << 4)
            acc = Signal(signed(32))
            max_y = Signal(signed(8))
            k_d1 = Signal(range(max(n_in, max_hid) + 1))
            k_d2 = Signal(range(max(n_in, max_hid) + 1))
            j_d1 = Signal(range(max(max_hid, n_out) + 1))
            j_d2 = Signal(range(max(max_hid, n_out) + 1))
            w2_addr_d1 = Signal(range(w2_depth))
            w2_addr_d2 = Signal(range(w2_depth))

            # Clear b1/b2 on w2_init_we & addr==0 OR explicit b_clear pulse
            with m.If(self.b_clear | (self.w2_init_we & (self.w2_init_addr == 0))):
                for i in range(n_out):
                    m.d.sync += b2_arr[i].eq(0)
                m.d.sync += [clearing.eq(1), clr_idx.eq(0)]
            with m.Elif(clearing):
                with m.If(clr_idx == max_grp - 1):
                    m.d.sync += clearing.eq(0)
                with m.Else():
                    m.d.sync += clr_idx.eq(clr_idx + 1)

            # Selected x byte aligned to d1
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
            h_we_sig = Signal()
            d1_we_sig = Signal()
            b1_we_sig = Signal()

            # W1 lane read mux (either DMA writeback read or compute read)
            for l in range(16):
                m.d.comb += w1_rps[l].addr.eq(self.w1_dma_raddr if False else k)
                with m.If(w1_dma_rd_en):
                    m.d.comb += w1_rps[l].addr.eq(self.w1_dma_raddr)
                with m.Else():
                    m.d.comb += w1_rps[l].addr.eq(k)

                # W1 lane write mux: UPD1 (all 16 lanes) OR DMA read (4 lanes per beat)
                w1_new_l = clip_s16(w1_d_r[l] - ((d1_rps[l].data * x_q_d2) >> lr1_sh))
                with m.If(w1_upd_en):
                    m.d.comb += [
                        w1_wps[l].en.eq(1),
                        w1_wps[l].addr.eq(w1_addr_d2),
                        w1_wps[l].data.eq(w1_new_l),
                    ]
                with m.Else():
                    lane_hit = self.w1_dma_we & (self.w1_dma_q == (l >> 2))
                    sub = l & 3
                    m.d.comb += [
                        w1_wps[l].en.eq(lane_hit),
                        w1_wps[l].addr.eq(self.w1_dma_addr),
                        w1_wps[l].data.eq(self.w1_dma_wdata[sub * 16 : sub * 16 + 16]),
                    ]

            # 64-bit DMA readback mux (4 lanes selected by w1_dma_q, zero sign-extension bug via Cat!)
            with m.Switch(self.w1_dma_q):
                for q in range(4):
                    with m.Case(q):
                        m.d.comb += self.w1_dma_rdata.eq(
                            Cat(
                                w1_rps[q * 4 + 0].data,
                                w1_rps[q * 4 + 1].data,
                                w1_rps[q * 4 + 2].data,
                                w1_rps[q * 4 + 3].data,
                            )
                        )

            # Banked h / hp / d1 / b1 addressing
            # Note: h_idx = {k[3:0] = lane, k[7:4] = grp}
            h_lane_d2 = k_d2[:4]
            h_grp_rd = k[4:]
            j_lane = j[:4]
            j_grp = j[4:]
            k_d2_lane = k_d2[:4]
            k_d2_grp = k_d2[4:]
            for l in range(16):
                m.d.comb += [
                    h_rps[l].addr.eq(k_d2_grp if False else h_grp_rd),
                    hp_rps[l].addr.eq(j_grp),
                    d1_rps[l].addr.eq(g[:4]),
                    b1_rps[l].addr.eq(g[:4]),
                    # Write ports
                    h_wps[l].addr.eq(g[:4]),
                    hp_wps[l].addr.eq(g[:4]),
                    d1_wps[l].addr.eq(j_grp),
                    b1_wps[l].addr.eq(clr_idx if False else g[:4]),
                ]
                with m.If(clearing):
                    m.d.comb += [b1_wps[l].en.eq(1), b1_wps[l].addr.eq(clr_idx), b1_wps[l].data.eq(0)]
                with m.Elif(b1_we_sig):
                    m.d.comb += [
                        b1_wps[l].en.eq(1),
                        b1_wps[l].addr.eq(g[:4]),
                        b1_wps[l].data.eq(b1_rps[l].data - (d1_rps[l].data >> lrb_sh)),
                    ]

            # Read selected h[k_d2] / h[k] and hp[j] from banked memories
            # Align read: k_d1 addresses h_rps (actually read at k, data valid at d1 -> register h_q_d2!)
            h_q_d1 = Signal(8)
            h_q_d2 = Signal(8)
            with m.Switch(k_d1[:4]):
                for l in range(16):
                    with m.Case(l):
                        m.d.comb += h_q_d1.eq(h_rps[l].data)

            hp_q = Signal()
            with m.Switch(j_lane):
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
                m.d.comb += x_rps[bi].addr.eq(k[3:])

            w2_i8_r = clip_i7(w2_q_r >> 8)
            acc_f2 = acc + w2_i8_r * h_q_d2
            acc_bw = acc + w2_i8_r * d2_arr[k_d2[:4]]
            w2_new_pipe = clip_s16(w2_q_r - ((d2_arr[j_d2[:4]] * h_q_d2) >> lr2_sh))

            m.d.sync += [
                k_d1.eq(k), k_d2.eq(k_d1),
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
                h_we_sig.eq(0), d1_we_sig.eq(0), b1_we_sig.eq(0),
                w1_dma_rd_en.eq(0),
                self.dma_req.eq(0), self.dma_wr.eq(0), self.dma_grp.eq(g[:4]),
            ]

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start & ~clearing):
                        m.d.sync += [
                            g.eq(0), j.eq(0), k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        for l in range(16):
                            m.d.sync += acc1[l].eq(0)
                        m.next = "FWD1_REQ"

                # DMA read W1 tile g from DDR3 -> on-chip 16 lanes
                with m.State("FWD1_REQ"):
                    m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(0)]
                    m.next = "FWD1_WAIT"

                with m.State("FWD1_WAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += [k.eq(0), flush_p.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        for l in range(16):
                            m.d.sync += acc1[l].eq(0)
                        m.next = "FWD1"

                # 2-stage pipelined 16-lane FWD1 + 1-cycle bias/ReLU/clip flush!
                with m.State("FWD1"):
                    with m.If(flush_p == 1):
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
                        with m.If(g == self.n_grp_cfg - 1):
                            m.d.sync += [g.eq(0), j.eq(0), acc.eq(0)]
                            m.next = "FWD2"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)
                            m.next = "FWD1_REQ"
                    with m.Else():
                        with m.If(k < n_in):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_in - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            for l in range(16):
                                w1_i8_l = clip_i7(w1_d_r[l] >> 8)
                                m.d.sync += acc1[l].eq(acc1[l] + w1_i8_l * x_q_d2)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                # On-chip W2 FWD2 (n_out x n_hid_cur)
                with m.State("FWD2"):
                    m.d.comb += w2_rp.addr.eq((j << 8) + k)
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
                        m.d.sync += [max_y.eq(y_arr[0]), self.pred.eq(0)]
                    with m.Elif(y_arr[j[:4]] > max_y):
                        m.d.sync += [max_y.eq(y_arr[j[:4]]), self.pred.eq(j[:4])]
                    with m.If(j[:4] == self.label):
                        m.d.sync += d2_arr[j[:4]].eq(y_arr[j[:4]] - 127)
                    with m.Else():
                        m.d.sync += d2_arr[j[:4]].eq(y_arr[j[:4]])
                    with m.If(j == n_out - 1):
                        m.d.sync += [
                            j.eq(0), k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        m.next = "BWD"
                    with m.Else():
                        m.d.sync += j.eq(j + 1)

                with m.State("BWD"):
                    with m.If(~self.train_en):
                        m.next = "DONE"
                    with m.Elif(flush_p == 1):
                        d1_val = clip_i7(acc >> sh_b)
                        for l in range(16):
                            with m.If(j_lane == l):
                                m.d.comb += [
                                    d1_wps[l].en.eq(1),
                                    d1_wps[l].data.eq(d1_val if False else 0),
                                ]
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
                        m.d.comb += w2_rp.addr.eq((k << 8) + j)
                        with m.If(k < n_out):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_out - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            m.d.sync += acc.eq(acc_bw)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                with m.State("UPD2"):
                    m.d.comb += [
                        w2_rp.addr.eq((j << 8) + k),
                        w2_upd_en.eq(rd_v3),
                        w2_upd_addr.eq(w2_addr_d2),
                        w2_upd_data.eq(w2_new_pipe),
                    ]
                    m.d.sync += w2_addr_d1.eq((j << 8) + k)
                    with m.If(k < n_hid_cur):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_hid_cur - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        m.d.sync += [
                            b2_arr[j[:4]].eq(b2_arr[j[:4]] - (d2_arr[j[:4]] >> lrb_sh)),
                            k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_out - 1):
                            m.d.sync += [j.eq(0), g.eq(0)]
                            m.next = "UPD1_RREQ"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)

                # DMA read W1 tile g from DDR3 -> on-chip 16 lanes (skip if n_grp==1 since still resident!)
                with m.State("UPD1_RREQ"):
                    with m.If(self.n_grp_cfg == 1):
                        m.d.sync += [k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        m.next = "UPD1"
                    with m.Else():
                        m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(0)]
                        m.next = "UPD1_RWAIT"

                with m.State("UPD1_RWAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += [k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        m.next = "UPD1"

                # 2-stage pipelined 16-lane TDP UPD1
                with m.State("UPD1"):
                    m.d.comb += w1_upd_en.eq(rd_v3)
                    with m.If(k < n_in):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_in - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        m.d.comb += b1_we_sig.eq(1)
                        m.d.sync += [k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        m.next = "UPD1_WREQ"

                # DMA write updated W1 tile g back to DDR3!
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

    dut = EBAZTrainDDR()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.train_en, dut.label, dut.n_grp_cfg, dut.b_clear,
            dut.x8_we, dut.x8_waddr, dut.x8_wdata,
            dut.dma_req, dut.dma_wr, dut.dma_grp, dut.dma_done,
            dut.w1_dma_we, dut.w1_dma_q, dut.w1_dma_addr, dut.w1_dma_wdata,
            dut.w1_dma_raddr, dut.w1_dma_rdata,
            dut.w2_init_we, dut.w2_init_addr, dut.w2_init_data,
            dut.done, dut.pred,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {
        "max_grp": max_grp,
        "max_hid": max_hid,
        "w1_tile_bytes": 16 * n_in * 2,
        "w2_depth": w2_depth,
        "rtlil_lines": len(text.splitlines()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_train_ddr_core")
    ap.add_argument("--out", default="/tmp/ebaz_train_ddr_core.il")
    args = ap.parse_args()
    info = emit_train_ddr_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
