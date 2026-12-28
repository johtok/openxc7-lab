#!/usr/bin/env python3
"""
Multi-seed (seed=1..5) routed benchmark comparing baseline synth_xilinx against
the unified xilinx_dsp_pack.so pass on real quantized ML workloads:
  1. gemv_relu_u4xs4    (64 MAC/cyc ReLU UINT4 x signed INT4 weights, 1-bit borrow corr)
  2. sys_u4_8x8_bcast   (64 MAC/cyc UINT4 x UINT4)
  3. sys_u2_240mac_bcast (240 MAC/cyc UINT2 x UINT2, 80/80 DSP48E1)

Outputs structured JSON (results/unified_multiseed.json) and Markdown summary
(docs/unified_pass_benchmark.md).
"""
import json
import statistics
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts" / "unified_multiseed"
ART.mkdir(parents=True, exist_ok=True)
SEEDS = [1, 2, 3, 4, 5]
PART = "xc7z010clg400-1"

BENCHMARKS = [
    {
        "id": "gemv_relu_u4xs4",
        "desc": "64 MAC/cyc ReLU UINT4 x INT4 (borrow-corr)",
        "files": ["benchmarks/micro/wrappers.v", "benchmarks/micro/gemv_relu_u4xs4.v"],
        "top": "wrap_gemv_relu_u4xs4",
        "max_accum": 256,
    },
    {
        "id": "sys_u4_8x8_bcast",
        "desc": "64 MAC/cyc UINT4 x UINT4",
        "files": ["benchmarks/micro/wrappers.v", "benchmarks/micro/sys_u4_8x8_bcast.v"],
        "top": "wrap_sys_u4_8x8_bcast",
        "max_accum": 512,
    },
    {
        "id": "sys_u2_240mac_bcast",
        "desc": "240 MAC/cyc UINT2 x UINT2 (100% DSP)",
        "files": ["benchmarks/micro/wrappers.v", "benchmarks/micro/sys_u2_240mac_bcast.v"],
        "top": "wrap_sys_u2_240mac_bcast",
        "max_accum": 113,
    },
]


def podman(cmd: str, timeout: int = 300) -> tuple[int, str, float]:
    t0 = time.monotonic()
    p = subprocess.run(
        ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:rw",
         "localhost/ebaz-yosys-plugin:0.52", "sh", "-c", cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout,
    )
    return p.returncode, p.stdout, time.monotonic() - t0


def parse_report(path: Path) -> dict:
    r = json.loads(path.read_text())
    u = r.get("utilization", {})
    fmax = next(iter(r.get("fmax", {}).values()), {}).get("achieved")
    return {
        "lut": u.get("SLICE_LUTX", {}).get("used", 0),
        "ff": u.get("SLICE_FFX", {}).get("used", 0),
        "dsp": u.get("DSP48E1", {}).get("used", 0),
        "carry4": u.get("CARRY4", {}).get("used", 0),
        "fmax": round(float(fmax), 2) if fmax is not None else 0.0,
    }


def main():
    results = {}
    for bm in BENCHMARKS:
        bid = bm["id"]
        files_str = " ".join(f"/work/{f}" for f in bm["files"])
        top = bm["top"]
        results[bid] = {"desc": bm["desc"], "base": [], "opt": []}

        # Synthesize base & opt once per benchmark (cached across seeds)
        base_json = ART / f"{bid}_base.json"
        opt_json = ART / f"{bid}_opt.json"

        print(f"=== {bid}: synth base & opt ===")
        rc, out, dt = podman(
            f"yosys -Q -p \"read_verilog -sv {files_str}; synth_xilinx -arch xc7 -top {top}; write_json /work/artifacts/unified_multiseed/{bid}_base.json\""
        )
        assert rc == 0 and base_json.exists(), f"base synth failed for {bid}:\n{out[-1000:]}"

        rc, out, dt = podman(
            f"yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \""
            f"read_verilog -sv {files_str}; hierarchy -check -top {top}; proc; opt -fast; "
            f"xilinx_dsp_pack -max-accum {bm['max_accum']}; "
            f"synth_xilinx -arch xc7 -top {top}; "
            f"write_json /work/artifacts/unified_multiseed/{bid}_opt.json\""
        )
        assert rc == 0 and opt_json.exists(), f"opt synth failed for {bid}:\n{out[-1000:]}"
        for line in out.splitlines():
            if "packed" in line:
                print(" ", line.strip())

        for mode in ("base", "opt"):
            for seed in SEEDS:
                rep = ART / f"{bid}_{mode}_s{seed}.json"
                rc, out, dt = podman(
                    f"nextpnr-xilinx --device {PART} "
                    f"--json /work/artifacts/unified_multiseed/{bid}_{mode}.json "
                    f"-o xdc=/work/benchmarks/micro/ooc_harness.xdc "
                    f"--freq 100 --seed {seed} --timing-allow-fail "
                    f"--report /work/artifacts/unified_multiseed/{bid}_{mode}_s{seed}.json"
                )
                assert rc == 0 and rep.exists(), f"pnr failed {bid} {mode} s{seed}:\n{out[-1000:]}"
                m = parse_report(rep)
                m["seed"] = seed
                m["pnr_s"] = round(dt, 2)
                results[bid][mode].append(m)
                print(f"  {bid} [{mode:4s} s{seed}]: LUT={m['lut']:4d} FF={m['ff']:4d} DSP={m['dsp']:2d} C4={m['carry4']:3d} Fmax={m['fmax']:6.2f} MHz ({dt:.1f}s)")

    out_json = ROOT / "results" / "unified_multiseed.json"
    out_json.write_text(json.dumps(results, indent=2))

    # Write Markdown summary
    lines = [
        "# Unified `xilinx_dsp_pack.so` — 5-Seed Routed Benchmark Report",
        "",
        "Target: `XC7Z010CLG400-1` · Seeds: `1..5` · All RTL unmodified & pragma-free · Pass: `patches/yosys/xilinx_dsp_pack.so`",
        "",
        "| Benchmark | Mode | DSP48E1 | `SLICE_LUTX` | `SLICE_FFX` | CARRY4 | Fmax mean (min–max) MHz | P&R mean (s) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for bid, data in results.items():
        for mode in ("base", "opt"):
            rows = data[mode]
            fmaxs = [r["fmax"] for r in rows]
            pnrs = [r["pnr_s"] for r in rows]
            star = "*" if max(fmaxs) > 464.0 else ""
            label = "Baseline" if mode == "base" else "**`xilinx_dsp_pack`**"
            lines.append(
                f"| `{bid}` ({data['desc']}) | {label} | {rows[0]['dsp']} | {rows[0]['lut']} | "
                f"{rows[0]['ff']} | {rows[0]['carry4']} | "
                f"{statistics.mean(fmaxs):.1f}{star} ({min(fmaxs):.1f}–{max(fmaxs):.1f}) | "
                f"{statistics.mean(pnrs):.1f}s |"
            )
    lines += [
        "",
        "*`Fmax` values marked `*` exceed the XC7Z010-1 DS187 `DSP48E1` silicon limit (~`464 MHz`) due to missing internal/min-period arcs in `nextpnr-xilinx 7077312a` (see [nextpnr_dsp_timing_issue.md](nextpnr_dsp_timing_issue.md)).*",
        "",
    ]
    md_path = ROOT / "docs" / "unified_pass_benchmark.md"
    md_path.write_text("\n".join(lines))
    print(f"\nWrote {out_json} and {md_path}")


if __name__ == "__main__":
    main()
