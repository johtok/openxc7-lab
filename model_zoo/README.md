# EBAZ4205 Model Zoo (`XC7Z010CLG400-1`, `$15`)

All numbers below are **SLCR-unlocked (`devmem 0xF8000008 32 0xDF0D`)**, read-back verified (`0xF8000170`), and report both **on-chip `kernel` (`cyc / fclk`)** and **monotonic host-side `e2e`**.

## Live Verified Scoreboard (`b=1` & `b=32`, `µs`)

| Model | Domain | Overlay | MHz | Acc (BFP8 / FP32) | `b=1` kernel / e2e | `b=32` kernel / e2e | CPU `1T` `FP32` (`b=1`) | BC-250 `BF16` (`b=1`) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `mnist_full` MLP | Vision (MLP) | `0xEBA200C1` | `133.33` | **`98.10%`** (`98.20%` @ `100 MHz`) | **`4.25` / `6.23`** | **`91.05` / `93.04`** | `11.3` | `378.11` |
| `mnist_tiny_cnn` | Vision (CNN) | `0xEBA200C2` | `133.33` | **`97.50%` / `97.40%`** | **`25.13` / `27.08`** | **`587.56` / `589.55`** | `50.2` | `187.0` |
| `fashion_mnist_tiny_cnn` | Apparel Vision (CNN) | `0xEBA200C2` | `133.33` | **`88.10%` / `87.90%`** | **`25.13` / `27.07`** | **`587.56` / `589.55`** | `50.2` | `187.0` |
| `mnist_seq_lstm_qat` | Sequence (LSTM) | `0xEBA200C3` | `100.00` | **`95.30%` / `97.70%`** | **`48.68` / `50.74`** | **`1540.40` / `1542.48`** | `47.4` | `1,213.3` |
| `dfn3_erb_audio_lstm` | Audio / DeepFilterNet3 Proxy | `0xEBA200C3` | `100.00` | **`100.00%` / `100.00%`** | **`48.68` / `50.74`** | **`1540.40` / `1542.47`** | `47.4` | `1,213.3` |
| `deepfilternet3_erb_gru` | Speech Enhancer (ERB+GRU+Gain) | `0xEBA200C4` | `100.00` | **`+7.31 dB` SNR (`4.10→11.42`)** | **`63.46` / `65.55`** (`1.98/frm`, **`5,043×` RT**) | — | `224.7` | `1,317.4` |
| `uci_har561_imu_mlp` | Real Smartphone IMU (6-class) | `0xEBA200C1` | `100.00` | **`95.00%` / `95.28%`** | **`14.05` / `16.12`** | **`318.94` / `321.00`** | — | — |
| `uci_har_raw_imu_lstm` | Real Raw IMU (9-ch, T=28) | `0xEBA200C3` | `100.00` | **`44.90%` / `42.40%`** | **`48.68` / `50.74`** | **`1,540.40` / `1,542.47`** | — | — |
| `digits_onfpga_train_mlp` | Autonomous Train (`FWD+BWD+SGD`) | `0xEBA200C5` | `100.00` | **`5.28% → 73.61%`** (20 ep) | **`2.07 µs/smp`** (**`483k smp/s`**) | `59.50 ms` / `76.25 ms` (20 ep) | — | — |
| `digits_native_bf16_mlp` | Native `BF16` (`E8M7`, `8 DSP`) | `0xEBA200C6` | `50.00` | **`95.28%` / `96.39%`** | **`6.08` / `8.57`** | **`123.88` / `126.39`** | — | — |
| `digits_native_fp32_mlp` | Native `FP32` (`E8M23`, `16 DSP`) | `0xEBA200C7` | `50.00` (`66.67` OC) | **`95.28%` / `96.39%`** | **`9.50` / `12.01`** (`7.17` / `9.43` OC) | **`243.86` / `246.40`** (`182.93` / `185.20` OC) | — | — |

## Queued Embedded / Wild Additions
- **Full DeepFilterNet3-style denoiser:** `ERB Conv2D` + grouped `GRU` + 5-tap complex `DF` FIR
- **Google Speech Commands v2** (`DS-CNN` & `LSTM` Audio KWS)
- **UCI-HAR** (smartphone IMU gesture LSTM)
- **CIFAR-10** (tiny RGB CNN)
- Future precision tracks: **native `BF16`**, **native `FP32`**, and **on-FPGA `W^T δ` / `δ x^T` training**.
