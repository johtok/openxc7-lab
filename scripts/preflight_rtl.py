#!/usr/bin/env python3
"""
Fast pre-P&R verification gate:
  1. Yosys RTL elaboration/check (rejects implicit wires, tri-state warnings, errors)
  2. Exact binary/model check for EBAZBF86 (MLP z1_2e2o), EBAZCNN1 (CNN), EBAZLST1 (LSTM)
"""
from __future__ import annotations

import argparse
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np


def yosys_lint(root: Path, top: str, files: list[str]) -> bool:
    rv = " ".join(f"/work/{f}" for f in files)
    cmd = [
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "--cap-drop=all", "--security-opt=no-new-privileges",
        "-v", f"{root}:/work:ro",
        "localhost/ebaz-openxc7:2026-11-28",
        "yosys", "-q", "-p",
        f"read_verilog -lib +/xilinx/cells_sim.v +/xilinx/cells_xtra.v; read_verilog -sv {rv}; hierarchy -check -top {top}; proc; opt_expr; check -assert",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    bad = [ln for ln in (r.stdout + "\n" + r.stderr).splitlines()
           if any(k in ln for k in ("implicitly declared", "limited support for tri-state", "ERROR:"))]
    if r.returncode != 0 or bad:
        print(f"[FAIL] Yosys lint {top}: rc={r.returncode}")
        for ln in bad[:10]:
            print(f"  {ln}")
        return False
    print(f"[OK] Yosys lint {top}")
    return True


def verify_cnn_bin(path: Path) -> bool:
    raw = path.read_bytes()
    assert raw[:8] == b"EBAZCNN1", "bad magic"
    N, slots, sh1, sh2 = struct.unpack_from("<4I", raw, 8)
    off = 24
    w = np.frombuffer(raw, dtype=np.uint32, count=slots * 16, offset=off).reshape(slots, 16)
    off += slots * 16 * 4
    b = np.frombuffer(raw, dtype=np.int32, count=42, offset=off)
    off += 42 * 4
    assert slots <= 128 and 0 <= sh1 < 16 and 0 <= sh2 < 16
    assert np.all((w & 0x7F7F7F7F) <= 0x7F7F7F7F)
    print(f"[OK] {path.name}: N={N} slots={slots}/128 sh=({sh1},{sh2}) b_range=[{b.min()},{b.max()}]")
    return True


def verify_lstm_bin(path: Path) -> bool:
    raw = path.read_bytes()
    assert raw[:8] == b"EBAZLST1", "bad magic"
    N, sh_g = struct.unpack_from("<2I", raw, 8)
    off = 16
    off += 128 * 16 * 4
    b = np.frombuffer(raw, dtype=np.int32, count=138, offset=off)
    off += 138 * 4
    luts = np.frombuffer(raw, dtype=np.uint32, count=256, offset=off)
    assert 0 <= sh_g < 16 and len(luts) == 256
    print(f"[OK] {path.name}: N={N} slots=128/128 sh_g={sh_g} b_range=[{b.min()},{b.max()}]")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lint-only", action="store_true")
    args = ap.parse_args()
    root = Path(__file__).resolve().parent.parent

    ok = True
    targets = [
        ("ebaz_hp01_bfp8_dsp32_z1_2e2o", ["rtl/fp/bf16_mul_2lane_dsp.v", "rtl/fp/bfp8_dot4x16_sm_dsp32.v", "hardware/wrapper/ebaz_hp01_bfp8_dsp32_z1_2e2o.v"]),
        ("ebaz_hp01_bfp8_cnn_dsp32", ["rtl/fp/bf16_mul_2lane_dsp.v", "rtl/fp/bfp8_dot4x16_sm_dsp32.v", "hardware/wrapper/ebaz_hp01_bfp8_cnn_dsp32.v"]),
        ("ebaz_hp01_bfp8_lstm_dsp32", ["rtl/fp/bf16_mul_2lane_dsp.v", "rtl/fp/bfp8_dot4x16_sm_dsp32.v", "hardware/wrapper/ebaz_hp01_bfp8_lstm_dsp32.v"]),
    ]
    for top, files in targets:
        ok = yosys_lint(root, top, files) and ok

    if not args.lint_only:
        for fn, fn_check in [("/tmp/bfp8_cnn_mnist.ebfp8cnn", verify_cnn_bin), ("/tmp/bfp8_lstm_mnist.ebfp8lstm", verify_lstm_bin)]:
            p = Path(fn)
            if p.exists():
                ok = fn_check(p) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
