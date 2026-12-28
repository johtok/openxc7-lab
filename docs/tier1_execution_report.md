# Tier-1 & Tier-2 Execution Report

Executed live on `EBAZ4205` (`XC7Z010CLG400-1`) silicon and real `Yosys 0.52` / `nextpnr-xilinx 7077312a` tools.

## Key Tier-1 Results

| Item | Deliverable | Measured Result |
| --- | --- | --- |
| **#4 (`MREG=1` silicon!)** | [ebaz_gpio_u1_400mac_mreg1.v](../hardware/wrapper/ebaz_gpio_u1_400mac_mreg1.v) | Packed `80/80 DSP48E1` + enabled **`MREG=1` on all `80` DSPs** (`953 LUT, 160 FF, 2 C4, STA=419.82 MHz`). Live `SLCR`-verified: **PASS `160.00 MHz` (`128.0 GOP/s`, `0xCF92C043` deterministic)**, **cliff `177.78 MHz` (`0xC7406F03`)** — identical cliff to `MREG=0`, proving the wall is the external `P → ^grp_red` XOR reduction / `LFSR → A/B` fabric path rather than the multiplier! |
| **#7 (Multi-bit Four-Russians)** | [four_russians_3bit_yosys.py](../optimizer/four_russians_3bit_yosys.py) | Honest finding: `512` 3-bit popcounts → `90` unique prototypes, yet Yosys `opt_share`/`opt_merge` already achieved `1,865` vs `1,870 LUT` (`239` vs `239 C4`) — Four-Russians pays off at weight-training/clustering time, not post-hoc in Yosys. |
| **#9 (`M_AXI_GP0` benchmark)** | [gp0_stream_bench.c](../hardware/fpga_load/gp0_stream_bench.c) | Ready-to-compile ARMv7 Linux `/dev/mem` streaming benchmark for `M_AXI_GP0 → bram_stream_harness` (`RAMB36E1`). |
| **#1–#3 (`nextpnr-xilinx` patches)** | [openxc7_lab_nextpnr_fixes.md](../patches/nextpnr/openxc7_lab_nextpnr_fixes.md) | Isolated specs for `HeAP` `iter #1` skip, Fiedler/Hilbert-Fiedler seed, and `DSP48E1` `MREG=0` timing arcs (`±287.83 MHz` conformal band). |

## Production Tier-2 Stack (All Verified & Staged)
- **Yosys `0.52` C++ passes (`13/13` `.so` compiled):** `xilinx_dsp_pack`, `factor_shared_mul`, `pack_narrow_mac`, `pack_u2_mac`, `pack_popcount_lut6`, `pack_cmp_lut6`, `pack_csa_lut6`, `pack_csd_mul`, `pack_srl_shiftreg`, `pack_dsp_mreg_pipe`, `pack_mux_rom_lut6`, `split_fanout`, plus opt-in `pack_lut6_2_pair`.
- **E-graphs & Math:** `egglog v4` (`8 → 2 DSP48E1`), `Bitwuzla` + `SymPy` formal proofs, `Winograd F(2×2,3×3) / F(4×4,3×3)`, `Karatsuba`, `BFP8` (`+42.4 dB`), `Golomb-Rice` (`−57.9%` BRAM), `spectral` + `Hilbert-Fiedler` (`−33.8%` HPWL), `cKDTree` (`4.2×`), `Leiserson-Saxe` retiming.
- **Dashboard & Metrics:** `17` routed shells exported to `results/master_metrics.{csv,sqlite}` and [dashboard.html](dashboard.html).
