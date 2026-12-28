#!/usr/bin/env python3
"""
Post-route DSP48E1 STA Auditor (works around missing DSP48E1 arcs in nextpnr-xilinx 7077312a).

Inspects nextpnr's report.json + Yosys netlist JSON for every shell:
  1. Checks whether the reported critical path traverses any DSP48E1 cell.
  2. Counts DSP48E1 instances by pipeline mode (MREG/PREG = 0 vs 1).
  3. Applies Xilinx DS187 (XC7Z010-1) ceiling warnings:
     - Registered DSP48E1 (MREG=1, PREG=1): 464 MHz (2.155 ns)
     - Unpipelined MREG=0, PREG=1:          ~200 MHz (5.0 ns, DS187 conservative)
     - Combinational MREG=0, PREG=0:        ~140 MHz (7.1 ns)
  4. Compares against measured live silicon FCLK0 shmoo results where recorded.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SILICON_FMAX = {
    "ebaz_gpio_u2_240mac": 133.33,
    "ebaz_gpio_u1_400mac": 160.00,
    "ebaz_gpio_qnn_dsp": 160.00,
    "ebaz_gpio_qnn_4x": 160.00,
    "ebaz_gpio_qnn_10x": 114.29,
    "ebaz_gpio_bnn12k": 114.29,
}


def audit_shell(name: str) -> None:
    rep_p = ROOT / "artifacts/shells" / name / "report.json"
    net_p = ROOT / "artifacts/shells" / name / "top.json"
    if not rep_p.exists():
        return
    rep = json.loads(rep_p.read_text())
    fmax_map = rep.get("fmax", {})
    sta_fmax = next(iter(fmax_map.values()), {}).get("achieved", 0.0)
    cp = rep.get("critical_paths", [])
    steps = cp[0].get("path", []) if cp else []
    has_dsp_in_cp = any("dsp" in str(s).lower() for s in steps)

    m0p0 = m0p1 = m1p1 = 0
    if net_p.exists():
        net = json.loads(net_p.read_text())
        for mod in net.get("modules", {}).values():
            for cell in mod.get("cells", {}).values():
                if cell.get("type") == "DSP48E1":
                    p = cell.get("parameters", {})
                    mreg = int(str(p.get("MREG", "0")), 2) if set(str(p.get("MREG", "0"))) <= {"0", "1"} else int(p.get("MREG", 0))
                    preg = int(str(p.get("PREG", "0")), 2) if set(str(p.get("PREG", "0"))) <= {"0", "1"} else int(p.get("PREG", 0))
                    if mreg == 0 and preg == 0:
                        m0p0 += 1
                    elif mreg == 0 and preg == 1:
                        m0p1 += 1
                    else:
                        m1p1 += 1

    total_dsp = rep.get("utilization", {}).get("DSP48E1", {}).get("used", m0p0 + m0p1 + m1p1)
    if total_dsp == 0:
        cap = None
    elif m0p0 > 0:
        cap = 140.0
    elif m0p1 > 0:
        cap = 200.0
    else:
        cap = 464.0

    si = SILICON_FMAX.get(name)
    si_str = f"{si:6.2f} MHz" if si is not None else "   (unmeasured)"
    warn = ""
    if total_dsp > 0 and not has_dsp_in_cp:
        warn = "WARN: DSP48E1 missing from critical path"
    if cap and sta_fmax > cap:
        warn += f" | OVER DS187 CAP ({cap:.0f} MHz)"
    print(f"{name:22s} DSP={total_dsp:2d} (M0P0={m0p0:2d},M0P1={m0p1:2d},M1P1={m1p1:2d})  "
          f"STA={sta_fmax:6.2f}  cap={str(int(cap)) if cap else '  -':>3s}  "
          f"silicon={si_str}  {warn}")


def main() -> None:
    print("=== DSP48E1 Post-Route STA Audit (nextpnr-xilinx 7077312a vs DS187 vs Live Silicon) ===")
    for name in ["ebaz_gpio_u2_240mac", "ebaz_gpio_u1_400mac", "ebaz_gpio_qnn_dsp", "ebaz_gpio_qnn_4x", "ebaz_gpio_qnn_10x", "ebaz_gpio_bnn12k"]:
        audit_shell(name)


if __name__ == "__main__":
    main()
