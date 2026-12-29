#!/usr/bin/env python3
"""Tiny ~140-line Overlay IR with dual backends: Amaranth HDL and Calyx IR (.futil).

Takes the EXACT same model IR (list of LayerOp nodes) and emits synthesizable
hardware wrapping our proven bfp8_dot4x16_sm_dsp32 (32 DSP48E1, 64 MAC/cyc):
  - emit_amaranth(ops) -> RTLIL (.il)  -> Yosys
  - emit_calyx(ops)    -> .futil -> calyx -> SystemVerilog -> Yosys
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import sys

# Ensure Amaranth is importable if installed in /tmp/backend_venv
for sp in Path("/tmp/backend_venv/lib").glob("python*/site-packages"):
    if str(sp) not in sys.path:
        sys.path.insert(0, str(sp))


@dataclass(frozen=True)
class LayerOp:
    name: str
    in_dim: int
    out_dim: int
    shift: int
    relu: bool = False
    w_base: int = 0

    @property
    def n_groups(self) -> int:
        assert self.out_dim % 16 == 0
        return self.out_dim // 16

    @property
    def n_kt(self) -> int:
        assert self.in_dim % 4 == 0
        return self.in_dim // 4


# ---------------------------------------------------------------------------
# Backend 1: Amaranth HDL (Python -> RTLIL -> Yosys)
# ---------------------------------------------------------------------------
def emit_amaranth(mod_name: str, ops: list[LayerOp], out_path: Path) -> None:
    from amaranth import Array, Cat, ClockSignal, Elaboratable, Instance, Module, ResetSignal, Signal, signed
    from amaranth.back import rtlil

    max_groups = max(op.n_groups for op in ops)
    max_kt = max(op.n_kt for op in ops)
    w_addr_bits = max(1, (sum(op.n_groups * op.n_kt for op in ops) - 1).bit_length())
    x_addr_bits = max(1, (max_kt - 1).bit_length())
    y_bits = ops[-1].out_dim * 8

    class IRModule(Elaboratable):
        def __init__(self):
            self.start = Signal()
            self.w_sm = Signal(512)
            self.x_sm = Signal(32)
            self.w_addr = Signal(w_addr_bits)
            self.x_addr = Signal(x_addr_bits)
            self.done = Signal()
            self.y_out = Signal(y_bits)

        def elaborate(self, platform):
            m = Module()
            grp = Signal(range(max_groups + 1))
            kt = Signal(range(max_kt + 1))
            gap = Signal(3)
            pp_i = Signal(4)
            v_d, g_d, e_d = Signal(5), Signal(5), Signal(5)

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

            # Shared single post-proc lane (shift + clip [-127,127] or ReLU [0,127])
            sh_sel = Signal(4)
            relu_sel = Signal()
            pp_s = Signal(signed(24))
            pp_c = Signal(signed(8))
            m.d.comb += pp_s.eq(acc[pp_i] >> sh_sel)
            with m.If(pp_s > 127):
                m.d.comb += pp_c.eq(127)
            with m.Elif(relu_sel & pp_s[23]):
                m.d.comb += pp_c.eq(0)
            with m.Elif(pp_s < -127):
                m.d.comb += pp_c.eq(-127)
            with m.Else():
                m.d.comb += pp_c.eq(pp_s[:8])

            v0 = Signal()
            e0 = Signal()
            m.d.sync += [v_d.eq(Cat(v0, v_d[:4])), e_d.eq(Cat(e0, e_d[:4]))]
            with m.If(v_d[4]):
                for i in range(16):
                    m.d.sync += acc[i].eq(acc[i] + sum_q[i])

            with m.FSM() as fsm:
                with m.State("IDLE"):
                    m.d.sync += self.done.eq(0)
                    with m.If(self.start):
                        m.d.sync += [grp.eq(0), kt.eq(0), self.w_addr.eq(0), self.x_addr.eq(0)]
                        m.next = f"L0_RUN"
                for li, op in enumerate(ops):
                    nxt_layer = f"L{li+1}_RUN" if li + 1 < len(ops) else "DONE"
                    with m.State(f"L{li}_RUN"):
                        m.d.comb += [v0.eq(1), e0.eq(kt == op.n_kt - 1), sh_sel.eq(op.shift), relu_sel.eq(int(op.relu))]
                        m.d.sync += [self.w_addr.eq(op.w_base + grp * op.n_kt + kt), self.x_addr.eq(kt)]
                        with m.If(kt == op.n_kt - 1):
                            m.d.sync += [kt.eq(0), gap.eq(5)]
                            m.next = f"L{li}_DRAIN"
                        with m.Else():
                            m.d.sync += kt.eq(kt + 1)
                    with m.State(f"L{li}_DRAIN"):
                        m.d.comb += [sh_sel.eq(op.shift), relu_sel.eq(int(op.relu))]
                        with m.If(gap == 0):
                            m.d.sync += [self.y_out.eq(Cat(self.y_out[8:], pp_c)), acc[pp_i].eq(0)]
                            with m.If(pp_i == 15):
                                m.d.sync += pp_i.eq(0)
                                with m.If(grp == op.n_groups - 1):
                                    m.d.sync += grp.eq(0)
                                    m.next = nxt_layer
                                with m.Else():
                                    m.d.sync += grp.eq(grp + 1)
                                    m.next = f"L{li}_RUN"
                            with m.Else():
                                m.d.sync += pp_i.eq(pp_i + 1)
                        with m.Else():
                            m.d.sync += gap.eq(gap - 1)
                with m.State("DONE"):
                    m.d.sync += self.done.eq(1)
                    m.next = "IDLE"
            return m

    dut = IRModule()
    text = rtlil.convert(
        dut, name=mod_name,
        ports=[dut.start, dut.w_sm, dut.x_sm, dut.w_addr, dut.x_addr, dut.done, dut.y_out],
    )
    out_path.write_text(text)


# ---------------------------------------------------------------------------
# Backend 2: Calyx IR (.futil -> calyx -> SystemVerilog -> Yosys)
# ---------------------------------------------------------------------------
def emit_calyx(ops: list[LayerOp], out_path: Path) -> None:
    max_groups = max(op.n_groups for op in ops)
    max_kt = max(op.n_kt for op in ops)
    w_addr_bits = max(1, (sum(op.n_groups * op.n_kt for op in ops) - 1).bit_length())
    x_addr_bits = max(1, (max_kt - 1).bit_length())
    y_bits = ops[-1].out_dim * 8

    acc_cells = "\n".join([f"    acc{i} = std_reg(24);" for i in range(16)])
    add_cells = "\n".join([f"    acc_add{i} = std_add(24); sext{i} = std_signext(18, 24);" for i in range(16)])
    init_acc = "\n".join([f"      acc{i}.in = 24'd0; acc{i}.write_en = 1'd1;" for i in range(16)])
    step_acc = "\n".join([
        f"      sext{i}.in = u_dot.sum{i}; acc_add{i}.left = acc{i}.out; acc_add{i}.right = sext{i}.out; acc{i}.in = acc_add{i}.out; acc{i}.write_en = 1'd1;"
        for i in range(16)
    ])

    groups = []
    ctrl_layers = []
    for li, op in enumerate(ops):
        neg_val = "8'd0" if op.relu else "8'd129"
        for i in range(16):
            groups.append(f"""    group l{li}_d{i} {{
      sr.left = acc{i}.out; sr.right = 24'd{op.shift};
      gt_pos.left = sr.out; gt_pos.right = 24'd127;
      lt_neg.left = sr.out; lt_neg.right = {'24\'d0' if op.relu else '24\'d16777089'};
      sl.in = sr.out; y_sl.in = y_sr.out; y_cat.left = y_sl.out;
      y_cat.right = gt_pos.out ? 8'd127;
      y_cat.right = lt_neg.out ? {neg_val};
      y_cat.right = !gt_pos.out & !lt_neg.out ? sl.out;
      y_sr.in = y_cat.out; y_sr.write_en = 1'd1;
      l{li}_d{i}[done] = y_sr.done;
    }}""")
        dseq = " ".join(f"l{li}_d{i};" for i in range(16))
        body = f"seq {{ init_inner; repeat {op.n_kt} {{ step_dot; }} seq {{ {dseq} }} inc_grp; }}"
        ctrl_layers.append(f"      {body}" if op.n_groups == 1 else f"      repeat {op.n_groups} {{ {body} }}")

    futil = f"""import "primitives/core.futil";
import "primitives/binary_operators.futil";

extern "/home/johtok/openxc7-lab/rtl/fp/bfp8_dot4x16_sm_dsp32.v" {{
  primitive bfp8_dot4x16_sm_dsp32(
    @clk clk: 1, @reset rst: 1, en: 1,
    w_sm: 512, x_mag: 28, x_sgn: 4
  ) -> (
    sum0: 18, sum1: 18, sum2: 18, sum3: 18,
    sum4: 18, sum5: 18, sum6: 18, sum7: 18,
    sum8: 18, sum9: 18, sum10: 18, sum11: 18,
    sum12: 18, sum13: 18, sum14: 18, sum15: 18
  );
}}

component main(w_sm: 512, x_sm: 32) -> (w_addr: {w_addr_bits}, x_addr: {x_addr_bits}, y_out: {y_bits}) {{
  cells {{
    u_dot = bfp8_dot4x16_sm_dsp32();
    grp = std_reg({max(1, (max_groups - 1).bit_length())});
    kt = std_reg({x_addr_bits});
    add_k = std_add({x_addr_bits});
    add_g = std_add({max(1, (max_groups - 1).bit_length())});
    wa_pad = std_pad({x_addr_bits}, {w_addr_bits});
    bs_xm0 = std_bit_slice(32, 0, 6, 7); bs_xm1 = std_bit_slice(32, 8, 14, 7);
    bs_xm2 = std_bit_slice(32, 16, 22, 7); bs_xm3 = std_bit_slice(32, 24, 30, 7);
    cm01 = std_cat(7, 7, 14); cm23 = std_cat(7, 7, 14); cm_all = std_cat(14, 14, 28);
    bs_xs0 = std_bit_slice(32, 7, 7, 1); bs_xs1 = std_bit_slice(32, 15, 15, 1);
    bs_xs2 = std_bit_slice(32, 23, 23, 1); bs_xs3 = std_bit_slice(32, 31, 31, 1);
    cs01 = std_cat(1, 1, 2); cs23 = std_cat(1, 1, 2); cs_all = std_cat(2, 2, 4);
    sr = std_srsh(24); gt_pos = std_sgt(24); lt_neg = std_slt(24); sl = std_slice(24, 8);
    y_sr = std_reg({y_bits}); y_sl = std_slice({y_bits}, {y_bits - 8}); y_cat = std_cat({y_bits - 8}, 8, {y_bits});
{acc_cells}
{add_cells}
  }}
  wires {{
    bs_xm0.in = x_sm; bs_xm1.in = x_sm; bs_xm2.in = x_sm; bs_xm3.in = x_sm;
    cm01.left = bs_xm1.out; cm01.right = bs_xm0.out;
    cm23.left = bs_xm3.out; cm23.right = bs_xm2.out;
    cm_all.left = cm23.out; cm_all.right = cm01.out;
    bs_xs0.in = x_sm; bs_xs1.in = x_sm; bs_xs2.in = x_sm; bs_xs3.in = x_sm;
    cs01.left = bs_xs1.out; cs01.right = bs_xs0.out;
    cs23.left = bs_xs3.out; cs23.right = bs_xs2.out;
    cs_all.left = cs23.out; cs_all.right = cs01.out;
    u_dot.en = 1'd1; u_dot.w_sm = w_sm; u_dot.x_mag = cm_all.out; u_dot.x_sgn = cs_all.out;
    wa_pad.in = kt.out; w_addr = wa_pad.out; x_addr = kt.out; y_out = y_sr.out;

    group init_outer {{ grp.in = {max(1, (max_groups - 1).bit_length())}'d0; grp.write_en = 1'd1; init_outer[done] = grp.done; }}
    group init_inner {{ kt.in = {x_addr_bits}'d0; kt.write_en = 1'd1;
{init_acc}
      init_inner[done] = kt.done; }}
    group step_dot {{
{step_acc}
      add_k.left = kt.out; add_k.right = {x_addr_bits}'d1; kt.in = add_k.out; kt.write_en = 1'd1;
      step_dot[done] = kt.done; }}
    group inc_grp {{ add_g.left = grp.out; add_g.right = {max(1, (max_groups - 1).bit_length())}'d1; grp.in = add_g.out; grp.write_en = 1'd1; inc_grp[done] = grp.done; }}
{chr(10).join(groups)}
  }}
  control {{
    seq {{
      init_outer;
{chr(10).join(ctrl_layers)}
    }}
  }}
}}
"""
    out_path.write_text(futil)


def main() -> None:
    out_dir = Path("backend_bench/ir_out")
    out_dir.mkdir(parents=True, exist_ok=True)
    workloads = {
        "qproj_1L": [LayerOp("qproj", 32, 32, shift=8, relu=False, w_base=0)],
        "ffn_2L": [
            LayerOp("f1", 32, 64, shift=5, relu=True, w_base=0),
            LayerOp("f2", 64, 32, shift=8, relu=True, w_base=32),
        ],
    }
    for name, ops in workloads.items():
        emit_amaranth(f"ir_{name}_am", ops, out_dir / f"{name}.il")
        emit_calyx(ops, out_dir / f"{name}.futil")
        print(f"Emitted IR workload '{name}': {len(ops)} layer(s) -> {name}.il + {name}.futil")


if __name__ == "__main__":
    main()
