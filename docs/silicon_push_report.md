# Live Silicon Push Report — EBAZ4205 (`XC7Z010CLG400-1`)

Two focused silicon-push targets were synthesized through OpenXC7 (`nextpnr-xilinx 7077312a`), loaded onto the live EBAZ4205 (`ssh ebaz`, `SLCR`-unlocked `0xF8000008 = 0xDF0D` with `rb == ctrl` readback verification on every divider step), and shmoo-tested to their failure cliffs.

## 1. `ebaz_gpio_bnn12k_qclone` — Breaking `3.0 TOP/s` on a `$15` Zynq-7010

**Hypothesis:** On `ebaz_gpio_bnn12k` (`16,348 LUT`, `92.9%` of XC7Z010), the global `x_bits` activation register drives high fanout across the entire die (`max_route = 6.218 ns`). Cloning `x_bits` into four `(* keep = "true" *)` quadrant registers should shorten routing and raise both STA and live silicon `Fmax`.

| Shell | LUT | FF | DSP | CARRY4 | STA `Fmax` | Max Route | Live Silicon `Fmax` | Throughput | Cliff | STA Delta |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ebaz_gpio_bnn12k` | 16,348 | 11,233 | 0 | 386 | 116.43 MHz | 6.218 ns | **114.29 MHz** | **2.81 TOP/s** (3,177× vs A9) | 133.33 MHz | 1.8% |
| `ebaz_gpio_bnn12k_qclone` | **16,343** | 11,297 (+64) | 0 | 386 | **125.90 MHz** (+8.1%) | **5.677 ns** (−0.541 ns) | **123.08 MHz** (+7.7%) | **3.02 TOP/s** (3,422× vs A9) | 133.33 MHz | 2.2% |

### Live Shmoo Sweep (`golden = 0xBF041380`)

| `DIV=(d0,d1)` | `FCLK0` | `rb` | Status | Readback | Effective |
| --- | ---: | --- | --- | --- | ---: |
| `(16, 2)` | 50.00 MHz | `0x00201000` | PASS | `0xBF041383` | 1.23 TOP/s |
| `(16, 1)` | 100.00 MHz | `0x00101000` | PASS | `0xBF041383` | 2.46 TOP/s |
| `(14, 1)` | 114.29 MHz | `0x00100E00` | PASS | `0xBF041383` | 2.81 TOP/s |
| `(13, 1)` | **123.08 MHz** | `0x00100D00` | **PASS** | `0xBF041383` | **3.02 TOP/s** |
| `(12, 1)` | 133.33 MHz | `0x00100C00` | FAIL | `0xB8FFC413` | 3.28 TOP/s |
| `(11, 1)` | 145.45 MHz | `0x00100B00` | FAIL | `0xB9082C73` | 3.57 TOP/s |
| `(10, 1)` | 160.00 MHz | `0x00100A00` | FAIL | `0xB8616A93` | 3.93 TOP/s |
| `( 9, 1)` | 177.78 MHz | `0x00100900` | FAIL | `0xBC52BD33` | 4.37 TOP/s |

**Result:** Cloning `x_bits` into 4 quadrants cost just `+64 FFs` and `-5 LUTs`, cut max routing delay by `0.541 ns`, lifted STA `Fmax` by `+9.47 MHz`, and pushed verified live silicon throughput past **3.02 TOP/s (`123.08 MHz`, `3,422×` vs Cortex-A9 scalar)**.

---

## 2. `ebaz_gpio_u1_400mac_pipe` — Isolating the `177.78 MHz` DSP48E1 Wall

**Hypothesis:** Both `ebaz_gpio_u1_400mac` (`MREG=0, PREG=1`) and `ebaz_gpio_u1_400mac_mreg1` (`MREG=1, PREG=1`) passed `160.00 MHz` and failed at `177.78 MHz`. Adding registered `a_r`/`b_r` DSP inputs and a 2-stage `obs` output pipeline should eliminate any remaining input-launch or output-capture path.

| Shell | LUT | FF | DSP | CARRY4 | STA `Fmax`* | Live Silicon `Fmax` | Peak Throughput | Pass Sig | Cliff (`177.78 MHz`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `ebaz_gpio_u1_400mac` (`M0P1`) | 953 | 160 | 80 | 2 | 447.83 MHz* | **160.00 MHz** | 64.0 GMAC/s (128.0 GOP/s) | `0xEF258083` | `0xEF2D8043` |
| `ebaz_gpio_u1_400mac_mreg1` (`M1P1`) | 953 | 160 | 80 | 2 | 419.82 MHz* | **160.00 MHz** | 64.0 GMAC/s (128.0 GOP/s) | `0xCF92C043` | `0xC7406F03` |
| `ebaz_gpio_u1_400mac_pipe` (`M1P1` + AB reg + 2-stg obs) | 952 | 603 | 80 | 2 | 387.00 MHz* | **160.00 MHz** | 64.0 GMAC/s (128.0 GOP/s) | `0x93F25803` | `0x93F05033` |

*\*`nextpnr-xilinx 7077312a` omits `DSP48E1` internal timing arcs from the critical path, so reported STA `Fmax` on DSP-heavy shells is optimistic relative to silicon.*

**Result:** Three-for-three at `160.00 MHz` pass / `177.78 MHz` fail isolates the cliff past `MREG`, past input registration, and past the first output register — implicating either the `80`-column `P → ^grp_red` XOR reduction tree across DSP columns or the `FCLK0`/column clock distribution itself.

---

## 3. `ebaz_gpio_u1_400mac_ptree` — Shattering the `177.78 MHz` DSP48E1 Wall (`+66.7%`!)

**Hypothesis:** With `MREG=1`, registered `a_r`/`b_r` inputs, and registered `obs` all still hitting the exact same `177.78 MHz` cliff, the remaining bottleneck was the unpipelined `80`-column `assign obs = ^grp_red;` XOR reduction tree spanning across DSP columns.

**Change:** Replaced the combinational `80`-input XOR with a 4-stage pipelined tree (`80` per-DSP `grp_r` FFs → `16 × 5-input` → `4 × 4-input` → `1` `obs`).

| Shell | LUT | FF | DSP | CARRY4 | STA `Fmax`* | Live Silicon `Fmax` (100/100) | Peak Throughput | Cliff |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ebaz_gpio_u1_400mac_pipe` | 952 | 603 | 80 | 2 | 387.00 MHz* | 160.00 MHz | 64.0 GMAC/s (128.0 GOP/s) | 177.78 MHz |
| `ebaz_gpio_u1_400mac_ptree` | **911** (−41) | 702 (+99) | **80** (`MREG=1`) | 2 | **472.59 MHz*** | **266.67 MHz** (+66.7%!) | **106.67 GMAC/s (213.3 GOP/s)** | **320.00 MHz** |

- `IO_PLL_CTRL = 0x00030000` (`FDIV=48`, exact `1600.0 MHz`), reset sanity readback `0x20000003` (`done=0`).
- **100/100 soak test PASS** at `DIV=(6,1)` (`266.67 MHz`, `rb=0x00100600`, `0xAF258083`).
- Real physical cliff at `DIV=(5,1)` (`320.00 MHz`: `0xA5033A93`, `0xAF6EDFA3`, `0xAF2FD9B3`).

---

## 4. `ebaz_gpio_bnn12k_x16` — 16× Fanout Tree & Soak-Test Reality Check

**Change:** Expanded `x_bits` cloning to a 2-level `1 → 4 → 16` tree (12 channels per leaf clone) and pipelined the `192`-channel XOR reduction tree (`192 → 32 → 6 → 1`).

| Shell | LUT | FF | CARRY4 | STA `Fmax` | Reliable Silicon `Fmax` (100/100) | Marginal Point | Throughput (Reliable) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| `ebaz_gpio_bnn12k` | 16,348 | 11,233 | 386 | 116.43 MHz | 114.29 MHz | — | 2.81 TOP/s |
| `ebaz_gpio_bnn12k_qclone` | **16,343** | 11,297 | 386 | **125.90 MHz** | **123.08 MHz** | — | **3.02 TOP/s** |
| `ebaz_gpio_bnn12k_x16` | 17,035 (96.8%) | 11,400 | 386 | 117.34 MHz | **123.08 MHz** (`100/100`) | `133.33 MHz` (`13/100`, 3.28 TOP/s) | **3.02 TOP/s** |

- Bit-exact golden signature confirmed in `iverilog`: `0xF04138` (`0xCF041383` on live silicon).
- Pushing to `96.8%` LUT utilization introduced routing congestion that dropped STA back to `117.34 MHz`, making `qclone` (`4×`) the cleaner production design, though `x16` reaches `13/100` transient passes at `133.33 MHz`.
