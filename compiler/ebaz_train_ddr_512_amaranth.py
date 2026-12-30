#!/usr/bin/env python3
"""Double-Buffered (Ping-Pong) B=32, up-to-512-hid DDR3-Streaming Trainer (0xEBA200D5).

Upgrades over 0xEBA200D4 (256-hid, single-buffered W1):
  1. Runtime n_grp_cfg = 1..32 -> n_hid = 16..512 (794 KB Q8.8 = 2.94x ALL XC7Z010 BRAM!)
  2. Double-buffered W1 tile ping-pong (2 x 16 lanes x 784 x 16b = 32 RAMB18E1):
     - FWD1 overlaps HP0 read of tile g+1 with B=32 compute on tile g!
     - UPD1 overlaps HP0 writeback of tile g-1 AND read of tile g+1 with B=32 compute on tile g!
     - Hides ~100% of HP0 DMA latency behind 25,088 cycles of B=32 compute per tile!
  3. Fits in ~86 / 120 RAMB18E1 (71.7% of XC7Z010 BRAM) & 35 DSP48E1.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import sys

for sp in Path("/tmp/backend_venv/lib").glob("python*/site-packages"):
    if str(sp) not in sys.path:
        sys.path.insert(0, str(sp))

from amaranth import Array, C, Cat, Elaboratable, Module, Signal, signed
from amaranth.back import rtlil
from amaranth.lib import memory


def emit_train_ddr_512_rtlil(
    mod_name: str,
    out_path: Path,
    n_in: int = 784,
    max_grp: int = 32,   # max_hid = 512 (794 KB Q8.8 = 2.94x chip BRAM!)
    max_b: int = 32,     # max minibatch = 32 (32x DDR3 traffic reduction!)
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
    x_depth = max_b * n_in_w8    # 32 * 98 = 3,136
    w2_depth = n_out * max_hid   # 10 * 512 = 5,120
    hd_depth = max_b * max_grp   # 32 * 32 = 1,024

    class EBAZTrainDDR512(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.train_en = Signal(reset=1)
            self.batch_cfg = Signal(range(max_b + 1))     # runtime 1..32
            self.n_grp_cfg = Signal(range(max_grp + 1))   # runtime 1..32
            self.b_clear = Signal()
            # 8-byte parallel x_buf write port (HP1 DMA beat)
            self.x8_we = Signal()
            self.x8_waddr = Signal(range(x_depth))
            self.x8_wdata = Signal(64)
            # Label write port
            self.lab_we = Signal()
            self.lab_waddr = Signal(range(max_b))
            self.lab_wdata = Signal(range(n_out))
            # Ping-pong W1 tile DMA interface (HP0 <-> W1 buf 0/1)
            self.dma_req = Signal()
            self.dma_wr = Signal()
            self.dma_buf = Signal()                       # which W1 buffer (0/1) HP0 accesses
            self.dma_grp = Signal(range(max_grp))
            self.dma_done = Signal()
            self.w1_dma_we = Signal()
            self.w1_dma_q = Signal(2)
            self.w1_dma_addr = Signal(range(n_in))
            self.w1_dma_wdata = Signal(64)
            self.w1_dma_raddr = Signal(range(n_in))
            self.w1_dma_rdata = Signal(64)
            # W2 init port
            self.w2_init_we = Signal()
            self.w2_init_addr = Signal(range(w2_depth))
            self.w2_init_data = Signal(signed(16))
            # Outputs
            self.done = Signal()
            self.correct_out = Signal(range(max_b + 1))

        def elaborate(self, platform):
            m = Module()

            # 8-bank byte-parallel input buffer (32 x 784 B = 24.5 KB = 16 RAMB18E1)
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

            # Ping-pong double-buffered W1 tile cache: 2 x 16 lanes x 784 x 16b (32 RAMB18E1)
            w1_rps = [[], []]
            w1_wps = [[], []]
            for buf in range(2):
                for l in range(16):
                    wm = memory.Memory(shape=signed(16), depth=n_in, init=[])
                    m.submodules[f"w1m{buf}_{l}"] = wm
                    w1_rps[buf].append(wm.read_port(domain="sync"))
                    w1_wps[buf].append(wm.write_port(domain="sync"))

            # On-chip W2 (10 x 512 x 16b = 10 KB = 6 RAMB18E1)
            m.submodules.w2m = w2_mem = memory.Memory(shape=signed(16), depth=w2_depth, init=[])
            w2_rp = w2_mem.read_port(domain="sync")
            w2_wp = w2_mem.write_port(domain="sync")

            # Packed {hp, h} (9b, 1024 deep -> 16 RAMB18E1) + d1 (8b, 1024 deep -> 16 RAMB18E1) + b1 (32 deep)
            hhp_rps, hhp_wps = [], []
            d1_rps, d1_wps = [], []
            b1_rps, b1_wps = [], []
            for l in range(16):
                hm = memory.Memory(shape=9, depth=hd_depth, init=[])
                dm = memory.Memory(shape=signed(8), depth=hd_depth, init=[])
                bm = memory.Memory(shape=signed(24), depth=max_grp, init=[0] * max_grp)
                m.submodules[f"hhpm{l}"] = hm
                m.submodules[f"dm{l}"] = dm
                m.submodules[f"bm{l}"] = bm
                hhp_rps.append(hm.read_port(domain="sync"))
                hhp_wps.append(hm.write_port(domain="sync"))
                d1_rps.append(dm.read_port(domain="sync"))
                d1_wps.append(dm.write_port(domain="sync"))
                b1_rps.append(bm.read_port(domain="sync"))
                b1_wps.append(bm.write_port(domain="sync"))

            y_arr = Array([Signal(signed(8), name=f"y{i}") for i in range(n_out)])
            d2_arr = Array([Signal(signed(9), name=f"d2_{i}") for i in range(n_out)])
            b2_arr = Array([Signal(signed(24), name=f"b2_{i}") for i in range(n_out)])
            acc1 = Array([Signal(signed(28), name=f"acc1_{l}") for l in range(16)])

            # Pipeline & ping-pong state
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

            comp_buf = Signal()      # buffer currently used by FWD1/UPD1 compute
            dma_busy_r = Signal()    # 1 while HP0 DMA transaction is in flight
            dma_buf_r = Signal()     # buffer owned by HP0 DMA
            dma_wr_r = Signal()      # 1 if in-flight DMA is writeback of g-1
            wb_pending = Signal()    # 1 while g-1 writeback hasn't completed
            rd_pending = Signal()    # 1 while g+1 prefetch hasn't started/completed
            rd_done_r = Signal()     # 1 when g+1 prefetch has finished!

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

            k_d1 = Signal(range(max(n_in, max_hid) + 1))
            k_d2 = Signal(range(max(n_in, max_hid) + 1))
            j_d1 = Signal(range(max(max_hid, n_out) + 1))
            j_d2 = Signal(range(max(max_hid, n_out) + 1))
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
            w2_upd_en = Signal()
            w2_upd_addr = Signal(range(w2_depth))
            w2_upd_data = Signal(signed(16))
            b1_we_sig = Signal()

            # hd address helpers: {b[4:0], g[4:0]} (10 bits, 1024 deep!)
            bg_addr = Signal(range(hd_depth))
            m.d.comb += bg_addr.eq((b_idx[:5] << 5) | g[:5])
            bk_addr = Signal(range(hd_depth))
            m.d.comb += bk_addr.eq((b_idx[:5] << 5) | k[4:9])
            bj_addr = Signal(range(hd_depth))
            m.d.comb += bj_addr.eq((b_idx[:5] << 5) | j[4:9])

            # Ping-pong W1 port routing: comp_buf -> compute, ~comp_buf (dma_buf_r) -> HP0 DMA!
            for buf in range(2):
                is_comp = (comp_buf == buf)
                for l in range(16):
                    with m.If(is_comp):
                        m.d.comb += w1_rps[buf][l].addr.eq(k)
                        w1_new_l = clip_s16(w1_d_r[l] - ((d1_rps[l].data * x_q_d2) >> lr1_sh))
                        m.d.comb += [
                            w1_wps[buf][l].en.eq(w1_upd_en),
                            w1_wps[buf][l].addr.eq(w1_addr_d2),
                            w1_wps[buf][l].data.eq(w1_new_l),
                        ]
                    with m.Else():
                        m.d.comb += w1_rps[buf][l].addr.eq(self.w1_dma_raddr)
                        lane_hit = self.w1_dma_we & (dma_buf_r == buf) & (self.w1_dma_q == (l >> 2))
                        sub = l & 3
                        m.d.comb += [
                            w1_wps[buf][l].en.eq(lane_hit),
                            w1_wps[buf][l].addr.eq(self.w1_dma_addr),
                            w1_wps[buf][l].data.eq(self.w1_dma_wdata[sub * 16 : sub * 16 + 16]),
                        ]

            # Register W1 read data from active comp_buf
            for l in range(16):
                with m.If(comp_buf == 0):
                    m.d.sync += w1_d_r[l].eq(w1_rps[0][l].data)
                with m.Else():
                    m.d.sync += w1_d_r[l].eq(w1_rps[1][l].data)

            # 64-bit DMA readback mux from dma_buf_r
            dma_rd64 = [Signal(64, name=f"drd_{buf}") for buf in range(2)]
            for buf in range(2):
                with m.Switch(self.w1_dma_q):
                    for q in range(4):
                        with m.Case(q):
                            m.d.comb += dma_rd64[buf].eq(
                                Cat(
                                    w1_rps[buf][q * 4 + 0].data,
                                    w1_rps[buf][q * 4 + 1].data,
                                    w1_rps[buf][q * 4 + 2].data,
                                    w1_rps[buf][q * 4 + 3].data,
                                )
                            )
            with m.If(dma_buf_r == 0):
                m.d.comb += self.w1_dma_rdata.eq(dma_rd64[0])
            with m.Else():
                m.d.comb += self.w1_dma_rdata.eq(dma_rd64[1])

            # Packed {hp, h} & d1 & b1 addressing
            for l in range(16):
                m.d.comb += [
                    hhp_rps[l].addr.eq(bk_addr),  # read by FWD2 (k) AND BWD (bj_addr below overrides!)
                    d1_rps[l].addr.eq(bg_addr),
                    b1_rps[l].addr.eq(g[:5]),
                    hhp_wps[l].addr.eq(bg_addr),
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

            bwd_active = Signal()
            m.d.comb += bwd_active.eq(0)
            for l in range(16):
                with m.If(bwd_active):
                    m.d.comb += hhp_rps[l].addr.eq(bj_addr)

            h_q_d1 = Signal(8)
            h_q_d2 = Signal(8)
            with m.Switch(k_d1[:4]):
                for l in range(16):
                    with m.Case(l):
                        m.d.comb += h_q_d1.eq(hhp_rps[l].data[:8])

            hp_q = Signal()
            with m.Switch(j[:4]):
                for l in range(16):
                    with m.Case(l):
                        m.d.comb += hp_q.eq(hhp_rps[l].data[8])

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

            m.d.comb += [
                rd_v1.eq(0), last_d1.eq(0),
                b1_we_sig.eq(0),
                self.dma_req.eq(0), self.dma_wr.eq(0),
                self.dma_buf.eq(dma_buf_r), self.dma_grp.eq(g[:5]),
            ]

            # Track dma_done globally while overlapping compute!
            with m.If(self.dma_done):
                m.d.sync += dma_busy_r.eq(0)
                with m.If(dma_wr_r):
                    m.d.sync += wb_pending.eq(0)
                with m.Else():
                    m.d.sync += [rd_pending.eq(0), rd_done_r.eq(1)]

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start & ~clearing):
                        m.d.sync += [
                            g.eq(0), b_idx.eq(0), b_base_x.eq(0), j.eq(0), k.eq(0),
                            acc.eq(0), flush_p.eq(0), corr_cnt.eq(0),
                            comp_buf.eq(1), dma_busy_r.eq(0), wb_pending.eq(0),
                            rd_pending.eq(0), rd_done_r.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        for l in range(16):
                            m.d.sync += acc1[l].eq(0)
                        m.next = "FWD1_PRE_REQ"

                # Initial tile g=0 read into buf 0
                with m.State("FWD1_PRE_REQ"):
                    m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(0), self.dma_buf.eq(0), self.dma_grp.eq(0)]
                    m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(0), dma_wr_r.eq(0), rd_pending.eq(1), rd_done_r.eq(0)]
                    m.next = "FWD1_PRE_WAIT"

                with m.State("FWD1_PRE_WAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += [comp_buf.eq(0), b_idx.eq(0), b_base_x.eq(0), k.eq(0), flush_p.eq(0), rd_done_r.eq(0)]
                        for l in range(16):
                            m.d.sync += acc1[l].eq(0)
                        # Immediately kick prefetch of tile 1 into buf 1 (if n_grp > 1)!
                        m.next = "FWD1_KICK_NEXT"

                with m.State("FWD1_KICK_NEXT"):
                    with m.If((g + 1) < self.n_grp_cfg):
                        m.d.comb += [
                            self.dma_req.eq(1), self.dma_wr.eq(0),
                            self.dma_buf.eq(~comp_buf), self.dma_grp.eq(g[:5] + 1),
                        ]
                        m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(~comp_buf), dma_wr_r.eq(0), rd_pending.eq(1), rd_done_r.eq(0)]
                    m.d.sync += [b_idx.eq(0), b_base_x.eq(0), k.eq(0), flush_p.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                    m.next = "FWD1"

                # Overlapped FWD1 compute on comp_buf (while HP0 prefetches g+1 into ~comp_buf!)
                with m.State("FWD1"):
                    with m.If(flush_p == 1):
                        for l in range(16):
                            a1_s = acc1[l] + b1_rps[l].data
                            a1_sh = a1_s >> sh1
                            m.d.comb += hhp_wps[l].en.eq(1)
                            with m.If(a1_s > 0):
                                with m.If(a1_sh > 127):
                                    m.d.comb += hhp_wps[l].data.eq(Cat(C(127, 8), C(1, 1)))
                                with m.Else():
                                    m.d.comb += hhp_wps[l].data.eq(Cat(a1_sh[:8], C(1, 1)))
                            with m.Else():
                                m.d.comb += hhp_wps[l].data.eq(0)
                            m.d.sync += acc1[l].eq(0)
                        m.d.sync += [k.eq(0), flush_p.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        with m.If(b_idx == self.batch_cfg - 1):
                            m.d.sync += [b_idx.eq(0), b_base_x.eq(0)]
                            with m.If(g == self.n_grp_cfg - 1):
                                m.d.sync += [g.eq(0), j.eq(0), acc.eq(0)]
                                m.next = "FWD2"
                            with m.Else():
                                m.next = "FWD1_SYNC"
                        with m.Else():
                            m.d.sync += [b_idx.eq(b_idx + 1), b_base_x.eq(b_base_x + n_in_w8)]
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

                # Wait (usually 0 cycles!) for g+1 prefetch, flip ping-pong!
                with m.State("FWD1_SYNC"):
                    with m.If(~dma_busy_r):
                        m.d.sync += [comp_buf.eq(~comp_buf), g.eq(g + 1), rd_done_r.eq(0)]
                        m.next = "FWD1_KICK_NEXT"

                # === Phase 2: On-chip FWD2 + LOSS + BWD + UPD2 ===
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
                    m.d.comb += bwd_active.eq(1)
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
                                m.d.sync += [b_idx.eq(0), b_base_x.eq(0), g.eq(0), comp_buf.eq(1)]
                                m.next = "UPD1_PRE_REQ"
                            with m.Else():
                                m.d.sync += [b_idx.eq(b_idx + 1), acc.eq(0)]
                                m.next = "FWD2"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)

                # === Phase 3: Ping-pong overlapped UPD1 ===
                with m.State("UPD1_PRE_REQ"):
                    with m.If(self.n_grp_cfg == 1):
                        m.d.sync += [b_idx.eq(0), b_base_x.eq(0), k.eq(0), wb_pending.eq(0), rd_pending.eq(0)]
                        m.next = "UPD1"
                    with m.Else():
                        m.d.comb += [self.dma_req.eq(1), self.dma_wr.eq(0), self.dma_buf.eq(0), self.dma_grp.eq(0)]
                        m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(0), dma_wr_r.eq(0), wb_pending.eq(0), rd_pending.eq(1)]
                        m.next = "UPD1_PRE_WAIT"

                with m.State("UPD1_PRE_WAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += [comp_buf.eq(0), b_idx.eq(0), b_base_x.eq(0), k.eq(0), rd_pending.eq(0)]
                        # Kick prefetch of g=1 into buf=1 right away while computing g=0!
                        m.next = "UPD1_KICK_RD"

                with m.State("UPD1_KICK_RD"):
                    with m.If((g + 1) < self.n_grp_cfg):
                        m.d.comb += [
                            self.dma_req.eq(1), self.dma_wr.eq(0),
                            self.dma_buf.eq(~comp_buf), self.dma_grp.eq(g[:5] + 1),
                        ]
                        m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(~comp_buf), dma_wr_r.eq(0), rd_pending.eq(1)]
                    m.d.sync += [b_idx.eq(0), b_base_x.eq(0), k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                    m.next = "UPD1"

                # Overlapped UPD1 compute on comp_buf:
                #   1. If wb_pending (g-1 writeback running in ~comp_buf), wait for it to finish then kick g+1 read!
                #   2. Both finish in ~8k cycles << 25k cycles of B=32 compute!
                with m.State("UPD1"):
                    m.d.comb += w1_upd_en.eq(rd_v3)
                    with m.If(~dma_busy_r & ~wb_pending & rd_pending):
                        # (rd_pending is cleared globally on dma_done)
                        pass
                    with m.If(~dma_busy_r & ~wb_pending & (rd_pending == 0) & (rd_done_r == 0) & ((g + 1) < self.n_grp_cfg)):
                        # g-1 writeback finished -> launch g+1 prefetch in background!
                        m.d.comb += [
                            self.dma_req.eq(1), self.dma_wr.eq(0),
                            self.dma_buf.eq(~comp_buf), self.dma_grp.eq(g[:5] + 1),
                        ]
                        m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(~comp_buf), dma_wr_r.eq(0), rd_pending.eq(1)]

                    with m.If(k < n_in):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_in - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        m.d.comb += b1_we_sig.eq(1)
                        m.d.sync += [k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        with m.If(b_idx == self.batch_cfg - 1):
                            m.d.sync += [b_idx.eq(0), b_base_x.eq(0)]
                            m.next = "UPD1_SYNC"
                        with m.Else():
                            m.d.sync += [b_idx.eq(b_idx + 1), b_base_x.eq(b_base_x + n_in_w8)]

                # Sync before flipping ping-pong; immediately launch writeback of finished tile g!
                with m.State("UPD1_SYNC"):
                    with m.If(~dma_busy_r & ~wb_pending):
                        with m.If(g == self.n_grp_cfg - 1):
                            # Final tile g: write back and wait to finish before DONE
                            m.d.comb += [
                                self.dma_req.eq(1), self.dma_wr.eq(1),
                                self.dma_buf.eq(comp_buf), self.dma_grp.eq(g[:5]),
                            ]
                            m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(comp_buf), dma_wr_r.eq(1), wb_pending.eq(1)]
                            m.next = "UPD1_LAST_WAIT"
                        with m.Elif(rd_done_r):
                            # Flip comp_buf to prefetched g+1 AND launch writeback of finished g in old comp_buf!
                            m.d.comb += [
                                self.dma_req.eq(1), self.dma_wr.eq(1),
                                self.dma_buf.eq(comp_buf), self.dma_grp.eq(g[:5]),
                            ]
                            m.d.sync += [
                                dma_busy_r.eq(1), dma_buf_r.eq(comp_buf), dma_wr_r.eq(1), wb_pending.eq(1),
                                comp_buf.eq(~comp_buf), g.eq(g + 1), rd_done_r.eq(0), rd_pending.eq(0),
                                b_idx.eq(0), b_base_x.eq(0), k.eq(0),
                            ]
                            m.next = "UPD1"
                        with m.Else():
                            # Safety: kick read of g+1 if somehow not yet kicked
                            m.d.comb += [
                                self.dma_req.eq(1), self.dma_wr.eq(0),
                                self.dma_buf.eq(~comp_buf), self.dma_grp.eq(g[:5] + 1),
                            ]
                            m.d.sync += [dma_busy_r.eq(1), dma_buf_r.eq(~comp_buf), dma_wr_r.eq(0), rd_pending.eq(1)]

                with m.State("UPD1_LAST_WAIT"):
                    with m.If(self.dma_done):
                        m.d.sync += g.eq(0)
                        m.next = "DONE"

                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"
            return m

    dut = EBAZTrainDDR512()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.train_en, dut.batch_cfg, dut.n_grp_cfg, dut.b_clear,
            dut.x8_we, dut.x8_waddr, dut.x8_wdata,
            dut.lab_we, dut.lab_waddr, dut.lab_wdata,
            dut.dma_req, dut.dma_wr, dut.dma_buf, dut.dma_grp, dut.dma_done,
            dut.w1_dma_we, dut.w1_dma_q, dut.w1_dma_addr, dut.w1_dma_wdata,
            dut.w1_dma_raddr, dut.w1_dma_rdata,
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
        "x_depth": x_depth,
        "hd_depth": hd_depth,
        "rtlil_lines": len(text.splitlines()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_train_ddr_512_core")
    ap.add_argument("--out", default="/tmp/ebaz_train_ddr_512_core.il")
    args = ap.parse_args()
    info = emit_train_ddr_512_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
