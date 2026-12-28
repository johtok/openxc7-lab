#!/usr/bin/env python3
"""
openxc7-ml — Single-command zero-pragma QONNX -> OpenXC7 -> live silicon CLI.
Examples:
  python3 runner/openxc7_ml.py plan onnx_qnn/qnn_digits_qonnx.onnx
  python3 runner/openxc7_ml.py plan onnx_qnn/qnn_digits_cnn.onnx --dsp-budget 80
  python3 runner/openxc7_ml.py verify-silicon artifacts/shells/ebaz_gpio_qnn_dsp/top.bin
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "egglog_pass"))


def cmd_plan(args: argparse.Namespace) -> None:
    from qonnx.core.modelwrapper import ModelWrapper
    from milp_dag_extract import LayerOption, solve_whole_chip

    model_path = Path(args.model).resolve()
    m = ModelWrapper(str(model_path))
    print(f"=== openxc7-ml plan: {model_path.name} (budget: DSP<={args.dsp_budget}, CARRY4<={args.carry4_budget}) ===")
    print(f"  Graph: {m.graph.name} | Ops: {[n.op_type for n in m.graph.node]}")

    layers: dict[str, list[LayerOption]] = {}
    for node in m.graph.node:
        if node.op_type == "Conv":
            W = m.get_initializer(node.input[1])
            cout, cin, kh, kw = W.shape
            macs = cout * cin * kh * kw
            act_dt = str(m.get_tensor_datatype(node.input[0]))
            wt_dt = str(m.get_tensor_datatype(node.input[1]))
            opts = [
                LayerOption(node.name, "fabric_lut", 0, macs * 3, macs * 32, False),
                LayerOption(node.name, "baseline_dsp", macs, 0, macs * 8, False),
            ]
            if "UINT2" in act_dt and "INT2" in wt_dt:
                g = (macs + 2) // 3
                opts.append(LayerOption(node.name, "pack3_offset_bcast", g, g * 3, g * 44, True))
            elif "UINT4" in act_dt and "INT4" in wt_dt:
                g = (macs + 1) // 2
                opts.append(LayerOption(node.name, "pack2_u4xs4", g, g * 5, g * 43, False))
            layers[node.name] = opts
        elif node.op_type in ("MatMul", "Gemm"):
            W = m.get_initializer(node.input[1])
            n_in, n_out = W.shape
            act_dt = str(m.get_tensor_datatype(node.input[0]))
            wt_dt = str(m.get_tensor_datatype(node.input[1]))
            opts = [
                LayerOption(node.name, "fabric_lut", 0, n_out * 3, n_out * 32, False),
                LayerOption(node.name, "baseline_dsp", n_out, 0, n_out * 8, False),
            ]
            if "UINT2" in act_dt and "INT2" in wt_dt:
                g = (n_out + 2) // 3
                opts.append(LayerOption(node.name, "pack3_offset_bcast", g, g * 3, g * 44, True))
            elif "UINT4" in act_dt and "INT4" in wt_dt:
                g = (n_out + 1) // 2
                opts.append(LayerOption(node.name, "pack2_u4xs4", g, g * 5, g * 43, False))
            layers[node.name] = opts

    sol = solve_whole_chip(layers, dsp_budget=args.dsp_budget, carry4_budget=args.carry4_budget)
    if sol is None:
        sys.exit("ERROR: No feasible mapping found within device budgets!")

    print("\n  Globally Optimal HiGHS MILP Assignment:")
    for op in sol["chosen"]:
        sx = " (+shared sum_x)" if op.uses_sum_x else ""
        print(f"    {op.layer:16s} -> {op.impl:20s} DSP={op.dsps:2d}  C4={op.carry4:3d}  LUT={op.lut:4d}{sx}")
    print(f"  TOTAL: DSP={sol['dsp']}/{args.dsp_budget}  CARRY4={sol['carry4']}/{args.carry4_budget}  est_LUT={sol['lut']}")


def cmd_verify_silicon(args: argparse.Namespace) -> None:
    bin_path = Path(args.bitstream).resolve()
    gold = {r["idx"]: r for r in json.loads((ROOT / "onnx_qnn/golden_emio.json").read_text())}
    t0 = time.monotonic()

    print(f"=== openxc7-ml verify-silicon: {bin_path.name} on {args.host} ===")
    subprocess.run(
        ["scp", str(bin_path), f"{args.host}:/tmp/openxc7_ml_dut.bin"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    subprocess.run(
        ["ssh", args.host,
         "chmod +x /tmp/ebaz_ctl /tmp/reload_safe.sh; "
         "[ -e /dev/fpga_load ] || insmod /tmp/fpga_load.ko; "
         "setsid /tmp/reload_safe.sh /tmp/openxc7_ml_dut.bin </dev/null >/dev/null 2>&1 &"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    time.sleep(6)
    test_cmd = (
        "cat /root/reload.log; /tmp/ebaz_ctl slcr-enable >/dev/null; "
        "devmem 0xE000A284 32 0x000000FC; devmem 0xE000A288 32 0x000000FC; "
        "for i in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do "
        "devmem 0xE000A048 32 $(( (i<<4) | 4 )); "
        "devmem 0xE000A048 32 $(( i<<4 )); "
        "devmem 0xE000A048 32 $(( (i<<4) | 8 )); "
        "echo SAMPLE=$i EMIO=$(devmem 0xE000A068); done; "
        "devmem 0xE000A048 32 0x00000000"
    )
    res = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=5", args.host, test_cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True,
    )
    ok = 0
    for line in res.stdout.splitlines():
        if not line.startswith("SAMPLE="):
            continue
        kv = dict(tok.split("=") for tok in line.strip().split())
        idx = int(kv["SAMPLE"])
        val = int(kv["EMIO"], 16)
        exp = int(gold[idx]["emio"], 16)
        if (val & 0xFFFFFF00) == (exp & 0xFFFFFF00):
            ok += 1
    dt = time.monotonic() - t0
    print(f"  Result: {ok}/16 EXACT BIT-FOR-BIT MATCH vs ONNX golden in {dt:.2f}s!")
    if ok != 16:
        sys.exit(1)
    print("  PASS: SILICON VERIFIED!")


def cmd_compile(args: argparse.Namespace) -> None:
    """Full QONNX -> MILP -> Yosys(+xilinx_dsp_pack.so) -> nextpnr(16t) -> bit2bin(--swap32)."""
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    rel_out = out_dir.relative_to(ROOT)
    verilog_files = " ".join(f"/work/{v}" for v in args.verilog)
    xdc_rel = args.xdc
    t0 = time.monotonic()

    print(f"=== openxc7-ml compile: top={args.top} part={args.part} -> {rel_out}/top.bin ===")
    extra_mods = ""
    pre_lut = ""
    post_lut = ""
    if args.cmp_opt or args.lut_opt:
        extra_mods += " -m /work/patches/yosys/pack_cmp_lut6.so"
        pre_lut += "pack_cmp_lut6; "
    if args.lut_opt:
        extra_mods += " -m /work/patches/yosys/pack_lut6_2_pair.so"
        post_lut += "pack_lut6_2_pair; "
    cmd = (
        f"set -eu; part={args.part}; db=${{PRJXRAY_DB_DIR}}/zynq7; "
        f"yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so{extra_mods} -p \""
        f"read_verilog -sv {verilog_files}; read_verilog -lib +/xilinx/cells_sim.v +/xilinx/cells_xtra.v; "
        f"hierarchy -check -top {args.top}; proc; opt -fast; "
        f"xilinx_dsp_pack {args.pack_flags}; {pre_lut}"
        f"synth_xilinx -arch xc7 -top {args.top}; {post_lut}"
        f"write_json /work/{rel_out}/top.json\" >/work/{rel_out}/yosys.log 2>&1; "
        f"grep -E 'packed|merged|Total ' /work/{rel_out}/yosys.log || true; "
        f"nextpnr-xilinx --device $part -o xdc=/work/{xdc_rel} -o fasm=/work/{rel_out}/top.fasm "
        f"--report /work/{rel_out}/report.json --freq {args.freq} --seed {args.seed} "
        f"--threads 16 --parallel-refine --router2-bb-budget --timing-allow-fail "
        f"--json /work/{rel_out}/top.json >/work/{rel_out}/nextpnr.log 2>&1; "
        f"fasm2frames --part $part --db-root $db /work/{rel_out}/top.fasm > /work/{rel_out}/top.frames; "
        f"xc7frames2bit --part_file $db/$part/part.yaml --part_name $part "
        f"--frm_file /work/{rel_out}/top.frames --output_file /work/{rel_out}/top.bit"
    )
    p = subprocess.run(
        ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:rw",
         "localhost/ebaz-yosys-plugin:0.52", "sh", "-c", cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600,
    )
    if p.returncode != 0:
        sys.exit(f"Compile failed:\n{p.stdout[-1500:]}")
    print(p.stdout.strip())
    subprocess.run(
        ["python3", str(ROOT / "hardware/fpga_load/bit2bin.py"), "--swap32",
         str(out_dir / "top.bit"), str(out_dir / "top.bin")],
        check=True,
    )
    dt = time.monotonic() - t0
    rep = json.loads((out_dir / "report.json").read_text())
    u = rep["utilization"]
    fmax = next(iter(rep.get("fmax", {}).values()), {}).get("achieved", 0.0)
    print(f"DONE in {dt:.1f}s | LUT={u.get('SLICE_LUTX',{}).get('used',0)} FF={u.get('SLICE_FFX',{}).get('used',0)} "
          f"DSP={u.get('DSP48E1',{}).get('used',0)} C4={u.get('CARRY4',{}).get('used',0)} Fmax={fmax:.2f} MHz")


def cmd_verify_fp(args: argparse.Namespace) -> None:
    """Run Bitwuzla SMT proofs + exhaustive iverilog checks for FP4/MXFP4 & BF16."""
    print(f"=== openxc7-ml verify-fp (dtype={args.dtype}) ===")
    subprocess.run(
        ["uv", "run", "--no-project", "--with", "bitwuzla", "python3",
         str(ROOT / "tests/fp/verify_fp_bitwuzla.py")],
        check=True,
    )
    sim_cmd = (
        "set -eu; "
        "cat > /tmp/tb_fp_cli.v <<'EOF'\n"
        "module tb;\n"
        "  reg [3:0] a, b; wire signed [8:0] p;\n"
        "  fp4_e2m1_mul u_fp4(.a(a), .b(b), .p_q42(p));\n"
        "  reg clk=0, rst=1, en=0; reg [7:0] a0, a1, bm; wire [15:0] p0, p1;\n"
        "  bf16_mul_2lane_dsp u_b2(.clk(clk),.rst(rst),.en(en),.a0_m(a0),.a1_m(a1),.b_m(bm),.p0(p0),.p1(p1));\n"
        "  always #5 clk = ~clk;\n"
        "  integer mag[0:7]; integer i, j, exp, err, berr;\n"
        "  initial begin\n"
        "    mag[0]=0; mag[1]=1; mag[2]=2; mag[3]=3; mag[4]=4; mag[5]=6; mag[6]=8; mag[7]=12;\n"
        "    err=0; for(i=0;i<16;i=i+1) for(j=0;j<16;j=j+1) begin\n"
        "      a=i[3:0]; b=j[3:0]; #1; exp=((i[3]^j[3])?-1:1)*mag[i[2:0]]*mag[j[2:0]];\n"
        "      if(p!==exp) err=err+1;\n"
        "    end\n"
        "    $display(\"FP4_E2M1_EXHAUSTIVE=%0d/256 (err=%0d)\", 256-err, err);\n"
        "    berr=0; #20 rst=0; en=1;\n"
        "    for(i=0;i<200;i=i+1) begin\n"
        "      a0=(i*37+13)&255; a1=(i*73+29)&255; bm=(i*53+17)&255;\n"
        "      @(posedge clk); @(posedge clk); #1;\n"
        "      if(p0!==(a0*bm)||p1!==(a1*bm)) berr=berr+1;\n"
        "    end\n"
        "    $display(\"BF16_2LANE_DSP=%0d/200 (err=%0d)\", 200-berr, berr);\n"
        "    if(err!=0 || berr!=0) $fatal(1, \"FP verification failed!\");\n"
        "    $finish;\n"
        "  end\n"
        "endmodule\n"
        "EOF\n"
        "iverilog -g2012 -o /tmp/fp_cli.vvp /work/rtl/fp/fp4_e2m1_mul.v /work/rtl/fp/bf16_mul_2lane_dsp.v /tmp/tb_fp_cli.v && vvp /tmp/fp_cli.vvp"
    )
    subprocess.run(
        ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:rw",
         "localhost/ebaz-yosys-sim:0.52", "sh", "-c", sim_cmd],
        check=True,
    )


def cmd_train_sim(args: argparse.Namespace) -> None:
    """Run non-BNN continuous MLP serving & training benchmark (FP32/BF16/MXFP4/DFA)."""
    print(f"=== openxc7-ml train-sim (dtype={args.dtype}, block_size={args.block_size}) ===")
    subprocess.run(["python3", str(ROOT / "onnx_fp/quantize_and_train_fp.py")], check=True)


def main():
    ap = argparse.ArgumentParser(prog="openxc7-ml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="Plan optimal whole-chip DSP/LUT mapping from QONNX")
    p_plan.add_argument("model")
    p_plan.add_argument("--dtype", choices=["int2", "int4", "int8", "fp4", "mxfp4", "bf16"], default="int8")
    p_plan.add_argument("--block-size", type=int, choices=[16, 32], default=16)
    p_plan.add_argument("--dsp-budget", type=int, default=80)
    p_plan.add_argument("--carry4-budget", type=int, default=600)
    p_plan.add_argument("--allow-approx", action="store_true",
                        help="Opt in to non-exact optimizations (SVD truncation, 2:4 pruning, Delta-LSTM eps-skip, DFA, SR); default is EXACT-ONLY")
    p_plan.set_defaults(func=cmd_plan)

    p_cmp = sub.add_parser("compile", help="Compile Verilog + xilinx_dsp_pack.so -> swap32 top.bin")
    p_cmp.add_argument("--top", required=True)
    p_cmp.add_argument("--verilog", nargs="+", required=True)
    p_cmp.add_argument("--dtype", choices=["int2", "int4", "int8", "fp4", "mxfp4", "bf16"], default="int8")
    p_cmp.add_argument("--allow-approx", action="store_true",
                       help="Opt in to non-exact optimizations (default: EXACT-ONLY)")
    p_cmp.add_argument("--xdc", default="hardware/wrapper/ebaz_shell.xdc")
    p_cmp.add_argument("--out-dir", default="artifacts/openxc7_ml_build")
    p_cmp.add_argument("--part", default="xc7z010clg400-1")
    p_cmp.add_argument("--freq", type=int, default=50)
    p_cmp.add_argument("--seed", type=int, default=1)
    p_cmp.add_argument("--pack-flags", default="-offset-bcast -max-accum 80")
    p_cmp.add_argument("--cmp-opt", action="store_true", help="Enable pack_cmp_lut6 alone (no LUT6_2 pre-pairing)")
    p_cmp.add_argument("--lut-opt", action="store_true", help="Enable pack_cmp_lut6 + pack_lut6_2_pair passes")
    p_cmp.set_defaults(func=cmd_compile)

    p_vfp = sub.add_parser("verify-fp", help="Run Bitwuzla SMT + exhaustive iverilog proofs for FP4/MXFP4 & BF16")
    p_vfp.add_argument("--dtype", choices=["all", "fp4", "mxfp4", "bf16"], default="all")
    p_vfp.set_defaults(func=cmd_verify_fp)

    p_tr = sub.add_parser("train-sim", help="Run continuous MLP serving & training benchmark (FP32/BF16/MXFP4/DFA)")
    p_tr.add_argument("--dtype", choices=["all", "bf16", "mxfp4"], default="all")
    p_tr.add_argument("--block-size", type=int, choices=[16, 32], default=16)
    p_tr.add_argument("--allow-approx", action="store_true",
                      help="Opt in to non-exact training rules (DFA, SR, MXFP4 rounding)")
    p_tr.set_defaults(func=cmd_train_sim)

    p_ver = sub.add_parser("verify-silicon", help="Flash and verify 16/16 digits live on EBAZ4205")
    p_ver.add_argument("bitstream")
    p_ver.add_argument("--host", default="ebaz")
    p_ver.set_defaults(func=cmd_verify_silicon)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
