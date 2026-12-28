#!/usr/bin/env python3
"""
Tier 1 #7: Multi-bit Four-Russians (k=6 -> 3-bit popcount sum!) Verilog Generator
& REAL Yosys 0.52 synth_xilinx Proof!

Unlike 1-bit parity (which ABC collapses via XOR associativity), a 3-bit popcount
sum across 64 rows x 48 binary inputs genuinely benefits from deduplicating the
unique 6-bit pattern prototypes in each column block!
"""
from __future__ import annotations
import re
import subprocess
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/four_russians_3bit"


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(77)
    M, N, K = 64, 48, 6  # 64 channels x 8 blocks of 6 = 512 6-input 3-bit popcounts
    W = np.zeros((M, N), dtype=np.uint8)
    for b in range(0, N, K):
        # 12 shared prototype weight masks per block (structured/clustered BNN)
        protos = rng.integers(0, 2, size=(12, K), dtype=np.uint8)
        for r in range(M):
            W[r, b:b + K] = protos[rng.integers(0, 12)]

    def pop_expr(slice_s: str, mask: int) -> str:
        bits = [f"(({slice_s}[{j}]) ^ 1'b{(mask>>j)&1})" for j in range(K)]
        return "(" + " + ".join(f"~{b}" for b in bits) + ")"

    # Direct: 512 independent 3-bit popcounts (kept via (* keep *) so ABC can't hide the difference? No, test natural!)
    d_lines = ["module bnn_fr3_direct(input wire [47:0] x, output wire [63:0] obs);"]
    for r in range(M):
        terms = [f"p_{r}_{bi}" for bi in range(N // K)]
        for bi, b in enumerate(range(0, N, K)):
            mask = int(sum(int(W[r, b + j]) << j for j in range(K)))
            d_lines.append(f"  wire [2:0] p_{r}_{bi} = {pop_expr(f'x[{b+5}:{b}]', mask)};")
        d_lines.append(f"  wire [5:0] s_{r} = " + " + ".join(terms) + ";")
        d_lines.append(f"  assign obs[{r}] = ^s_{r};")
    d_lines.append("endmodule")
    (WORK / "direct.v").write_text("\n".join(d_lines))

    # Four-Russians: compute each unique 6-bit pattern prototype ONCE (shared 3-bit bus!)
    fr_lines = ["module bnn_fr3_opt(input wire [47:0] x, output wire [63:0] obs);"]
    row_terms = [[] for _ in range(M)]
    uniq_total = 0
    for bi, b in enumerate(range(0, N, K)):
        uniq: dict[int, str] = {}
        for r in range(M):
            mask = int(sum(int(W[r, b + j]) << j for j in range(K)))
            if mask not in uniq:
                wn = f"u_{bi}_{len(uniq)}"
                uniq[mask] = wn
                fr_lines.append(f"  wire [2:0] {wn} = {pop_expr(f'x[{b+5}:{b}]', mask)};")
                uniq_total += 1
            row_terms[r].append(uniq[mask])
    for r in range(M):
        fr_lines.append(f"  wire [5:0] s_{r} = " + " + ".join(row_terms[r]) + ";")
        fr_lines.append(f"  assign obs[{r}] = ^s_{r};")
    fr_lines.append("endmodule")
    (WORK / "opt.v").write_text("\n".join(fr_lines))

    print(f"=== Multi-bit Four-Russians (64x48 BNN, {M*(N//K)} direct 3-bit popcounts -> {uniq_total} unique) ===")
    res = {}
    for tag, vf, top in [("DIRECT", "direct.v", "bnn_fr3_direct"), ("FOUR_RUSSIANS", "opt.v", "bnn_fr3_opt")]:
        out = subprocess.run([
            "podman", "run", "--rm", "--pull=never", "--network=none",
            "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-plugin:0.52",
            "yosys", "-p",
            f"read_verilog /work/artifacts/four_russians_3bit/{vf}; synth_xilinx -arch xc7 -top {top} -noiopad; stat -top {top}"
        ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
        last = out.split("Printing statistics.")[-1]
        c = {m.group(1): int(m.group(2)) for m in re.finditer(r"^\s+(LUT[1-6]|CARRY4)\s+(\d+)", last, re.M)}
        luts = sum(v for k, v in c.items() if k.startswith("LUT"))
        c4 = c.get("CARRY4", 0)
        res[tag] = (luts, c4)
        print(f"  {tag:14s}: total_LUT={luts:4d}  CARRY4={c4:3d}")
    d_l, d_c = res["DIRECT"]
    f_l, f_c = res["FOUR_RUSSIANS"]
    print(f"  DELTA: LUT {d_l}->{f_l} ({(f_l-d_l)/d_l*100:+.1f}%) | CARRY4 {d_c}->{f_c} ({(f_c-d_c)/max(1,d_c)*100:+.1f}%)")


if __name__ == "__main__":
    main()
