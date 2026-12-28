# OpenXC7 Lab — Horizons 1–3 Summary & Upstream Release Plan

Target: `XC7Z010CLG400-1` (EBAZ4205, 17,600 LUT / 35,200 FF / 80 DSP48E1 / 60 BRAM36) · Toolchain: Yosys `0.52`, `nextpnr-xilinx 7077312a`, Project X-Ray (rootless Podman).

## Completed Milestones

### Horizon 1 — `xilinx_dsp_pack` v2 (Ternary + Borrow-Cost Model + Z3 Proofs)
- **Z3 proofs (13/13 `UNSAT` across lab):**
  - Added [smt_verify_horizon1.py](../tests/smt_verify_horizon1.py):
    - `pack3_u4xtern_pacc` (`UINT4 × {-1,0,+1}`, 3 lanes/DSP48E1, `k=10, T<=34, A[24]==0`) — **47.9 ms `UNSAT`** (240 INT4-activation ternary MACs/cycle on XC7Z010!).
    - `pack2_u4xs4` fused lane-sum carry-in absorption (`k=17`) — **6.2 ms `UNSAT`**.
- **Upgraded C++ pass:** [xilinx_dsp_pack.cc](../patches/yosys/xilinx_dsp_pack.cc) now supports:
  - Unsigned `UINT2/UINT3/UINT4` zero-correction packing (`P <= P + M`).
  - ReLU unsigned × signed (`UINT4×INT4`, `UINT2×INT2`) with exact 1-bit borrow correction.
  - **Ternary `-ternary`** (`UINT4 × {-1,0,+1}`, 3 lanes/DSP48E1).
  - **Cost-model gate `-max-carry4-per-dsp <n>`** (e.g., `0` skips borrow-corrected packing when fabric is tight) and structured `est_dsps_saved` / `est_carry4_overhead` reporting.
  - Shared-operand pre-adder factoring `-factor`.
- **Verified by [test_horizon1.sh](../tests/opt/test_horizon1.sh):**
  - `tern_u4_mac6`: `2/2 DSP48E1` (6 MACs, `est_dsps_saved=4, est_carry4_overhead=12`), **160/160 cycles bit-exact** against Xilinx `cells_sim.v`.
  - `-max-carry4-per-dsp 0` gate: `0` packed (clean profitability skip).
  - **6/6 `logikbench` regressions PASS.**

### Horizon 2 — E-Graph Pareto Extractor & Multi-Recipe Autotuner
- **Pareto-front e-graph arithmetic optimizer:** [egraph_arith.py](../optimizer/egraph_arith.py) enumerates all Z3-proven implementations and extracts the exact non-dominated frontier under `(80 DSP48E1, CARRY4, est_LUT)`:
  - `gemv_relu_u4xs4_sum` (fused): `32/80 DSP, 32 CARRY4, 512 est_LUT` vs `64/80 DSP` baseline.
  - `sys_u2_240mac_bcast`: **`80/80 DSP, 0 CARRY4, 1,200 est_LUT`** vs `720 CARRY4, 7,680 est_LUT` baseline.
  - `tern_u4_240mac`: **`80/80 DSP, 480 CARRY4`** (fits XC7Z010 vs `240/80` OVER baseline!).
- **Multi-recipe synthesis autotuner:** [autotune_recipes.py](../optimizer/autotune_recipes.py) → full measured table in [autotune_report.md](autotune_report.md) (6 pinned `logikbench` designs × 5 Yosys/ABC9 recipes with train / held-out split).

### Horizon 3 — Turnkey Hardware-in-the-Loop Appliance & Upstream Packages
- **One-command silicon verification:** [ebaz_bist.py](../runner/ebaz_bist.py) (`7.40s` total end-to-end: upload → watchdog-guarded live PL reload `33.93 ms` → `FCLK0` enable → 64-cycle burst → `EMIOGPIO` readback):
  - **`ebaz_gpio_u2_240mac.bin` (`80/80 DSP48E1`, `240 MAC/cycle`):** **`0xDA1A4DB3` vs `iverilog` golden `0xDA1A4DB0` (`SIG=0xA1A4DB === 0xA1A4DB`, 24/24 bits EXACT MATCH!)**.
- **Upstream PR packages ready:**
  1. **`Yosys`:** `patches/yosys/xilinx_dsp_pack.cc` (plus `tests/smt_verify_*.py`, `tests/opt/test_xilinx_dsp_pack.sh`, `tests/opt/test_horizon1.sh`, `docs/unified_pass_benchmark.md`).
  2. **`nextpnr-xilinx`:** `patches/nextpnr/dsp48e1_timing_repro/repro.sh` + `README.md` (`982.32 MHz` vs `464.00 MHz` DS187 ceiling, `2.12×`).
- **Shareable SSH FPGA lab bundle:** [lab-image/](../lab-image/) (`README.md`, `Containerfile`, `SHA256SUMS`, `bit2bin.py`, `reload_safe.sh`).

## Remaining Long-Term Items
- Commit the clean staged repository with your git `user.name`/`user.email`.
- Debug `PS7` `M_AXI_GP0` (`0x4000_0000`) per [m_axi_gp0_audit.md](m_axi_gp0_audit.md) for high-bandwidth DDR3→BRAM streaming.
- Optional Vivado reference run on `gemv_relu_u4xs4`, `sys_u2_240mac_bcast`, and `lb_picorv32` for open-source vs commercial calibration.
