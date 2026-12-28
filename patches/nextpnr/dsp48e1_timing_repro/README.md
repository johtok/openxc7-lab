# `nextpnr-xilinx` Reproducer: Missing `DSP48E1` Internal & Min-Period Timing Arcs

- **Part:** `xc7z010clg400-1` (Zynq-7000, speed grade `-1`)
- **Datasheet ceiling (Xilinx DS187):** `DSP48E1` max frequency ≈ **464 MHz** (`~2.155 ns` minimum period), `RAMB36E1` ≈ `509 MHz`, `BUFG` ≈ `628 MHz`.
- **Observed behavior:** Running `repro.sh` on a 1-DSP design (`wrap_mac_int8_1`) reports **`~982 MHz` (`2.12×` over silicon limit)** because the critical path traverses only the LFSR (`clk-to-q 0.35 ns + route 0.57 ns + setup 0.10 ns = 1.02 ns`) with no `DSP48E1` internal `MREG`/`PREG`/min-period timing constraint in the chipdb/timing model.
- **Impact:** In our 46-run XC7Z010 benchmark sweep, **16/46** routed designs reported Fmax above DS187 hard-macro limits (including `systolic_u4_8x8_dsp48_pacc` at `747.9 MHz*` and `sys_u2_240mac_bcast` at `495.05 MHz*`).

## Run the Reproducer
```sh
./patches/nextpnr/dsp48e1_timing_repro/repro.sh
```

## Proposed Upstream Fix Direction
1. Annotate `DSP48E1` minimum clock-period / pulse-width limits per speed grade (`-1`, `-2`, `-3`) from PrjXRay / datasheet characterization in the `himbaechel` Xilinx timing extractor.
2. Add internal `DSP48E1` register-to-register (`AREG/BREG -> MREG -> PREG`) and combinational (`A/B -> P` when `MREG=0, PREG=0`) delay arcs so `nextpnr-xilinx` includes DSP paths in STA and reports realistic `Fmax` values.
3. Also emit a `WARN` when an unconstrained hard-macro (`DSP48E1`, `RAMB36E1`) is driven by a clock whose reported `Fmax` exceeds the device speed-grade ceiling.
