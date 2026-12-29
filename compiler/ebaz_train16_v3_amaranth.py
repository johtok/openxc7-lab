#!/usr/bin/env python3
"""16-lane parallel, pipelined-TDP Q8.8 FWD+BWD+SGD Trainer v3 in Amaranth HDL (0xEBA200D2).

Upgrades over 0xEBA200D1 (targets >= 100 MHz STA / 80-100 MHz live exact!):
  1. 1-cycle flush stage (flush_p) in FWD1, FWD2, and BWD:
     Separates MAC accumulate from bias-add + shift + ReLU/clip_i7 ($gt/$lt),
     breaking the v2 critical path (ebaz_train16_v2_core.v:45081 -> r$297[1]).
     Overhead: 2 + 10 + 32 = 44 cycles/sample (+1.0%).
  2. 2-stage pipelined UPD2 using registered w2_q_r + j_d2/k_d2/w2_addr_d2
     (breaks W2 BRAM -> MUL -> SUB -> clip_s16 -> W2 BRAM combo path!).
  3. Retains v2 HP1 8-byte parallel x8_we + auto-reset b1/b2 on w2_init_addr==0.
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


def emit_train16_v3_rtlil(
    mod_name: str,
    out_path: Path,
    n_in: int = 784,
    n_hid: int = 32,
    n_out: int = 10,
    sh1: int = 7,
    sh2: int = 5,
    sh_b: int = 6,
    lr1_sh: int = 5,
    lr2_sh: int = 4,
    lrb_sh: int = 3,
) -> dict[str, int]:
    assert n_hid % 16 == 0 and n_in % 8 == 0
    n_grp = n_hid // 16
    w1_per_lane = n_grp * n_in
    n_in_w8 = n_in // 8
    w2_depth = n_out * n_hid

    class EBAZTrain16V3(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.train_en = Signal(reset=1)
            self.label = Signal(range(n_out))
            # 8-byte parallel x write port (matches 64b HP1 DMA beat directly!)
            self.x8_we = Signal()
            self.x8_waddr = Signal(range(n_in_w8))
            self.x8_wdata = Signal(64)
            # W1 init port
            self.w1_init_we = Signal()
            self.w1_init_lane = Signal(4)
            self.w1_init_addr = Signal(range(w1_per_lane))
            self.w1_init_data = Signal(signed(16))
            # W2 init port (addr==0 clears b1 & b2 automatically!)
            self.w2_init_we = Signal()
            self.w2_init_addr = Signal(range(w2_depth))
            self.w2_init_data = Signal(signed(16))
            self.done = Signal()
            self.pred = Signal(range(n_out))

        def elaborate(self, platform):
            m = Module()

            # 8-bank byte-parallel input buffer (98 x 8b each -> 1 HP1 64b beat stores 8 pixels!)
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

            # 16 parallel W1 BRAM lanes (TDP read/write)
            w1_rps, w1_wps = [], []
            for l in range(16):
                wm = memory.Memory(shape=signed(16), depth=w1_per_lane, init=[])
                m.submodules[f"w1m{l}"] = wm
                w1_rps.append(wm.read_port(domain="sync"))
                w1_wps.append(wm.write_port(domain="sync"))

            # W2 BRAM
            m.submodules.w2m = w2_mem = memory.Memory(shape=signed(16), depth=w2_depth, init=[])
            w2_rp = w2_mem.read_port(domain="sync")
            w2_wp = w2_mem.write_port(domain="sync")

            h_arr = Array([Signal(8, name=f"h{i}") for i in range(n_hid)])
            h_pos = Array([Signal(name=f"hp{i}") for i in range(n_hid)])
            y_arr = Array([Signal(signed(8), name=f"y{i}") for i in range(n_out)])
            d2_arr = Array([Signal(signed(9), name=f"d2_{i}") for i in range(n_out)])
            d1_arr = Array([Signal(signed(8), name=f"d1_{i}") for i in range(n_hid)])
            b1_arr = Array([Signal(signed(24), name=f"b1_{i}") for i in range(n_hid)])
            b2_arr = Array([Signal(signed(24), name=f"b2_{i}") for i in range(n_out)])
            acc1 = Array([Signal(signed(28), name=f"acc1_{l}") for l in range(16)])

            # Pipeline registers (break BRAM -> ALU -> BRAM & MAC -> clip paths!)
            w1_d_r = [Signal(signed(16), name=f"w1dr_{l}") for l in range(16)]
            w2_q_r = Signal(signed(16))
            w1_addr_d1 = Signal(range(w1_per_lane))
            w1_addr_d2 = Signal(range(w1_per_lane))
            x_q_d2 = Signal(8)
            g_d1 = Signal(range(n_grp))
            g_d2 = Signal(range(n_grp))
            rd_v1 = Signal()
            rd_v2 = Signal()
            rd_v3 = Signal()
            last_d1 = Signal()
            last_d2 = Signal()
            last_d3 = Signal()
            flush_p = Signal(2)
            b2_cur = Signal(signed(24))

            g = Signal(range(n_grp + 1))
            j = Signal(range(max(n_hid, n_out) + 1))
            k = Signal(range(max(n_in, n_hid) + 1))
            acc = Signal(signed(32))
            max_y = Signal(signed(8))
            rd_val = Signal()
            k_d1 = Signal(range(max(n_in, n_hid) + 1))
            k_d2 = Signal(range(max(n_in, n_hid) + 1))
            j_d1 = Signal(range(max(n_hid, n_out) + 1))
            j_d2 = Signal(range(max(n_hid, n_out) + 1))
            w2_addr_d1 = Signal(range(w2_depth))
            w2_addr_d2 = Signal(range(w2_depth))

            # Clear b1/b2 whenever host initializes a new model (w2_init_addr == 0)
            with m.If(self.w2_init_we & (self.w2_init_addr == 0)):
                for i in range(n_hid):
                    m.d.sync += b1_arr[i].eq(0)
                for i in range(n_out):
                    m.d.sync += b2_arr[i].eq(0)

            # Selected x byte aligned to synchronous read (d1)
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

            w1_raddr_cur = Signal(range(w1_per_lane))
            m.d.comb += w1_raddr_cur.eq(g * n_in + k)
            for l in range(16):
                m.d.comb += w1_rps[l].addr.eq(w1_raddr_cur)
                d1_l = d1_arr[g_d2 * 16 + l]
                w1_new_l = clip_s16(w1_d_r[l] - ((d1_l * x_q_d2) >> lr1_sh))
                with m.If(w1_upd_en):
                    m.d.comb += [
                        w1_wps[l].en.eq(1),
                        w1_wps[l].addr.eq(w1_addr_d2),
                        w1_wps[l].data.eq(w1_new_l),
                    ]
                with m.Else():
                    m.d.comb += [
                        w1_wps[l].en.eq(self.w1_init_we & (self.w1_init_lane == l)),
                        w1_wps[l].addr.eq(self.w1_init_addr),
                        w1_wps[l].data.eq(self.w1_init_data),
                    ]

            m.d.comb += [
                w2_wp.en.eq(self.w2_init_we | w2_upd_en),
                w2_wp.addr.eq(self.w2_init_addr),
                w2_wp.data.eq(self.w2_init_data),
            ]
            with m.If(w2_upd_en):
                m.d.comb += [w2_wp.addr.eq(w2_upd_addr), w2_wp.data.eq(w2_upd_data)]

            for bi in range(8):
                m.d.comb += x_rps[bi].addr.eq(k[3:])

            # Registered W2 path for FWD2/BWD/UPD2!
            w2_i8_r = clip_i7(w2_q_r >> 8)
            acc_f2 = acc + w2_i8_r * h_arr[k_d2]
            acc_bw = acc + w2_i8_r * d2_arr[k_d2]
            w2_new_pipe = clip_s16(w2_q_r - ((d2_arr[j_d2] * h_arr[k_d2]) >> lr2_sh))

            m.d.sync += [
                k_d1.eq(k),
                k_d2.eq(k_d1),
                j_d1.eq(j),
                j_d2.eq(j_d1),
                g_d1.eq(g),
                g_d2.eq(g_d1),
                w1_addr_d1.eq(w1_raddr_cur),
                w1_addr_d2.eq(w1_addr_d1),
                w2_addr_d2.eq(w2_addr_d1),
                x_q_d2.eq(x_q),
                w2_q_r.eq(w2_q),
                rd_v2.eq(rd_v1),
                rd_v3.eq(rd_v2),
                last_d2.eq(last_d1),
                last_d3.eq(last_d2),
            ]
            for l in range(16):
                m.d.sync += w1_d_r[l].eq(w1_rps[l].data)

            m.d.comb += [rd_v1.eq(0), last_d1.eq(0)]

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start):
                        m.d.sync += [
                            g.eq(0), j.eq(0), k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_val.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        for l in range(16):
                            m.d.sync += acc1[l].eq(0)
                        m.next = "FWD1"

                # 2-stage pipelined 16-lane FWD1 + 1-cycle bias/ReLU/clip flush!
                with m.State("FWD1"):
                    with m.If(flush_p):
                        for l in range(16):
                            a1_s = acc1[l] + b1_arr[g * 16 + l]
                            a1_sh = a1_s >> sh1
                            with m.If(a1_s > 0):
                                m.d.sync += h_pos[g * 16 + l].eq(1)
                                with m.If(a1_sh > 127):
                                    m.d.sync += h_arr[g * 16 + l].eq(127)
                                with m.Else():
                                    m.d.sync += h_arr[g * 16 + l].eq(a1_sh[:8])
                            with m.Else():
                                m.d.sync += [h_pos[g * 16 + l].eq(0), h_arr[g * 16 + l].eq(0)]
                            m.d.sync += acc1[l].eq(0)
                        m.d.sync += [k.eq(0), flush_p.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        with m.If(g == n_grp - 1):
                            m.d.sync += [g.eq(0), j.eq(0), acc.eq(0)]
                            m.next = "FWD2"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)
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

                # 2-stage pipelined FWD2 + 2-cycle (add b2_cur, then clip_i7) flush!
                with m.State("FWD2"):
                    m.d.comb += w2_rp.addr.eq(j * n_hid + k)
                    with m.If(flush_p == 1):
                        # Cycle 1 of flush: add pre-registered b2_cur (NO mux, NO clip!)
                        m.d.sync += [acc.eq(acc + b2_cur), flush_p.eq(2)]
                    with m.Elif(flush_p == 2):
                        # Cycle 2 of flush: shift + clip_i7 only (NO add, NO mux!)
                        m.d.sync += [
                            y_arr[j].eq(clip_i7(acc >> sh2)),
                            k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_out - 1):
                            m.d.sync += j.eq(0)
                            m.next = "LOSS"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)
                    with m.Else():
                        m.d.sync += b2_cur.eq(b2_arr[j])
                        with m.If(k < n_hid):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_hid - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            m.d.sync += acc.eq(acc_f2)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                with m.State("LOSS"):
                    with m.If(j == 0):
                        m.d.sync += [max_y.eq(y_arr[0]), self.pred.eq(0)]
                    with m.Elif(y_arr[j] > max_y):
                        m.d.sync += [max_y.eq(y_arr[j]), self.pred.eq(j)]
                    with m.If(j == self.label):
                        m.d.sync += d2_arr[j].eq(y_arr[j] - 127)
                    with m.Else():
                        m.d.sync += d2_arr[j].eq(y_arr[j])
                    with m.If(j == n_out - 1):
                        m.d.sync += [
                            j.eq(0), k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        m.next = "BWD"
                    with m.Else():
                        m.d.sync += j.eq(j + 1)

                # 2-stage pipelined BWD + 1-cycle ReLU-mask/clip flush!
                with m.State("BWD"):
                    with m.If(~self.train_en):
                        m.next = "DONE"
                    with m.Elif(flush_p):
                        with m.If(h_pos[j]):
                            m.d.sync += d1_arr[j].eq(clip_i7(acc >> sh_b))
                        with m.Else():
                            m.d.sync += d1_arr[j].eq(0)
                        m.d.sync += [
                            k.eq(0), acc.eq(0), flush_p.eq(0),
                            rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_hid - 1):
                            m.d.sync += [j.eq(0), g.eq(0)]
                            m.next = "UPD2"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)
                    with m.Else():
                        m.d.comb += w2_rp.addr.eq(k * n_hid + j)
                        with m.If(k < n_out):
                            m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_out - 1)]
                            m.d.sync += k.eq(k + 1)
                        with m.If(rd_v3):
                            m.d.sync += acc.eq(acc_bw)
                        with m.If(last_d3):
                            m.d.sync += flush_p.eq(1)

                # 2-stage pipelined 1-cyc/k UPD2 (breaks W2 BRAM -> MUL -> SUB -> clip -> BRAM!)
                with m.State("UPD2"):
                    m.d.comb += [
                        w2_rp.addr.eq(j * n_hid + k),
                        w2_upd_en.eq(rd_v3),
                        w2_upd_addr.eq(w2_addr_d2),
                        w2_upd_data.eq(w2_new_pipe),
                    ]
                    m.d.sync += w2_addr_d1.eq(j * n_hid + k)
                    with m.If(k < n_hid):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_hid - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        m.d.sync += [
                            b2_arr[j].eq(b2_arr[j] - (d2_arr[j] >> lrb_sh)),
                            k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0),
                        ]
                        with m.If(j == n_out - 1):
                            m.d.sync += [j.eq(0), g.eq(0)]
                            m.next = "UPD1"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)

                # 2-stage pipelined 16-lane TDP UPD1 (breaks BRAM -> sub -> clip -> BRAM!)
                with m.State("UPD1"):
                    m.d.comb += w1_upd_en.eq(rd_v3)
                    with m.If(k < n_in):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(k == n_in - 1)]
                        m.d.sync += k.eq(k + 1)
                    with m.If(last_d3):
                        for l in range(16):
                            m.d.sync += b1_arr[g * 16 + l].eq(b1_arr[g * 16 + l] - (d1_arr[g * 16 + l] >> lrb_sh))
                        m.d.sync += [k.eq(0), rd_v2.eq(0), rd_v3.eq(0), last_d2.eq(0), last_d3.eq(0)]
                        with m.If(g == n_grp - 1):
                            m.d.sync += g.eq(0)
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)

                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"
            return m

    dut = EBAZTrain16V3()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.train_en, dut.label,
            dut.x8_we, dut.x8_waddr, dut.x8_wdata,
            dut.w1_init_we, dut.w1_init_lane, dut.w1_init_addr, dut.w1_init_data,
            dut.w2_init_we, dut.w2_init_addr, dut.w2_init_data,
            dut.done, dut.pred,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {
        "n_grp": n_grp,
        "w1_per_lane": w1_per_lane,
        "w2_depth": w2_depth,
        "rtlil_lines": len(text.splitlines()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_train16_v3_core")
    ap.add_argument("--out", default="/tmp/ebaz_train16_v3_core.il")
    args = ap.parse_args()
    info = emit_train16_v3_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
