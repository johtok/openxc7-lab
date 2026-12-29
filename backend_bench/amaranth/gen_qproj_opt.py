#!/usr/bin/env python3
"""Optimized Amaranth HDL 32->32 BFP8 Q-projection tile FSM.
Same win as Ours-opt: eliminates separate pq_val[0..15] (384 FFs + mux!),
reads & clears acc[pp_i] directly during DRAIN, uses clean 32-byte shift-out.
"""
from amaranth import Array, Cat, ClockSignal, Elaboratable, Instance, Module, ResetSignal, Signal, signed
from amaranth.back import rtlil


class QProjAmaranthOpt(Elaboratable):
    def __init__(self):
        self.start = Signal()
        self.w_sm = Signal(512)
        self.x_sm = Signal(32)
        self.shift = Signal(4)
        self.w_addr = Signal(4)
        self.x_addr = Signal(3)
        self.done = Signal()
        self.y_out = Signal(256)

    def elaborate(self, platform):
        m = Module()
        grp = Signal()
        kt = Signal(3)
        gap = Signal(3)
        pp_i = Signal(4)
        v_d = Signal(5)
        g_d = Signal(5)
        e_d = Signal(5)
        pq_g = Signal()

        x_mag = Cat(self.x_sm[0:7], self.x_sm[8:15], self.x_sm[16:23], self.x_sm[24:31])
        x_sgn = Cat(self.x_sm[7], self.x_sm[15], self.x_sm[23], self.x_sm[31])
        sum_q = [Signal(signed(18), name=f"sum{i}") for i in range(16)]
        acc = Array([Signal(signed(24), name=f"acc{i}") for i in range(16)])

        ports = {
            "i_clk": ClockSignal(), "i_rst": ResetSignal(), "i_en": 1,
            "i_w_sm": self.w_sm, "i_x_mag": x_mag, "i_x_sgn": x_sgn,
        }
        for i in range(16):
            ports[f"o_sum{i}"] = sum_q[i]
        m.submodules.u_dot = Instance("bfp8_dot4x16_sm_dsp32", **ports)

        pp_s = Signal(signed(24))
        pp_c = Signal(signed(8))
        m.d.comb += pp_s.eq(acc[pp_i] >> self.shift)
        with m.If(pp_s > 127):
            m.d.comb += pp_c.eq(127)
        with m.Elif(pp_s < -127):
            m.d.comb += pp_c.eq(-127)
        with m.Else():
            m.d.comb += pp_c.eq(pp_s[:8])

        v0 = Signal()
        g0 = Signal()
        e0 = Signal()
        m.d.sync += [
            v_d.eq(Cat(v0, v_d[:4])),
            g_d.eq(Cat(g0, g_d[:4])),
            e_d.eq(Cat(e0, e_d[:4])),
        ]
        with m.If(v_d[4]):
            with m.If(e_d[4]):
                m.d.sync += pq_g.eq(g_d[4])
            for i in range(16):
                m.d.sync += acc[i].eq(acc[i] + sum_q[i])

        with m.FSM() as fsm:
            with m.State("IDLE"):
                m.d.sync += self.done.eq(0)
                with m.If(self.start):
                    m.d.sync += [grp.eq(0), kt.eq(0), self.w_addr.eq(0), self.x_addr.eq(0)]
                    m.next = "RUN"
            with m.State("RUN"):
                m.d.comb += [v0.eq(1), g0.eq(grp), e0.eq(kt == 7)]
                m.d.sync += [self.w_addr.eq(Cat(kt, grp)), self.x_addr.eq(kt)]
                with m.If(kt == 7):
                    m.d.sync += [kt.eq(0), gap.eq(5)]
                    m.next = "DRAIN"
                with m.Else():
                    m.d.sync += kt.eq(kt + 1)
            with m.State("DRAIN"):
                with m.If(gap == 0):
                    # Shift register instead of 32-way byte-select mux!
                    m.d.sync += [
                        self.y_out.eq(Cat(self.y_out[8:], pp_c)),
                        acc[pp_i].eq(0),
                    ]
                    with m.If(pp_i == 15):
                        m.d.sync += pp_i.eq(0)
                        with m.If(grp):
                            m.d.sync += grp.eq(0)
                            m.next = "DONE"
                        with m.Else():
                            m.d.sync += grp.eq(1)
                            m.next = "RUN"
                    with m.Else():
                        m.d.sync += pp_i.eq(pp_i + 1)
                with m.Else():
                    m.d.sync += gap.eq(gap - 1)
            with m.State("DONE"):
                m.d.sync += self.done.eq(1)
                m.next = "IDLE"
        return m


if __name__ == "__main__":
    dut = QProjAmaranthOpt()
    out = rtlil.convert(
        dut,
        name="qproj_amaranth_opt",
        ports=[dut.start, dut.w_sm, dut.x_sm, dut.shift, dut.w_addr, dut.x_addr, dut.done, dut.y_out],
    )
    with open("/home/johtok/openxc7-lab/backend_bench/amaranth/qproj_amaranth_opt.il", "w") as f:
        f.write(out)
    print(f"Wrote qproj_amaranth_opt.il ({len(out.splitlines())} lines)")
