# AGENTS.md — OpenXC7 Lab

Operational instructions for agents working in this repository.

## Mission
Reproducible FPGA compiler benchmarking, optimization, and hardware validation around the **EBAZ4205 (`XC7Z010CLG400-1`)** and **OpenXC7** (`yosys` 0.52 + `nextpnr-xilinx` 7077312a himbaechel + Project X-Ray). The compiler itself is the optimization target.

## Non-Negotiable Constraints
- **Leave NAND untouched.**
- **Do not modify boot straps or require further soldering.**
- **Do not require repeated SD-card removal.** Use `ssh ebaz` (`root@192.168.50.100`).
- **Keep J7 UART as optional recovery.**
- **Both `eth0` (`EMIOENET0`) and `ttyPS1` (`EMIOUART0` on `H16`/`H17`) route through PL.** Any full bitstream loaded live on Linux MUST preserve the verified PS7 wrapper from `../ebaz4205-bringup/emio-uart/openxc7/top.v`.
- **Run compilation on the host** (rootless Podman `localhost/ebaz-openxc7:2026-11-28`), never on the Cortex-A9.
- **Preferred backend for new overlays:** `compiler/ebaz_ir_amaranth.py` (`LayerOp` IR / PyTorch `nn.Sequential` → **Amaranth HDL** → `RTLIL` → `Yosys` wrapping `bfp8_dot4x16_sm_dsp32`). Keep existing verified Verilog overlays (`0xEBA200C1`–`0xEBA200CE`) intact.
- **Disk budget:** `/home` has ~38 GiB free. Do not pull giant toolchains (e.g. Vivado) or commit generated bitstreams/chipdbs/netlists to Git.
- **Correctness before optimization:** never fabricate metrics, never hide failed builds, never count a timing violation as timing closure, and never patch Yosys/nextpnr before a trustworthy baseline exists.
- **Do not replace working board infrastructure unnecessarily.**

## Common Commands
```bash
python3 runner/lab.py doctor
python3 runner/lab.py hw status
python3 runner/lab.py bench list
python3 runner/lab.py bench run <id> --flow default --seed 1
python3 runner/lab.py bench run <id> --flow abc9 --seed 1
python3 runner/lab.py bench suite micro --flows default,abc9 --seeds 1,2
python3 runner/lab.py report
```
