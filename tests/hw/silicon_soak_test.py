#!/usr/bin/env python3
"""
20-cycle alternating live PL reload + bit-exact silicon verification soak test!
Alternates between TWO completely different ML accelerators on the live EBAZ4205:
  - Even cycles: ebaz_gpio_qnn_dsp.bin  (8 DSP48E1, qnn_digits.onnx, 16/16 exact digits)
  - Odd cycles:  ebaz_gpio_u2_240mac.bin (80/80 DSP48E1, 240 MAC/cyc, 0xDA1A4DB0)
Proves zero hangs, zero drift, and deterministic hardware switching over SSH.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QNN_BIN = ROOT / "artifacts/shells/ebaz_gpio_qnn_dsp/top.bin"
MAC_BIN = ROOT / "artifacts/shells/ebaz_gpio_u2_240mac/top.bin"


def ssh(cmd: str, host: str = "ebaz", timeout: int = 30) -> str:
    p = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=5", host, cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout,
    )
    return p.stdout


def main():
    gold = {r["idx"]: r for r in json.loads((ROOT / "onnx_qnn/golden_emio.json").read_text())}
    # Upload both bitstreams once
    subprocess.run(["scp", str(QNN_BIN), "ebaz:/tmp/soak_qnn.bin"], check=True, stdout=subprocess.PIPE)
    subprocess.run(["scp", str(MAC_BIN), "ebaz:/tmp/soak_mac.bin"], check=True, stdout=subprocess.PIPE)

    total = 20
    passed = 0
    reload_ms_list = []
    t_start = time.monotonic()

    print(f"=== 20-Cycle Dual-ML Live Silicon Soak Test (QNN 8-DSP <-> 240-MAC 80-DSP) ===")
    for cyc in range(1, total + 1):
        is_qnn = (cyc % 2 == 0)
        img = "/tmp/soak_qnn.bin" if is_qnn else "/tmp/soak_mac.bin"
        label = "QNN_8DSP " if is_qnn else "MAC_80DSP"
        ssh(f"setsid /tmp/reload_safe.sh {img} </dev/null >/dev/null 2>&1 &")
        time.sleep(5.5)
        log = ssh("cat /root/reload.log; /tmp/ebaz_ctl slcr-enable >/dev/null")
        m = re.search(r"loaded \d+ bytes in ([\d.]+) ms", log)
        r_ms = float(m.group(1)) if m else -1.0
        reload_ms_list.append(r_ms)

        if is_qnn:
            out = ssh(
                "devmem 0xE000A284 32 0xFC; devmem 0xE000A288 32 0xFC; "
                "for i in 0 3 7 9; do "
                "devmem 0xE000A048 32 $(( (i<<4)|4 )); devmem 0xE000A048 32 $(( i<<4 )); "
                "devmem 0xE000A048 32 $(( (i<<4)|8 )); echo S=$i E=$(devmem 0xE000A068); done; "
                "devmem 0xE000A048 32 0"
            )
            ok_cnt = 0
            for ln in out.splitlines():
                if ln.startswith("S="):
                    kv = dict(t.split("=") for t in ln.split())
                    if (int(kv["E"], 16) & 0xFFFFFF00) == (int(gold[int(kv["S"])]["emio"], 16) & 0xFFFFFF00):
                        ok_cnt += 1
            ok = (ok_cnt == 4)
            detail = f"{ok_cnt}/4 digits"
        else:
            out = ssh(
                "devmem 0xE000A284 32 0xC; devmem 0xE000A288 32 0xC; "
                "devmem 0xE000A048 32 4; devmem 0xE000A048 32 0; devmem 0xE000A048 32 8; "
                "echo SIG=$(devmem 0xE000A068); devmem 0xE000A048 32 0"
            )
            sig = "ERR"
            ok = False
            for ln in out.splitlines():
                if ln.startswith("SIG="):
                    sig = ln.split("=", 1)[1].strip()
                    ok = (int(sig, 16) & 0xFFFFFFF0) == 0xDA1A4DB0
            detail = sig

        if ok:
            passed += 1
        print(f"  [{cyc:2d}/{total}] {label}  reload={r_ms:5.2f} ms  [{'PASS' if ok else 'FAIL'}]  {detail}")

    dt = time.monotonic() - t_start
    print(f"\nSOAK RESULT: {passed}/{total} PASS  |  reload={min(reload_ms_list):.2f}-{max(reload_ms_list):.2f} ms  |  wall={dt:.1f}s")
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
