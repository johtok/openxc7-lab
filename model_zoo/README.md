# EBAZ4205 Model Zoo (`XC7Z010CLG400-1`, `$15`)

Verified, SLCR-unlocked (`devmem 0xF8000008 32 0xDF0D` + read-back `0xF8000170` + monotonic wall-clock `e2e`) benchmarks comparing **EBAZ4205 BFP8** overlays against **Host CPU `1T` (PyTorch)** and **AMD BC-250 ROCm**.

> **Note:** Earlier sweeps without `SLCR_UNLOCK` silently ran at `50.00 MHz`. All numbers below are verified with both `cyc / fclk` (`kernel`) and `clock_gettime(CLOCK_MONOTONIC)` (`e2e`).

## Live Verified Scoreboard (`b=1` & `b=32`, `µs`)

| Model | Overlay | Max Exact MHz | Acc (BFP8 / FP32) | `b=1` kernel / e2e | `b=32` kernel / e2e | CPU `1T` `FP32` (`b=1`) | BC-250 `BF16` (`b=1`) |
|---|---|---:|---:|---:|---:|---:|---:|
| `mnist_full` MLP | `0xEBA200C1` | `100.00` | **`98.20%` / `98.20%`** | **`5.59` / `7.63`** | **`121.00` / `123.05`** | `11.3` | `378.11` |
| `mnist_tiny_cnn` | `0xEBA200C2` | `133.33` | **`97.50%` / `97.40%`** | **`25.13` / `27.08`** | **`587.56` / `589.55`** | `50.2` | `187.0` |
| `mnist_seq_lstm_qat` | `0xEBA200C3` | `100.00` | **`95.30%` / `97.70%`** | **`48.68` / `50.74`** | **`1540.40` / `1542.48`** | `47.4` | `1,213.3` |

## Queued Real-World ("In the Wild") Additions
- **Fashion-MNIST** on `0xEBA200C2` (reuses native CNN bitstream directly!)
- **Google Speech Commands v2** (`DS-CNN` & `LSTM` Audio KWS)
- **UCI-HAR** (smartphone IMU gesture LSTM)
- **CIFAR-10** (tiny RGB CNN)
- Future precision tracks: **native `BF16`** and **native `FP32`** overlays + **on-FPGA `W^T δ` / `δ x^T` training engine**.

## Tooling & Hygiene Gates
- `python3 scripts/preflight_rtl.py` — Yosys lint (`cells_sim.v + cells_xtra.v`) + binary validation before P&R.
- `python3 scripts/pnr_race.py` — `SIGTERM`/`SIGINT`/`atexit` podman cleanup + recursive hierarchical `DSP48E1` counting.
- `ml_e2e/ebaz_bfp8_torch.py` — STE QAT for `BFP8Linear`, `BFP8Conv2d`, and `BFP8LSTMCell`.
- `ml_e2e/ebaz_onfpga_train_demo.py` — exact BFP8 forward + backward + SGD training loop prototype.
