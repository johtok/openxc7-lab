#!/usr/bin/env python3
"""6-lane parallel Q5.27 (32-bit signed) GL2 Implicit Chord Solver for PortHamiltonianLoudspeakerV4 (0xEBA200DA).

Hardware kernel for Gate 2/3 of /home/johtok/Projects/Loudspeaker.py/FPGA_HANDOFF.md:
  - State: z[0..17] (18 states, thermal theta decimated separately), Q5.27 signed 32-bit
  - Chord matrix: M_inv_36 (36 x 36 Q5.27) split across 6 parallel row lanes (6 x 216 x 32b)
  - Operations (cmd[1:0]):
      cmd=0: K[0..35] <- K[0..35] - (M_inv_36 @ r[0..35])   (216 cycles! Exact 64-bit Q10.54 -> Q5.27)
      cmd=1: z[0..17] <- z[0..17] + (h_half_q27 * (K[0..17] + K[18..35])) >>> 27   (18 cycles!)
      cmd=2: K[0..35] <- [r[0..17], r[0..17]]               (initialize K = [f0, f0], 18 cycles!)
  - Peak speed: 216 cycles/matvec -> 4 matvecs/sample = 864 cycles (~8.6 us/smp @ 100 MHz = 115 kHz RT!)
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


def emit_ph_gl2_rtlil(mod_name: str, out_path: Path, n_dim: int = 36, n_lanes: int = 6) -> dict[str, int]:
    assert n_dim % n_lanes == 0
    n_grp = n_dim // n_lanes        # 6 groups of 6 rows = 36 rows
    m_per_lane = n_grp * n_dim      # 6 * 36 = 216 words per lane
    n_state = n_dim // 2            # 18 states

    class EBAZPhGL2(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.cmd = Signal(2)                 # 0=chord_update, 1=gl2_step, 2=init_k
            self.h_half = Signal(signed(32))     # (h/2) in Q5.27
            # M_inv_36 load port (lane 0..5, addr 0..215)
            self.m_we = Signal()
            self.m_lane = Signal(3)
            self.m_addr = Signal(range(m_per_lane))
            self.m_data = Signal(signed(32))
            # r[0..35] load port
            self.r_we = Signal()
            self.r_addr = Signal(range(n_dim))
            self.r_data = Signal(signed(32))
            # z[0..17] load/read port
            self.z_we = Signal()
            self.z_addr = Signal(range(n_state))
            self.z_wdata = Signal(signed(32))
            self.z_raddr = Signal(range(n_state))
            self.z_rdata = Signal(signed(32))
            # k[0..35] read port
            self.k_raddr = Signal(range(n_dim))
            self.k_rdata = Signal(signed(32))
            # Status
            self.done = Signal()

        def elaborate(self, platform):
            m = Module()

            # 6 parallel M_inv_36 row-lane memories (each 216 x 32b -> 1 RAMB18E1 each!)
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

            # Residual / f0 vector r[0..35] (sync read BRAM/LUTRAM)
            m.submodules.rmem = r_mem = memory.Memory(shape=signed(32), depth=n_dim, init=[])
            r_rp = r_mem.read_port(domain="sync")
            r_wp = r_mem.write_port(domain="sync")
            m.d.comb += [r_wp.en.eq(self.r_we), r_wp.addr.eq(self.r_addr), r_wp.data.eq(self.r_data)]

            # Stage vector K[0..35] (registers for fast parallel 6-lane update!)
            k_arr = Array([Signal(signed(32), name=f"k{i}") for i in range(n_dim)])
            # State vector z[0..17] (Q5.27 registers)
            z_arr = Array([Signal(signed(32), name=f"z{i}") for i in range(n_state)])

            with m.If(self.z_we):
                m.d.sync += z_arr[self.z_addr].eq(self.z_wdata)

            m.d.comb += [
                self.z_rdata.eq(z_arr[self.z_raddr]),
                self.k_rdata.eq(k_arr[self.k_raddr]),
            ]

            # 6 parallel 64-bit Q10.54 accumulators + 1-stage pipeline regs
            acc = [Signal(signed(64), name=f"acc{l}") for l in range(n_lanes)]
            m_r = [Signal(signed(32), name=f"mr{l}") for l in range(n_lanes)]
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

            # Signed 32-bit saturating clip
            def clip_s32(val):
                out = Signal(signed(32))
                with m.If(val > 0x7FFFFFFF):
                    m.d.comb += out.eq(0x7FFFFFFF)
                with m.Elif(val < -0x80000000):
                    m.d.comb += out.eq(-0x80000000)
                with m.Else():
                    m.d.comb += out.eq(val[:32])
                return out

            # Read addresses during chord matvec
            m_addr_cur = Signal(range(m_per_lane))
            m.d.comb += m_addr_cur.eq(g * n_dim + j)
            for l in range(n_lanes):
                m.d.comb += m_rps[l].addr.eq(m_addr_cur)
                m.d.sync += m_r[l].eq(m_rps[l].data)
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

            # Step update helpers (cmd=1)
            k_sum = Signal(signed(33))
            m.d.comb += k_sum.eq(k_arr[j] + k_arr[j + n_state])
            z_inc = Signal(signed(65))
            m.d.comb += z_inc.eq(self.h_half * k_sum)

            # Pipeline product reg for 6-lane chord MAC (lifts Fmax past 100 MHz!)
            prod_r = [Signal(signed(64), name=f"pr{l}") for l in range(n_lanes)]
            for l in range(n_lanes):
                m.d.sync += prod_r[l].eq(m_r[l] * r_r)

            with m.FSM() as fsm:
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
                        with m.Else():
                            m.next = "INIT_K"

                # cmd=0: K[g*6 + l] <- K[g*6 + l] - (sum_j M[g*6+l, j] * r[j]) >>> 27
                with m.State("CHORD"):
                    with m.If(flush_p):
                        for l in range(n_lanes):
                            row_idx = g * n_lanes + l
                            # Exact round-to-nearest-half-up (add 1<<26 before >>> 27)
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

                # cmd=1: z[j] <- z[j] + (h_half * (K[j] + K[j+18])) >>> 27
                with m.State("STEP"):
                    with m.If(j < n_state):
                        dz_q27 = (z_inc + (1 << 26)) >> 27
                        m.d.sync += [
                            z_arr[j].eq(clip_s32(z_arr[j] + dz_q27)),
                            j.eq(j + 1),
                        ]
                    with m.Else():
                        m.next = "DONE"

                # cmd=2: K[j] <- r[j]; K[j+18] <- r[j]
                with m.State("INIT_K"):
                    with m.If(j < n_state):
                        m.d.comb += [rd_v1.eq(1), last_d1.eq(j == n_state - 1)]
                        m.d.sync += j.eq(j + 1)
                    with m.If(rd_v3):
                        m.d.sync += [k_arr[j_d2].eq(r_r), k_arr[j_d2 + n_state].eq(r_r)]
                    with m.If(last_d3):
                        m.next = "DONE"

                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"
            return m

    dut = EBAZPhGL2()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[
            dut.start, dut.cmd, dut.h_half,
            dut.m_we, dut.m_lane, dut.m_addr, dut.m_data,
            dut.r_we, dut.r_addr, dut.r_data,
            dut.z_we, dut.z_addr, dut.z_wdata, dut.z_raddr, dut.z_rdata,
            dut.k_raddr, dut.k_rdata,
            dut.done,
        ],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return {"n_dim": n_dim, "n_lanes": n_lanes, "m_per_lane": m_per_lane, "rtlil_lines": len(text.splitlines())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="ebaz_ph_gl2_core")
    ap.add_argument("--out", default="/tmp/ebaz_ph_gl2_core.il")
    args = ap.parse_args()
    info = emit_ph_gl2_rtlil(args.name, Path(args.out))
    print(f"[OK] {args.out}: {info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
