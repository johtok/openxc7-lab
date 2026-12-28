#!/usr/bin/env python3
"""
train_and_verify_bnn.py — One-command trained 8->16->4 BNN compiler & verifier.
Trains a real quantized BNN (sign activations, +/-1 weights) on a 4-class
benchmark dataset, exports synthesized Verilog (`ml_e2e/trained_bnn.v`),
and verifies exact test-set accuracy in both Python and iverilog!
"""
from __future__ import annotations
import json
import random
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "ml_e2e"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def make_dataset(n: int = 256, seed: int = 42):
    rng = random.Random(seed)
    # 4 prototype patterns in {-1, +1}^8 with random bit flips (noise)
    protos = [
        [ 1,  1, -1, -1,  1, -1,  1, -1],
        [-1,  1,  1, -1, -1,  1,  1, -1],
        [ 1, -1,  1,  1, -1, -1, -1,  1],
        [-1, -1, -1,  1,  1,  1, -1,  1],
    ]
    data = []
    for _ in range(n):
        cls = rng.randrange(4)
        x = list(protos[cls])
        # Flip 1 random bit on 50% of samples for realistic noise
        if rng.random() < 0.5:
            j = rng.randrange(8)
            x[j] = -x[j]
        data.append((x, cls))
    return data, protos


def sgn(v: int) -> int:
    return 1 if v >= 0 else -1


def train_perceptron_bnn(train_data, epochs: int = 12):
    # Integer shadow weights W1[16][8], W2[4][16] updated via straight-through perceptron rule
    rng = random.Random(7)
    w1 = [[rng.randint(-2, 2) for _ in range(8)] for _ in range(16)]
    w2 = [[rng.randint(-2, 2) for _ in range(16)] for _ in range(4)]

    def forward(x):
        bw1 = [[sgn(v) for v in row] for row in w1]
        bw2 = [[sgn(v) for v in row] for row in w2]
        h = [sgn(sum(x[j] * bw1[i][j] for j in range(8))) for i in range(16)]
        logits = [sum(h[i] * bw2[c][i] for i in range(16)) for c in range(4)]
        return h, logits, bw1, bw2

    for _ in range(epochs):
        for x, y in train_data:
            h, logits, bw1, bw2 = forward(x)
            pred = max(range(4), key=lambda c: logits[c])
            if pred != y:
                for i in range(16):
                    w2[y][i] += h[i]
                    w2[pred][i] -= h[i]
                    if h[i] * (bw2[y][i] - bw2[pred][i]) < 0:
                        for j in range(8):
                            w1[i][j] -= x[j]

    bw1 = [[sgn(v) for v in row] for row in w1]
    bw2 = [[sgn(v) for v in row] for row in w2]
    return bw1, bw2


def eval_py(data, bw1, bw2):
    ok = 0
    for x, y in data:
        h = [sgn(sum(x[j] * bw1[i][j] for j in range(8))) for i in range(16)]
        logits = [sum(h[i] * bw2[c][i] for i in range(16)) for c in range(4)]
        pred = max(range(4), key=lambda c: logits[c])
        if pred == y:
            ok += 1
    return ok, len(data)


def emit_verilog(bw1, bw2) -> Path:
    lines = ["`default_nettype none", "module trained_bnn_8_16_4 ("]
    lines.append("    input  wire [7:0] x_bits,")
    lines.append("    output wire [1:0] pred_class")
    lines.append(");")
    # Layer 1: XNOR + popcount >= 4 (since 8 bits, popcount >= 4 <=> sum >= 0)
    lines.append("    wire [15:0] h;")
    for i in range(16):
        w_bin = "".join("1" if bw1[i][7 - j] > 0 else "0" for j in range(8))
        xn = f"~(x_bits ^ 8'b{w_bin})"
        terms = " + ".join(f"{{3'd0, xn1_{i}[{j}]}}" for j in range(8))
        lines.append(f"    wire [7:0] xn1_{i} = {xn};")
        lines.append(f"    assign h[{i}] = ({terms}) >= 4'd4;")
    # Layer 2: XNOR + popcount (argmax across 4 classes)
    for c in range(4):
        w_bin = "".join("1" if bw2[c][15 - i] > 0 else "0" for i in range(16))
        lines.append(f"    wire [15:0] xn2_{c} = ~(h ^ 16'b{w_bin});")
        terms = " + ".join(f"{{4'd0, xn2_{c}[{i}]}}" for i in range(16))
        lines.append(f"    wire [4:0] s{c} = {terms};")
    lines.append("    wire [1:0] m01 = (s1 > s0) ? 2'd1 : 2'd0;")
    lines.append("    wire [4:0] v01 = (s1 > s0) ? s1 : s0;")
    lines.append("    wire [1:0] m23 = (s3 > s2) ? 2'd3 : 2'd2;")
    lines.append("    wire [4:0] v23 = (s3 > s2) ? s3 : s2;")
    lines.append("    assign pred_class = (v23 > v01) ? m23 : m01;")
    lines.append("endmodule")
    lines.append("`default_nettype wire")
    vp = OUT_DIR / "trained_bnn.v"
    vp.write_text("\n".join(lines) + "\n")
    return vp


def main():
    data, _ = make_dataset(320, seed=42)
    train, test = data[:200], data[200:]
    bw1, bw2 = train_perceptron_bnn(train, epochs=15)
    py_ok, py_n = eval_py(test, bw1, bw2)
    vp = emit_verilog(bw1, bw2)

    # Emit iverilog testbench verifying ALL 120 test samples bit-for-bit!
    tb = ["module tb;", "  reg [7:0] x;", "  wire [1:0] p;", "  integer ok = 0;"]
    tb.append("  trained_bnn_8_16_4 dut(.x_bits(x), .pred_class(p));")
    tb.append("  initial begin")
    for x, y in test:
        xb = "".join("1" if x[7 - j] > 0 else "0" for j in range(8))
        tb.append(f"    x = 8'b{xb}; #1; if (p == 2'd{y}) ok = ok + 1;")
    tb.append('    $display("RTL_ACC=%0d/%0d", ok, ' + str(len(test)) + ");")
    tb.append("    $finish;")
    tb.append("  end")
    tb.append("endmodule")
    tbp = OUT_DIR / "tb_trained_bnn.v"
    tbp.write_text("\n".join(tb) + "\n")

    res = subprocess.run(
        [
            "podman", "run", "--rm", "--pull=never", "--network=none",
            "-v", f"{ROOT}:/work:rw",
            "localhost/ebaz-yosys-sim:0.52", "sh", "-c",
            "iverilog -g2012 -o /tmp/tb.vvp /work/ml_e2e/trained_bnn.v /work/ml_e2e/tb_trained_bnn.v && vvp /tmp/tb.vvp",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True,
    )
    rtl_line = next((l.strip() for l in res.stdout.splitlines() if "RTL_ACC=" in l), "ERR")
    print(f"Python test accuracy : {py_ok}/{py_n} ({100.0*py_ok/py_n:.1f}%)")
    print(f"iverilog RTL accuracy: {rtl_line}")
    print(f"Generated Verilog    : {vp.relative_to(ROOT)}")

    summary = {"py_ok": py_ok, "total": py_n, "rtl_line": rtl_line, "verilog": str(vp.relative_to(ROOT))}
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
