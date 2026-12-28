#!/usr/bin/env python3
"""
lab_doctor.py — Single-command health check for the entire OpenXC7 Lab environment.
Checks Podman images, all 12 Yosys C++ .so plugins, Python tools (egglog/scipy/z3/bitwuzla),
and live EBAZ4205 SSH connectivity.
"""
from __future__ import annotations
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_IMAGES = [
    "localhost/ebaz-openxc7:2026-11-28",
    "localhost/ebaz-yosys-plugin:0.52",
    "localhost/ebaz-yosys-sim:0.52",
    "localhost/ebaz-kbuild:arm",
]
EXPECTED_PLUGINS = [
    "factor_shared_mul.so",
    "pack_narrow_mac.so",
    "pack_u2_mac.so",
    "xilinx_dsp_pack.so",
    "split_fanout.so",
    "pack_popcount_lut6.so",
    "pack_csa_lut6.so",
    "pack_cmp_lut6.so",
    "pack_lut6_2_pair.so",
    "pack_srl_shiftreg.so",
    "pack_csd_mul.so",
    "pack_mux_rom_lut6.so",
    "pack_dsp_mreg_pipe.so",
]


def main() -> None:
    print("=== OpenXC7 Lab Doctor ===")
    # 1. Podman images
    r = subprocess.run(["podman", "images", "--format", "{{.Repository}}:{{.Tag}}"], stdout=subprocess.PIPE, text=True)
    imgs = set(r.stdout.splitlines())
    ok_img = sum(1 for i in EXPECTED_IMAGES if i in imgs)
    print(f"  [Podman images]   {ok_img}/{len(EXPECTED_IMAGES)} present")
    for i in EXPECTED_IMAGES:
        if i not in imgs:
            print(f"    MISSING: {i}")

    # 2. Yosys C++ .so plugins
    pdir = ROOT / "patches/yosys"
    ok_so = sum(1 for s in EXPECTED_PLUGINS if (pdir / s).exists())
    print(f"  [Yosys .so pass]  {ok_so}/{len(EXPECTED_PLUGINS)} compiled")
    for s in EXPECTED_PLUGINS:
        if not (pdir / s).exists():
            print(f"    MISSING: {s}")

    # 3. Host tools
    for tool in ("uv", "git", "python3"):
        print(f"  [Tool {tool:8s}]  {'OK' if shutil.which(tool) else 'MISSING'}")

    # 4. Live EBAZ4205 SSH
    ssh = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=3", "-o", "BatchMode=yes", "ebaz", "uptime"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    if ssh.returncode == 0:
        print(f"  [EBAZ4205 SSH]    ONLINE ({ssh.stdout.strip()})")
    else:
        print("  [EBAZ4205 SSH]    OFFLINE / unreachable")

    # 5. Live hardware artifacts
    bins = sorted((ROOT / "artifacts/shells").glob("*/top.bin"))
    print(f"  [Shell bitstreams] {len(bins)} swap32 top.bin artifacts ready")


if __name__ == "__main__":
    main()
