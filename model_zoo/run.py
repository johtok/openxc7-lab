#!/usr/bin/env python3
"""One-command EBAZ4205 Model Zoo runner.

Flashes the verified bitstream for a model, unlocks SLCR, sets its verified
FCLK0 clock (read-back checked), runs the ARM benchmark, and restores
FCLK0 = 50.00 MHz (0x00400800) with SLCR re-locked (0x767B).
"""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "model_zoo" / "registry.json"

CLK_REGS = {
    25.0:   "0x00800800",
    50.0:   "0x00400800",
    66.67:  "0x00400600",
    80.0:   "0x00400500",
    100.0:  "0x00400400",
    133.33: "0x00400300",
}

TARGETS = {
    "mnist_full_bf16_mlp": {
        "bin": "artifacts/shells/ebaz_hp01_bf16_mnist/top.bin",
        "runner": "/tmp/bf16_mnist_runner",
        "model": "/tmp/mnist_bf16.ebfp16",
        "mhz": 80.0,
    },
    "mnist_full_fp32_mlp": {
        "bin": "artifacts/shells/ebaz_hp01_fp32_mnist/top.bin",
        "runner": "/tmp/fp32_mnist_runner",
        "model": "/tmp/mnist_fp32.ebfp32",
        "mhz": 80.0,
    },
    "digits_native_bf16_mlp": {
        "bin": "artifacts/shells/ebaz_hp01_bf16_mlp_p5/top.bin",
        "runner": "/tmp/bf16_mlp_runner",
        "model": "/tmp/digits_bf16.ebfp16",
        "mhz": 100.0,
    },
    "digits_native_fp32_mlp": {
        "bin": "artifacts/shells/ebaz_hp01_fp32_mlp_p4/top.bin",
        "runner": "/tmp/fp32_mlp_runner",
        "model": "/tmp/digits_fp32.ebfp32",
        "mhz": 100.0,
    },
    "deepfilternet3_erb_gru_df5": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_dfn3_df5/top.bin",
        "runner": "/tmp/bfp8_dfn3_df5_runner",
        "model": "/tmp/bfp8_dfn3_erb_gru.ebfp8dfn3",
        "mhz": 66.67,
    },
    "speech_commands_kws_cnn": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_cnn_dsp32/top.bin",
        "runner": "/tmp/bfp8_cnn_runner",
        "model": "/tmp/bfp8_cnn_kws.ebfp8cnn",
        "mhz": 133.33,
    },
    "speech_commands_kws_lstm": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_lstm_dsp32/top.bin",
        "runner": "/tmp/bfp8_lstm_runner",
        "model": "/tmp/bfp8_lstm_kws.ebfp8lstm",
        "mhz": 100.0,
    },
    "cifar10_tiny_cnn_g28": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_cnn_dsp32/top.bin",
        "runner": "/tmp/bfp8_cnn_runner",
        "model": "/tmp/bfp8_cnn_cifar10.ebfp8cnn",
        "mhz": 133.33,
    },
    "cifar10_rgb_tiny_cnn": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_rgb_cnn_dsp32/top.bin",
        "runner": "/tmp/bfp8_rgb_cnn_runner",
        "model": "/tmp/bfp8_rgb_cnn_cifar10.ebfp8cnn",
        "mhz": 100.0,
    },
    "mnist_tiny_vit": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_vit_dsp32/top.bin",
        "runner": "/tmp/bfp8_vit_runner",
        "model": "/tmp/bfp8_tiny_vit.ebfp8vit",
        "mhz": 80.0,
    },
    "fashion_mnist_tiny_vit": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_vit_dsp32/top.bin",
        "runner": "/tmp/bfp8_vit_runner",
        "model": "/tmp/bfp8_fashion_tiny_vit.ebfp8vit",
        "mhz": 100.0,
    },
    "mnist_tiny_vit_ffn": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_vit_ffn_dsp32/top.bin",
        "runner": "/tmp/bfp8_vit_ffn_runner",
        "model": "/tmp/bfp8_tiny_vit_ffn.ebfp8vffn",
        "mhz": 66.67,
    },
    "fashion_mnist_tiny_vit_ffn": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_vit_ffn_dsp32/top.bin",
        "runner": "/tmp/bfp8_vit_ffn_runner",
        "model": "/tmp/bfp8_fashion_tiny_vit_ffn.ebfp8vffn",
        "mhz": 80.0,
    },
    "mnist_onfpga_train_amaranth": {
        "bin": "artifacts/shells/ebaz_hp01_am_mnist_train/top.bin",
        "runner": "/tmp/am_mnist_train_runner",
        "model": "/tmp/mnist_train_am.bin",
        "mhz": 80.0,
    },
    "fashion_mnist_onfpga_train_amaranth": {
        "bin": "artifacts/shells/ebaz_hp01_am_mnist_train/top.bin",
        "runner": "/tmp/am_mnist_train_runner",
        "model": "/tmp/fashion_mnist_train_am.bin",
        "mhz": 80.0,
    },
    "mnist_onfpga_train16_amaranth": {
        "bin": "artifacts/shells/ebaz_hp01_am_train16/top.bin",
        "runner": "/tmp/am_train16_runner",
        "model": "/tmp/mnist_train_am.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_onfpga_train16_amaranth": {
        "bin": "artifacts/shells/ebaz_hp01_am_train16/top.bin",
        "runner": "/tmp/am_train16_runner",
        "model": "/tmp/fashion_mnist_train_am.bin",
        "mhz": 66.67,
    },
    "mnist_onfpga_train16_v2_dma": {
        "bin": "artifacts/shells/ebaz_hp01_am_train16_v2/top.bin",
        "runner": "/tmp/am_train16_v2_runner",
        "model": "/tmp/mnist_train_am.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_onfpga_train16_v2_dma": {
        "bin": "artifacts/shells/ebaz_hp01_am_train16_v2/top.bin",
        "runner": "/tmp/am_train16_v2_runner",
        "model": "/tmp/fashion_mnist_train_am.bin",
        "mhz": 66.67,
    },
    "mnist_onfpga_train16_v3_pipe": {
        "bin": "artifacts/shells/ebaz_hp01_am_train16_v3/top.bin",
        "runner": "/tmp/am_train16_v3_runner",
        "model": "/tmp/mnist_train_am.bin",
        "mhz": 66.67,
    },
    "mnist_784_256_10_ddr_train": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr/top.bin",
        "runner": "/tmp/am_train_ddr_runner",
        "model": "/tmp/mnist_train_256.bin",
        "mhz": 80.0,
    },
    "mnist_784_128_10_ddr_train": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr/top.bin",
        "runner": "/tmp/am_train_ddr_runner",
        "model": "/tmp/mnist_train_128.bin",
        "mhz": 80.0,
    },
    "mnist_784_256_10_ddr_b32": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr_b32/top.bin",
        "runner": "/tmp/am_train_ddr_b32_runner",
        "model": "/tmp/mnist_train_256.bin",
        "mhz": 80.0,
    },
    "mnist_784_128_10_ddr_b32": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr_b32/top.bin",
        "runner": "/tmp/am_train_ddr_b32_runner",
        "model": "/tmp/mnist_train_128.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_784_256_10_ddr_b32": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr_b32/top.bin",
        "runner": "/tmp/am_train_ddr_b32_runner",
        "model": "/tmp/fashion_train_256.bin",
        "mhz": 80.0,
    },
    "mnist_784_512_10_ddr_b32": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr_512/top.bin",
        "runner": "/tmp/am_train_ddr_512_runner",
        "model": "/tmp/mnist_train_512.bin",
        "mhz": 80.0,
    },
    "fashion_mnist_784_512_10_ddr_b32": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_ddr_512/top.bin",
        "runner": "/tmp/am_train_ddr_512_runner",
        "model": "/tmp/fashion_train_512.bin",
        "mhz": 80.0,
    },
    "mnist_784_256_10_int8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_int8sr/top.bin",
        "runner": "/tmp/am_train_int8sr_runner",
        "model": "/tmp/mnist_train_256.bin",
        "mhz": 66.67,
    },
    "mnist_784_512_10_int8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_int8sr/top.bin",
        "runner": "/tmp/am_train_int8sr_runner",
        "model": "/tmp/mnist_train_512.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_784_512_10_int8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_int8sr/top.bin",
        "runner": "/tmp/am_train_int8sr_runner",
        "model": "/tmp/fashion_train_512.bin",
        "mhz": 66.67,
    },
    "mnist_784_512_10_bfp8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_bfp8sr/top.bin",
        "runner": "/tmp/am_train_bfp8sr_e0",
        "model": "/tmp/mnist_train_512.bin",
        "mhz": 50.0,
    },
    "mnist_784_512_10_q8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_q8sr_1024/top.bin",
        "runner": "/tmp/am_train_q8sr_1024_runner",
        "model": "/tmp/mnist_train_512.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_784_512_10_q8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_q8sr_1024/top.bin",
        "runner": "/tmp/am_train_q8sr_1024_runner",
        "model": "/tmp/fashion_train_512.bin",
        "mhz": 66.67,
    },
    "mnist_784_1024_10_q8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_q8sr_1024/top.bin",
        "runner": "/tmp/am_train_q8sr_1024_runner",
        "model": "/tmp/mnist_train_1024.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_784_1024_10_q8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_q8sr_1024/top.bin",
        "runner": "/tmp/am_train_q8sr_1024_runner",
        "model": "/tmp/fashion_train_1024.bin",
        "mhz": 66.67,
    },
    "mnist_full60k_512_q8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_q8sr_1024/top.bin",
        "runner": "/tmp/am_train_q8sr_1024_runner",
        "model": "/tmp/mnist_60k_512.bin",
        "mhz": 66.67,
    },
    "fashion_mnist_full60k_512_q8sr": {
        "bin": "artifacts/shells/ebaz_hp01_am_train_q8sr_1024/top.bin",
        "runner": "/tmp/am_train_q8sr_1024_runner",
        "model": "/tmp/fashion_60k_512.bin",
        "mhz": 66.67,
    },
    "digits_onfpga_train_mlp": {
        "bin": "artifacts/shells/ebaz_hp01_bfp8_train_v4/top.bin",
        "runner": "/tmp/bfp8_train_runner",
        "model": "/tmp/digits_train.bin",
        "mhz": 80.0,
    },
}


def main() -> int:
    ap = argparse.ArgumentParser(description="Run a live-verified model on EBAZ4205.")
    ap.add_argument("--list", action="store_true", help="List available models.")
    ap.add_argument("--model", help="Model name from model_zoo/registry.json.")
    ap.add_argument("--host", default="ebaz", help="SSH host (default: ebaz).")
    ap.add_argument("--mhz", type=float, default=None, help="Override verified FCLK0 MHz.")
    args = ap.parse_args()

    if args.list or not args.model:
        data = json.loads(REGISTRY.read_text())
        print(f"Platform: {data['platform']}")
        for m in data["models"]:
            if m.get("status") == "verified_live":
                runnable = "*" if m["name"] in TARGETS else " "
                print(f" [{runnable}] {m['name']:30s} {m.get('overlay_id', ''):10s} {m.get('precision', '')}")
        print("\n[*] directly runnable via: python3 model_zoo/run.py --model <name>")
        return 0

    spec = TARGETS.get(args.model)
    if not spec:
        print(f"Unknown or unmapped model: {args.model}", file=sys.stderr)
        return 2

    mhz = args.mhz if args.mhz is not None else spec["mhz"]
    reg = CLK_REGS.get(mhz)
    if not reg:
        print(f"Unsupported clock {mhz} MHz; choose from {sorted(CLK_REGS)}", file=sys.stderr)
        return 2

    bit = ROOT / spec["bin"]
    if not bit.exists():
        print(f"Missing bitstream: {bit}", file=sys.stderr)
        return 2

    remote_bin = f"/tmp/{args.model}.bin"
    subprocess.run(["scp", "-q", str(bit), f"{args.host}:{remote_bin}"], check=True)
    cmd = (
        f"set -e; sh /tmp/reload_safe.sh {remote_bin}; "
        f"devmem 0xF8000008 32 0xDF0D; devmem 0xF8000170 32 {reg}; "
        f"echo \"FCLK0_CTRL=$(devmem 0xF8000170 32) (target {mhz:.2f} MHz)\"; "
        f"{spec['runner']} {spec['model']} {mhz:.2f}; "
        f"devmem 0xF8000170 32 0x00400800; devmem 0xF8000004 32 0x767B"
    )
    subprocess.run(["ssh", args.host, cmd], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
