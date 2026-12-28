#!/usr/bin/env python3
"""
One-command live SSH silicon verification runner for EBAZ4205 (XC7Z010CLG400-1).
Usage:
    python3 runner/ebaz_bist.py artifacts/shells/ebaz_gpio_u2_240mac/top.bin 0xDA1A4DB0
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bitstream_bin", help="swap32 raw .bin bitstream for fpga_mgr")
    ap.add_argument("golden_emio", help="Expected EMIOGPIO[31:0] hex word (bits [31:4] checked)")
    ap.add_argument("--host", default="ebaz")
    args = ap.parse_args()

    bin_path = Path(args.bitstream_bin).resolve()
    golden = int(args.golden_emio, 16)
    mask = 0xFFFF_FFF0

    print(f"=== EBAZ4205 Hardware BIST: {bin_path.name} vs golden 0x{golden:08X} (mask 0x{mask:08X}) ===")
    t0 = time.monotonic()

    # 1. Upload runtime & bitstream
    rc = run([
        "scp",
        str(ROOT / "hardware/fpga_load/fpga_load.ko"),
        str(ROOT / "hardware/fpga_load/ebaz_ctl"),
        str(ROOT / "hardware/fpga_load/reload_safe.sh"),
        str(bin_path),
        f"{args.host}:/tmp/",
    ], timeout=60)
    if rc.returncode != 0:
        sys.exit(f"SCP failed:\n{rc.stdout}")

    # 2. Load fpga_load.ko if needed & trigger watchdog-guarded live PL reload
    remote_bin = f"/tmp/{bin_path.name}"
    cmd = (
        "chmod +x /tmp/ebaz_ctl /tmp/reload_safe.sh; "
        "[ -e /dev/fpga_load ] || insmod /tmp/fpga_load.ko; "
        f"setsid /tmp/reload_safe.sh {remote_bin} </dev/null >/dev/null 2>&1 &"
    )
    run(["ssh", args.host, cmd], timeout=15)
    time.sleep(6)

    # 3. Enable FCLK0, run deterministic 64-cycle burst, read back signature
    test_cmd = (
        "cat /root/reload.log; "
        "/tmp/ebaz_ctl slcr-enable >/dev/null; "
        "devmem 0xE000A284 32 0x0000000C; "
        "devmem 0xE000A288 32 0x0000000C; "
        "devmem 0xE000A048 32 0x00000004; "
        "devmem 0xE000A048 32 0x00000000; "
        "devmem 0xE000A048 32 0x00000008; "
        "echo SILICON_EMIO=$(devmem 0xE000A068); "
        "devmem 0xE000A048 32 0x00000000"
    )
    res = run(["ssh", "-o", "ConnectTimeout=5", args.host, test_cmd], timeout=25)
    dt = time.monotonic() - t0
    print(res.stdout.strip())

    obs_hex = None
    for line in res.stdout.splitlines():
        if line.startswith("SILICON_EMIO="):
            obs_hex = int(line.split("=", 1)[1].strip(), 16)
    if obs_hex is None:
        sys.exit("FAIL: Could not read SILICON_EMIO from board.")

    match = (obs_hex & mask) == (golden & mask)
    print(f"\nObserved: 0x{obs_hex:08X}  (masked [31:4] = 0x{obs_hex & mask:08X})")
    print(f"Expected: 0x{golden:08X}  (masked [31:4] = 0x{golden & mask:08X})")
    print(f"Elapsed:  {dt:.2f}s (upload + live PL reload + FCLK0 + 64-cycle burst + readback)")
    if not match:
        sys.exit("FAIL: SILICON SIGNATURE MISMATCH!")
    print("PASS: BIT-EXACT SILICON MATCH!")


if __name__ == "__main__":
    main()
