#!/usr/bin/env python3
"""
Method of Four Russians (k=6) -> Real Synthesizable Verilog Generator & Yosys Check.
Compares direct 64x64 constant-weight BNN layer vs Four-Russians deduplicated LUT6 bank.
"""
from __future__ import annotations
import re
import subprocess
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/four_russians_yosys"


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(11)
    M, N, K = 64, 48, 6  # 64 outputs x 48 binary inputs = 3,072 MACs (8 blocks of 6)
    W = np.zeros((M, N), dtype=np.uint8)
    for b in range(0, N, K):
        # 12 shared prototype patterns per 6-bit block (structured/pruned BNN)
        protos = rng.integers(0, 2, size=(12, K), dtype=np.uint8)
        for r in range(M):
            W[r, b:b + K] = protos[rng.integers(0, 12)]

    # 1. Direct Verilog
    d_lines = ["module bnn_fr_direct(input wire [47:0] x, output wire [63:0] obs);"]
    for r in range(M):
        terms = []
        for b in range(0, N, K):
            mask = int(sum(int(W[r, b + j]) << j for j in range(K)))
            # popcount of ~(x_slice ^ mask)
            init = 0
            for a in range(64):
                p = bin((~(a ^ mask)) & 0x3F).count("1")
                if p & 1:
                    init |= (1 << a)
            terms.append(f"((^((~(x[{b+5}:{b}] ^ 6'h{mask:02X})))))")
        d_lines.append(f"  assign obs[{r}] = " + " ^ ".join(terms) + ";")
    d_lines.append("endmodule")
    (WORK / "direct.v").write_text("\n".join(d_lines))

    # 2. Four-Russians deduplicated Verilog (compute each unique 6-bit pattern ONCE!)
    fr_lines = ["module bnn_fr_opt(input wire [47:0] x, output wire [63:0] obs);"]
    row_exprs = [[] for _ in range(M)]
    uniq_total = 0
    for bi, b in enumerate(range(0, N, K)):
        uniq: dict[int, str] = {}
        for r in range(M):
            mask = int(sum(int(W[r, b + j]) << j for j in range(K)))
            if mask not in uniq:
                wn = f"p_{bi}_{len(uniq)}"
                uniq[mask] = wn
                fr_lines.append(f"  wire {wn} = ^( ~(x[{b+5}:{b}] ^ 6'h{mask:02X}) );")
                uniq_total += 1
            row_exprs[r].append(uniq[mask])
    for r in range(M):
        fr_lines.append(f"  assign obs[{r}] = " + " ^ ".join(row_exprs[r]) + ";")
    fr_lines.append("endmodule")
    (WORK / "opt.v").write_text("\n".join(fr_lines))

    print(f"=== Four-Russians Verilog Generator (64x48 BNN, {M*(N//K)} direct 6-bit blocks -> {uniq_total} unique) ===")
    for tag, vf, top in [("DIRECT", "direct.v", "bnn_fr_direct"), ("FOUR_RUSSIANS", "opt.v", "bnn_fr_opt")]:
        out = subprocess.run([
            "podman", "run", "--rm", "--pull=never", "--network=none",
            "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-plugin:0.52",
            "yosys", "-p",
            f"read_verilog /work/artifacts/four_russians_yosys/{vf}; synth_xilinx -arch xc7 -top {top} -noiopad; stat -top {top}"
        ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
        last = out.split("Printing statistics.")[-1]
        c = {m.group(1): int(m.group(2)) for m in re.finditer(r"^\s+(LUT[1-6])\s+(\d+)", last, re.M)}
        tot_lut = sum(c.values())
        print(f"  {tag:14s}: total_LUT={tot_lut:4d}  breakdown={c}")


if __name__ == "__main__":
    main()
