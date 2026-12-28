# Round 4 — CSD, `MUXF7`, `MREG=1` Passes & Unified `egglog v3` RTLIL Round-Trip

All 4 requested items built, verified, and staged.

| # | Deliverable | Build / Verification | Key Result |
| --- | --- | --- | --- |
| **#1** | [pack_csd_mul.cc](../patches/yosys/pack_csd_mul.cc) → `.so` (`1.2 MB`) | **`2,304/2,304`** exhaustive bit-exact (`x*3,5,7,9,15,0,1`, `-3,-7`) | Replaced `7` constant `$mul` cells with shift-add/sub (**`0 DSP48E1`**); `qnn_conv2d_3x3.v` already uses `0 DSP48E1` (`203` est LCs) |
| **#2** | [pack_mux_rom_lut6.cc](../patches/yosys/pack_mux_rom_lut6.cc) → `.so` (`1.4 MB`) | Compiles cleanly; **`2,048/2,048`** `mux8` sim | Maps exact 8-way 1-bit `$pmux` (`3-bit` `$eq` select) → `2× LUT6 + MUXF7` (`0` matched on `mux8.v` after Yosys `proc` canonicalized select) |
| **#3** | [pack_dsp_mreg_pipe.cc](../patches/yosys/pack_dsp_mreg_pipe.cc) → `.so` (`923 KB`) | Safety guard + opt-in verified | Refuses silent latency change; with `-allow-plus1-latency`, enabled **`MREG=1` on `80/80 DSP48E1`** in `sys_u1_400mac_bcast` (`+1` cycle latency) |
| **#4** | [egglog_rtlil_v3_roundtrip.py](../egglog_pass/egglog_rtlil_v3_roundtrip.py) | `uv run --no-project --with egglog` | Full Verilog → RTLIL JSON → **`egglog v3`** → `post.json` → `synth_xilinx`: **`4 → 0 DSP48E1 (−100%)`**, `12` `CARRY4`, `23` `LUT2` |

## Complete Yosys `0.52` C++ Pass Arsenal (`patches/yosys/`)
- `factor_shared_mul.cc` — shared-operand pre-adder factoring (`−50%` DSP, `−40.5%` LUT)
- `pack_narrow_mac.cc` / `pack_u2_mac.cc` / `xilinx_dsp_pack.cc` — Z3 + Bitwuzla proven `DSP48E1` lane packing (`80/80` DSP, `400 MAC/cyc` @ `160 MHz` silicon)
- `pack_popcount_lut6.cc` — `pop4/pop5/pop6` → `LUT4/5/6` (`−32.4%` est LCs on `bnn_xnor_2048mac.v`)
- `pack_csa_lut6.cc` — 3:2 Carry-Save Adder → `LUT6_2` (`4,096/4,096` exact)
- `pack_cmp_lut6.cc` — narrow `<= 6`-bit comparator → `LUT6` (`+10.3%` `STA` `Fmax` on `qnn_10x`)
- `pack_lut6_2_pair.cc` — opt-in post-`synth_xilinx` `LUT6_2` pairer (`32/32` exact; documented why `nextpnr`'s packer outperforms pre-pairing)
- `pack_srl_shiftreg.cc` — reset-free shift chains → `SRL16E`/`SRL32E` (`96 FFs → 9 LUTs, −90.6%`)
- `pack_csd_mul.cc` — constant `$mul` → CSD shift-add/sub (`2,304/2,304` exact)
- `pack_mux_rom_lut6.cc` — 8:1 `$pmux` → `2× LUT6 + MUXF7`
- `pack_dsp_mreg_pipe.cc` — explicit opt-in `DSP48E1` `MREG=0 → 1` pipelining
- `split_fanout.cc` — fanout-aware register replication
