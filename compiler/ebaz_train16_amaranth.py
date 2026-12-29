#!/usr/bin/env python3
"""16-lane parallel, pipelined-TDP Q8.8 FWD+BWD+SGD Trainer in Amaranth HDL (0xEBA200D0).

Upgrades 0xEBA200CF (1-lane, 5 DSP, 928 smp/s) -> 16 parallel lanes with TDP 1-cyc/k UPD1:
  - FWD1: 2 groups x 785 cyc = 1,570 cyc (16x faster!)
  - UPD1: 2 groups x 785 cyc = 1,570 cyc (32x faster via separate TDP read/write ports!)
  - Total: ~4,472 cyc/sample (~17.1x fewer cycles than 0xEBA200CF!)
  - 4-byte packed x_buf write (196 GP0 writes instead of 784 -> 4x faster host input load!)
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


def emit_train16_rtlil(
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
    assert n_hid % 16 == 0 and n_in % 4 == 0
    n_grp = n_hid // 16
    w1_per_lane = n_grp * n_in
    n_in_w = n_in // 4
    w2_depth = n_out * n_hid

    class EBAZTrain16(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.train_en = Signal(reset=1)
            self.label = Signal(range(n_out))
            # 4-byte packed x write port
            self.x4_we = Signal()
            self.x4_waddr = Signal(range(n_in_w))
            self.x4_wdata = Signal(32)
            # W1 init port: lane (0..15), addr (0..n_grp*n_in-1), data (Q8.8)
            self.w1_init_we = Signal()
            self.w1_init_lane = Signal(4)
            self.w1_init_addr = Signal(range(w1_per_lane))
            self.w1_init_data = Signal(signed(16))
            # W2 init port
            self.w2_init_we = Signal()
            self.w2_init_addr = Signal(range(w2_depth))
            self.w2_init_data = Signal(signed(16))
            self.done = Signal()
            self.pred = Signal(range(n_out))

        def elaborate(self, platform):
            m = Module()

            # 4-bank byte-parallel input buffer (196 x 8b each -> 1 GP0 write stores 4 pixels!)
            x_mems = [memory.Memory(shape=8, depth=n_in_w, init=[]) for _ in range(4)]
            x_rps = []
            for bi, xm in enumerate(x_mems):
                m.submodules[f"xm{bi}"] = xm
                wp = xm.write_port(domain="sync")
                rp = xm.read_port(domain="sync")
                m.d.comb += [
                    wp.en.eq(self.x4_we),
                    wp.addr.eq(self.x4_waddr),
                    wp.data.eq(self.x4_wdata[bi * 8 : bi * 8 + 8]),
                ]
                x_rps.append(rp)

            # 16 parallel W1 BRAM lanes (each n_grp*n_in x 16b -> 16 RAMB36E1 = 32 RAMB18E1!)
            w1_rps, w1_wps = [], []
            for l in range(16):
                wm = memory.Memory(shape=signed(16), depth=w1_per_lane, init=[])
                m.submodules[f"w1m{l}"] = wm
                w1_rps.append(wm.read_port(domain="sync"))
                w1_wps.append(wm.write_port(domain="sync"))

            # W2 BRAM (320 x 16b)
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

            g = Signal(range(n_grp + 1))
            j = Signal(range(max(n_hid, n_out) + 1))
            k = Signal(range(max(n_in, n_hid) + 1))
            acc = Signal(signed(32))
            max_y = Signal(signed(8))
            rd_val = Signal()
            k_d1 = Signal(range(max(n_in, n_hid) + 1))
            w1_addr_d1 = Signal(range(w1_per_lane))

            # Selected x byte aligned to synchronous read
            x_q = Signal(8)
            with m.Switch(k_d1[:2]):
                for bi in range(4):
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

            # Drive W1 read & write ports (16 parallel lanes!)
            w1_raddr_cur = Signal(range(w1_per_lane))
            m.d.comb += w1_raddr_cur.eq(g * n_in + k)
            for l in range(16):
                m.d.comb += w1_rps[l].addr.eq(w1_raddr_cur)
                w1_i8_l = clip_i7(w1_rps[l].data >> 8)
                d1_l = d1_arr[g * 16 + l]
                w1_new_l = clip_s16(w1_rps[l].data - ((d1_l * x_q) >> lr1_sh))
                with m.If(w1_upd_en):
                    m.d.comb += [
                        w1_wps[l].en.eq(1),
                        w1_wps[l].addr.eq(w1_addr_d1),
                        w1_wps[l].data.eq(w1_new_l),
                    ]
                with m.Else():
                    m.d.comb += [
                        w1_wps[l].en.eq(self.w1_init_we & (self.w1_init_lane == l)),
                        w1_wps[l].addr.eq(self.w1_init_addr),
                        w1_wps[l].data.eq(self.w1_init_data),
                    ]

            # Drive W2 write port
            m.d.comb += [
                w2_wp.en.eq(self.w2_init_we | w2_upd_en),
                w2_wp.addr.eq(w2_upd_addr if False else self.w2_init_addr),
                w2_wp.data.eq(self.w2_init_data),
            ]
            with m.If(w2_upd_en):
                m.d.comb += [w2_wp.addr.eq(w2_upd_addr), w2_wp.data.eq(w2_upd_data)]

            # Drive x bank read address from k[9:2]
            for bi in range(4):
                m.d.comb += x_rps[bi].addr.eq(k[2:])

            # Pipeline helpers
            w2_i8 = clip_i7(w2_q >> 8)
            acc_f2 = acc + w2_i8 * h_arr[k - 1]
            acc_bw = acc + w2_i8 * d2_arr[k - 1]
            a2_sh = (acc_f2 + b2_arr[j]) >> sh2
            w2_new = clip_s16(w2_q - ((d2_arr[j] * h_arr[k]) >> lr2_sh))

            m.d.sync += [k_d1.eq(k), w1_addr_d1.eq(w1_raddr_cur)]

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start):
                        m.d.sync += [g.eq(0), j.eq(0), k.eq(0), acc.eq(0), rd_val.eq(0)]
                        for l in range(16):
                            m.d.sync += acc1[l].eq(0)
                        m.next = "FWD1"

                # 16-lane parallel FWD1 (only 2 * 785 = 1,570 cycles!)
                with m.State("FWD1"):
                    with m.If(rd_val):
                        for l in range(16):
                            w1_i8_l = clip_i7(w1_rps[l].data >> 8)
                            m.d.sync += acc1[l].eq(acc1[l] + w1_i8_l * x_q)
                    with m.If(k == n_in):
                        # Flush last element + ReLU all 16 lanes in parallel!
                        for l in range(16):
                            w1_i8_l = clip_i7(w1_rps[l].data >> 8)
                            a1_s = acc1[l] + w1_i8_l * x_q + b1_arr[g * 16 + l]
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
                        m.d.sync += [k.eq(0), rd_val.eq(0)]
                        with m.If(g == n_grp - 1):
                            m.d.sync += [g.eq(0), j.eq(0), acc.eq(0)]
                            m.next = "FWD2"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)
                    with m.Else():
                        m.d.sync += [k.eq(k + 1), rd_val.eq(1)]

                with m.State("FWD2"):
                    m.d.comb += w2_rp.addr.eq(j * n_hid + k)
                    with m.If(rd_val):
                        m.d.sync += acc.eq(acc_f2)
                    with m.If(k == n_hid):
                        m.d.sync += [y_arr[j].eq(clip_i7(a2_sh)), k.eq(0), acc.eq(0), rd_val.eq(0)]
                        with m.If(j == n_out - 1):
                            m.d.sync += j.eq(0)
                            m.next = "LOSS"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)
                    with m.Else():
                        m.d.sync += [k.eq(k + 1), rd_val.eq(1)]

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
                        m.d.sync += [j.eq(0), k.eq(0), acc.eq(0), rd_val.eq(0)]
                        m.next = "BWD"
                    with m.Else():
                        m.d.sync += j.eq(j + 1)

                with m.State("BWD"):
                    with m.If(~self.train_en):
                        m.next = "DONE"
                    with m.Else():
                        m.d.comb += w2_rp.addr.eq(k * n_hid + j)
                        with m.If(rd_val):
                            m.d.sync += acc.eq(acc_bw)
                        with m.If(k == n_out):
                            with m.If(h_pos[j]):
                                m.d.sync += d1_arr[j].eq(clip_i7(acc_bw >> sh_b))
                            with m.Else():
                                m.d.sync += d1_arr[j].eq(0)
                            m.d.sync += [k.eq(0), acc.eq(0), rd_val.eq(0)]
                            with m.If(j == n_hid - 1):
                                m.d.sync += [j.eq(0), g.eq(0)]
                                m.next = "UPD2_R"
                            with m.Else():
                                m.d.sync += j.eq(j + 1)
                        with m.Else():
                            m.d.sync += [k.eq(k + 1), rd_val.eq(1)]

                with m.State("UPD2_R"):
                    m.d.comb += w2_rp.addr.eq(j * n_hid + k)
                    m.next = "UPD2_W"

                with m.State("UPD2_W"):
                    m.d.comb += [w2_upd_en.eq(1), w2_upd_addr.eq(j * n_hid + k), w2_upd_data.eq(w2_new)]
                    with m.If(k == n_hid - 1):
                        m.d.sync += [k.eq(0), b2_arr[j].eq(b2_arr[j] - (d2_arr[j] >> lrb_sh))]
                        with m.If(j == n_out - 1):
                            m.d.sync += [j.eq(0), g.eq(0), rd_val.eq(0)]
                            m.next = "UPD1"
                        with m.Else():
                            m.d.sync += j.eq(j + 1)
                            m.next = "UPD2_R"
                    with m.Else():
                        m.d.sync += k.eq(k + 1)
                        m.next = "UPD2_R"

                # 16-lane parallel, pipelined TDP UPD1 (1 cyc/k -> only 2 * 785 = 1,570 cycles!)
                with m.State("UPD1"):
                    m.d.comb += w1_upd_en.eq(rd_val)
                    with m.If(k == n_in):
                        # Last write finishes on this cycle via rd_val=1; update 16 biases in parallel!
                        for l in range(16):
                            m.d.sync += b1_arr[g * 16 + l].eq(b1_arr[g * 16 + l] - (d1_arr[g * 16 + l] >> lrb_sh))
                        m.d.sync += [k.eq(0), rd_val.eq(0)]
                        with m.If(g == n_grp - 1):
                            m.d.sync += g.eq(0)
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += g.eq(g + 1)
                    with m.Else():
                        m.d.sync += [k.eq(k + 1), rd_val.eq(1)]

                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"
            return m

    dut = EBAZTrain16()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.train_en, dut.label,
            dut.x4_we, dut.x4_waddr, dut.x4_wdata,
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
    ap.add_argument("--name", default="ebaz_train16_core")
    ap.add_argument("--out", default="/tmp/ebaz_train16_core.il")
    args = ap.parse_args()
    info = emit_train16_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
