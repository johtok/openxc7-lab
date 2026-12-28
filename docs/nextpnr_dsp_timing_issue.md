# Issue Draft: `nextpnr-xilinx` (himbaechel) omits `DSP48E1` internal/min-period timing arcs on `xc7z010clg400-1`

## Summary
When routing designs containing `DSP48E1` hard blocks on `xc7z010clg400-1`, `nextpnr-xilinx` (`Version 7077312a`) reports estimated `Fmax` values well above the Zynq-7000 `-1` speed-grade silicon limits (DS187: `DSP48E1` ~464 MHz, `BUFG` ~628 MHz), e.g.:
- `mac_int8_1`: **`982.32 MHz`**
- `systolic_u4_8x8_dsp48_pacc`: **`747.9 MHz`**
- `systolic_u4_16x10_dsp48_pacc` (80/80 DSPs): **`622.7 MHz`**

## Minimal Evidence (`mac_int8_1`)
From `nextpnr-xilinx --device xc7z010clg400-1 --freq 100 --report report.json`:
```text
Info: Critical path report for clock '$iopadmap$clk' (posedge -> posedge):
Info:       type curr  total name
Info:   clk-to-q  0.35  0.35 Source u_l0.$auto$ff.cc:266:slice$1831.Q
Info:    routing  0.57  0.92 Net r0[23] (113,22) -> (113,20)
Info:                          Sink u_l0.$auto$ff.cc:266:slice$1832.D
Info:      setup  0.10  1.02 Source u_l0.$auto$ff.cc:266:slice$1832.D
Info: 0.45 ns logic, 0.57 ns routing
Info: Max frequency for clock '$iopadmap$clk': 982.32 MHz (PASS at 100.00 MHz)
```
The reported critical path measures only a 1-hop LFSR `FF -> FF` edge (`1.02 ns`) and does not include `DSP48E1` internal `MREG`/`PREG`/min-period timing arcs or hard-macro `Fmax` ceilings.

## Impact
Open-source QoR benchmarks using `nextpnr-xilinx` timing reports can significantly overestimate achievable `Fmax` on DSP-bound designs unless checked against datasheet ceilings (see `analysis/timing_sanity.py` in `openxc7-lab`).

## Suggested Fix
Add `DSP48E1` internal setup/clk-to-Q/min-period timing checks (and optional `BUFG` min-period checks) to the himbaechel `xilinx` timing database / arch model for `xc7`.
