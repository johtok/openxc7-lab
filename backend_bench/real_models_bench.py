#!/usr/bin/env python3
"""Compare Amaranth HDL vs Calyx IR across 5 real ML architectures on XC7Z010:
  1. mobilenetv2_invres : MobileNetV2 Inverted Residual (PW16->64, DW3x3->64, PW64->16)
  2. resnet_bottleneck  : ResNet Bottleneck (1x1 64->16, 3x3 16->16, 1x1 16->64)
  3. gpt_micro_block    : Micro-GPT/BERT Transformer Block (Q,K,V,O + FFN 32->128->32)
  4. dfn3_erb_gru       : DeepFilterNet3 ERB+GRU+Gain (enc, rz, ni, nh, gain)
  5. mnist_mlp_784      : Full MNIST MLP (784->64->32->16)

Uses the EXACT same LayerOp IR driving both emit_amaranth and emit_calyx,
wrapping our real bfp8_dot4x16_sm_dsp32 (32 DSP48E1, 64 MAC/cyc) primitive.
"""
from __future__ import annotations
import json
import subprocess
import time
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ir_gen import LayerOp, emit_amaranth, emit_calyx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "backend_bench" / "real_out"
OUT.mkdir(parents=True, exist_ok=True)


def make_ops(specs: list[tuple[str, int, int, int, bool]]) -> list[LayerOp]:
    ops = []
    w_base = 0
    for name, in_d, out_d, sh, relu in specs:
        op = LayerOp(name=name, in_dim=in_d, out_dim=out_d, shift=sh, relu=relu, w_base=w_base)
        ops.append(op)
        w_base += op.n_groups * op.n_kt
    return ops


MODELS: dict[str, list[LayerOp]] = {
    "mobilenetv2_invres": make_ops([
        ("pw_exp",  16, 64, 6, True),   # 1x1 expand (ReLU6 proxy)
        ("dw_3x3",  64, 64, 7, True),   # 3x3 spatial mix
        ("pw_proj", 64, 16, 8, False),  # linear bottleneck
    ]),
    "resnet_bottleneck": make_ops([
        ("reduce",  64, 16, 6, True),
        ("conv3x3", 16, 16, 6, True),
        ("expand",  16, 64, 7, True),
    ]),
    "gpt_micro_block": make_ops([
        ("wq",   32,  32, 8, False),
        ("wk",   32,  32, 8, False),
        ("wv",   32,  32, 8, False),
        ("wo",   32,  32, 8, False),
        ("ffn1", 32, 128, 6, True),
        ("ffn2", 128, 32, 8, False),
    ]),
    "dfn3_erb_gru": make_ops([
        ("enc",  32, 32, 9, True),
        ("rz",   64, 64, 8, False),
        ("ni",   32, 32, 8, False),
        ("nh",   32, 32, 8, False),
        ("gain", 32, 32, 10, False),
    ]),
    "mnist_mlp_784": make_ops([
        ("fc1", 784, 64, 8, True),
        ("fc2",  64, 32, 7, True),
        ("fc3",  32, 16, 6, False),
    ]),
}


def yosys_synth_and_ltp(yosys_cmd: str, json_rel: str, top: str) -> tuple[dict, int]:
    p = subprocess.run(
        [
            "podman", "run", "--rm", "--pull=never", "--network=none",
            "--cap-drop=all", "--security-opt=no-new-privileges",
            "-v", f"{ROOT}:/work:rw",
            "localhost/ebaz-openxc7:2026-11-28",
            "yosys", "-p", f"{yosys_cmd}; write_json /work/{json_rel}; ltp -noff",
        ],
        capture_output=True, text=True, check=True,
    )
    ltp = -1
    for line in (p.stdout + p.stderr).splitlines():
        if "Longest topological path" in line and "length=" in line:
            try:
                ltp = int(line.split("length=")[1].split(")")[0])
            except Exception:
                pass
    m = json.load(open(ROOT / json_rel))["modules"][top]
    c = Counter(v["type"] for v in m["cells"].values())
    stats = {
        "luts": sum(v for k, v in c.items() if k.startswith("LUT")),
        "ffs": sum(v for k, v in c.items() if k.startswith("FD")),
        "carry4": c.get("CARRY4", 0),
        "dsp": c.get("DSP48E1", 0),
    }
    return stats, ltp


def main() -> None:
    rows = []
    print(f"{'Model':20s} {'Backend':9s} {'Slots':>5s} {'LUTs':>5s} {'FFs':>5s} {'C4':>4s} {'DSP':>3s} {'LTP':>4s} {'Gen(ms)':>8s}")
    print("-" * 74)
    for mname, ops in MODELS.items():
        slots = sum(op.n_groups * op.n_kt for op in ops)
        # Amaranth
        t0 = time.perf_counter()
        il_path = OUT / f"{mname}.il"
        emit_amaranth(f"ir_{mname}_am", ops, il_path)
        am_ms = (time.perf_counter() - t0) * 1e3
        am_stats, am_ltp = yosys_synth_and_ltp(
            f"read_rtlil /work/backend_bench/real_out/{mname}.il; "
            f"read_verilog -sv /work/rtl/fp/bf16_mul_2lane_dsp.v /work/rtl/fp/bfp8_dot4x16_sm_dsp32.v; "
            f"synth_xilinx -flatten -abc9 -arch xc7 -top ir_{mname}_am",
            f"backend_bench/real_out/{mname}_am.json",
            f"ir_{mname}_am",
        )
        print(f"{mname:20s} {'Amaranth':9s} {slots:5d} {am_stats['luts']:5d} {am_stats['ffs']:5d} {am_stats['carry4']:4d} {am_stats['dsp']:3d} {am_ltp:4d} {am_ms:8.1f}")
        rows.append({"model": mname, "backend": "Amaranth", "slots": slots, **am_stats, "ltp": am_ltp, "gen_ms": round(am_ms, 1)})

        # Calyx
        t0 = time.perf_counter()
        fut_path = OUT / f"{mname}.futil"
        sv_path = OUT / f"{mname}.sv"
        emit_calyx(ops, fut_path)
        cp = subprocess.run(
            ["/tmp/calyx/target/release/calyx", "-l", "/tmp/calyx", "-d", "compile-static", "-d", "static-promotion", "-b", "verilog", "--synthesis", str(fut_path)],
            capture_output=True, text=True, check=True,
        )
        sv = cp.stdout.replace("$fatal", "// $fatal").replace("$error", "// $error")
        sv_path.write_text(sv)
        cx_ms = (time.perf_counter() - t0) * 1e3
        cx_stats, cx_ltp = yosys_synth_and_ltp(
            f"read_verilog -sv /work/rtl/fp/bf16_mul_2lane_dsp.v /work/backend_bench/real_out/{mname}.sv; "
            f"synth_xilinx -flatten -abc9 -arch xc7 -top main",
            f"backend_bench/real_out/{mname}_cx.json",
            "main",
        )
        print(f"{mname:20s} {'Calyx':9s} {slots:5d} {cx_stats['luts']:5d} {cx_stats['ffs']:5d} {cx_stats['carry4']:4d} {cx_stats['dsp']:3d} {cx_ltp:4d} {cx_ms:8.1f}")
        rows.append({"model": mname, "backend": "Calyx", "slots": slots, **cx_stats, "ltp": cx_ltp, "gen_ms": round(cx_ms, 1)})

    (OUT / "summary.json").write_text(json.dumps(rows, indent=2))
    print(f"\nSaved {OUT / 'summary.json'}")


if __name__ == "__main__":
    main()
