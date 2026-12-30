# EBAZ4205 Model Zoo (`XC7Z010CLG400-1`, `$15`)

Run any verified model in one command: `python3 model_zoo/run.py --list` / `python3 model_zoo/run.py --model <name>`.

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
| `deepfilternet3_erb_gru_df5` | Speech Enhancer (ERB+GRU+DF5 FIR) | `0xEBA200C8` | `66.67` (`52.77` STA) | **`+6.74 dB` SNR (`4.10→10.85`)** | **`109.01` / `111.35`** (`3.41/frm`, **`2,935×` RT**) | — | `224.7` | `1,317.4` |
| `uci_har561_imu_mlp` | Real Smartphone IMU (6-class) | `0xEBA200C1` | `100.00` | **`95.00%` / `95.28%`** | **`14.05` / `16.12`** | **`318.94` / `321.00`** | `15.12` | `198.14` |
| `uci_har_raw_imu_lstm` | Real Raw IMU (9-ch, T=28) | `0xEBA200C3` | `100.00` | **`44.90%` / `42.40%`** | **`48.68` / `50.74`** | **`1,540.40` / `1,542.47`** | `42.44` | `1,197.71` |
| `speech_commands_kws_cnn` | Audio KWS (8-class, mini) | `0xEBA200C2` | `133.33` | **`65.60%` / `65.20%`** (`65.50%` @ `100 MHz`) | **`25.13` / `27.08`** | **`587.56` / `589.48`** | `50.2` | `187.0` |
| `speech_commands_kws_lstm` | Audio KWS (8-class, LSTM) | `0xEBA200C3` | `100.00` | **`69.00%` / `71.90%`** | **`48.68` / `50.74`** | **`1,540.40` / `1,542.47`** | `47.4` | `1,213.3` |
| `cifar10_tiny_cnn_g28` | Object Vision (28×28 gray) | `0xEBA200C2` | `133.33` | **`47.60%` / `48.40%`** (`47.50%` @ `100 MHz`) | **`25.13` / `27.08`** | **`587.56` / `589.51`** | `50.2` | `187.0` |
| `cifar10_rgb_tiny_cnn` | Object Vision (28×28×3 RGB) | `0xEBA200CC` | `100.00` (`133.33` OC) | **`54.70%` / `54.20%`** (`54.60%` @ `133`) | **`62.84` / `64.96`** (`47.18` / `49.11` OC) | `724.49` / `726.53` (`b=16`) | — | — |
| `digits_onfpga_train_mlp` | Autonomous Train (`FWD+BWD+SGD`) | `0xEBA200C5` (`v4`) | `80.00` (`77.76` STA) | **`8.89% → 97.78%`** (`97.50%` @ `50 MHz`, `97.22%` ep 20) | **`2.71 µs/smp`** (**`369k smp/s`**) | **`77.97 ms` / `95.62 ms`** (20 ep) | — | — |
| `digits_native_bf16_mlp` | Native `BF16` (`E8M7`, `8 DSP`, `p5`) | `0xEBA200C6` | `100.00` (`72.84` STA) | **`95.28%` / `96.39%`** | **`3.47` / `5.56`** | **`72.92` / `75.04`** | `11.91` | `104.98` |
| `digits_native_fp32_mlp` | Native `FP32` (`E8M23`, `16 DSP`, `p4`) | `0xEBA200C7` | `100.00` (`80.52` STA) | **`95.28%` / `96.39%`** | **`4.87` / `6.98`** (`6.04` / `8.21` @ `80`) | **`122.67` / `124.78`** | `11.91` | `104.98` |
| `mnist_full_bf16_mlp` | Full `MNIST` `BF16` (`784→64→32→10`) | `0xEBA200C9` | `80.00` (`72.24` STA) | **`97.60%` / `97.60%`** | **`54.55` / `56.79`** | **`1,350.35` / `1,352.53`** | — | `378.11` |
| `mnist_full_fp32_mlp` | Full `MNIST` `FP32` (`784→32→16→10`) | `0xEBA200CA` | `80.00` (`77.98` STA) | **`95.90%` / `96.60%`** | **`51.04` / `53.24`** | `662.29` / `664.45` (`b=16`) | — | — |
| `mnist_tiny_vit` | Vision Transformer (`T=16, D=32`, `Q/K/V` + softmax + `PV` + `O` + res) | `0xEBA200CD` | `80.00` (`74.34` STA) | **`88.80%` / `90.80%`** | **`85.83` / `88.01`** (`68.70` / `70.79` @ `100`) | **`2,734.78` / `2,737.00`** | `28.83` | `311.27` |
| `fashion_mnist_tiny_vit` | Apparel ViT (`T=16, D=32`, shared `0xEBA200CD`) | `0xEBA200CD` | `100.00` (`74.34` STA) | **`79.70%` / `81.20%`** | **`68.70` / `70.81`** (`85.83` / `88.04` @ `80`) | **`2,187.86` / `2,189.96`** | `28.83` | `311.27` |
| `mnist_tiny_vit_ffn` | ViT Encoder (`Attn + FFN 32→64→32`, `PH_POST`) | `0xEBA200CE` | `66.67` (`61.97` STA) | **`92.90%` / `95.40%`** (`91.60%` @ `80`) | **`198.85` / `201.16`** (`165.74` / `167.96` @ `80`) | **`6,350.02` / `6,352.73`** | — | — |
| `fashion_mnist_tiny_vit_ffn` | Apparel ViT Encoder (`Attn + FFN`, shared `0xEBA200CE`) | `0xEBA200CE` | `80.00` (`61.97` STA) | **`84.00%` / `86.00%`** | **`165.74` / `167.95`** (`198.86` / `201.28` @ `66.67`) | **`5,291.98` / `5,294.23`** | — | — |
| `mnist_onfpga_train_amaranth` | Amaranth `TrainOp` (`784→32→10` `FWD+BWD+SGD`) | `0xEBA200CF` | `80.00` (`72.51` STA) | **`10.90% → 86.80%`** (5 ep) | `318.3` inf (`928 smp/s` trn) | `4.79 s / 5.39 s` (ep) | — | — |
| `fashion_mnist_onfpga_train_amaranth` | Amaranth `TrainOp` (Fashion, shared `0xEBA200CF`) | `0xEBA200CF` | `80.00` (`72.51` STA) | **`10.70% → 61.80%`** (5 ep) | `318.3` inf (`928 smp/s` trn) | `4.79 s / 5.39 s` (ep) | — | — |
| `mnist_onfpga_train16_amaranth` | Amaranth 16-lane TDP `TrainOp` (`x4` GP0) | `0xEBA200D0` | `66.67` (`79.85` STA) | **`9.70% → 84.60%`** (5 ep) | **`28.7` inf (`9,898 smp/s` e2e)** | **`335.6 / 505.1 ms`** (`14.3×` k!) | — | — |
| `fashion_mnist_onfpga_train16_amaranth` | Amaranth 16-lane TDP (Fashion, shared `0xEBA200D0`) | `0xEBA200D0` | `66.67` (`79.85` STA) | **`10.70% → 53.00%`** (5 ep) | **`28.7` inf (`9,873 smp/s` e2e)** | **`335.6 / 506.4 ms`** | — | — |
| `mnist_onfpga_train16_v2_dma` | Amaranth 16-lane v2 (`HP1` DMA + 2-stage pipe) | `0xEBA200D1` | `66.67` (`87.94` STA) | **`9.70% → 84.60%`** (5 ep) | **`30.2` inf (`15,167 smp/s` e2e)** | **`320.2 / 329.7 ms`** (**`16.3×` e2e!**) | — | — |
| `fashion_mnist_onfpga_train16_v2_dma` | Amaranth 16-lane v2 (Fashion, auto-reset `b1/b2`) | `0xEBA200D1` | `66.67` (`87.94` STA) | **`10.70% → 53.00%`** (5 ep) | **`30.2` inf (`15,165 smp/s` e2e)** | **`320.2 / 329.8 ms`** (`2.9%` DMA) | — | — |
| `mnist_onfpga_train16_v3_pipe` | Amaranth 16-lane v3 (`flush_p` + `b2_cur` + `35 DSP`) | `0xEBA200D2` | `66.67` (`101.74` STA) | **`9.70% → 84.60%`** (5 ep; `76.5%` @ `80` OC) | **`30.7` inf (`14,808 smp/s` e2e)** | **`328.1 / 337.7 ms`** (`-16 DSP`, `80s` P&R) | — | — |
| `mnist_784_256_10_ddr_train` | DDR3-streamed `784→256→10` (`397 KB > 270 KB` BRAM!) | `0xEBA200D3` | **`80.00`** (`110.91` STA) | **`10.40% → 84.30%`** (3 ep, exact!) | `1,477` inf (`237.0 smp/s` e2e) | **`21.06 / 21.10 s`** (**`272.2 MB/s` DDR3**) | — | — |
| `mnist_784_128_10_ddr_train` | DDR3-streamed `784→128→10` (`198.5 KB`, shared `D3`) | `0xEBA200D3` | **`80.00`** (`110.91` STA) | **`15.80% → 86.00%`** (ep 1) | `739.5` inf (`472.9 smp/s` e2e) | **`10.53 / 10.57 s`** (**`271.6 MB/s` DDR3**) | — | — |
| `mnist_784_256_10_ddr_b32` | DDR3 `B=32` `784→256→10` (`397 KB > 270 KB`, **`7.64×`!**) | `0xEBA200D4` | **`80.00`** (`91.42` STA) | **`10.40% → 85.20%`** (3 ep, exact!) | **`232.5` inf (`1,811.6 smp/s`)** | **`2.72 / 2.76 s`** (`66.6 MB/s` DDR3) | — | — |
| `mnist_784_128_10_ddr_b32` | DDR3 `B=32` `784→128→10` (`198.5 KB`, shared `D4`) | `0xEBA200D4` | `66.67` (`91.42` STA) | **`15.80% → 86.70%`** (3 ep) | **`139.5` inf (`3,005.2 smp/s`)** | **`1.62 / 1.66 s`** (`55.2 MB/s` DDR3) | — | — |
| `fashion_mnist_784_256_10_ddr_b32` | DDR3 `B=32` Fashion `784→256→10` (shared `D4`) | `0xEBA200D4` | **`80.00`** (`91.42` STA) | **`11.10% → 70.90%`** (3 ep, **`+17.9%`**!) | **`232.5` inf (`1,811.7 smp/s`)** | **`2.72 / 2.76 s`** (`66.6 MB/s` DDR3) | — | — |
| `mnist_784_512_10_ddr_b32` | DDR3 `B=32` `784→512→10` (**`794 KB = 2.94×` BRAM!**) | `0xEBA200D5` | **`80.00`** (`92.06` STA) | **`11.20% → 82.50%`** (3 ep, exact!) | `463.1` inf (`914.5 smp/s` e2e) | **`5.43 / 5.47 s`** (`67.2 MB/s` DDR3) | — | — |
| `fashion_mnist_784_512_10_ddr_b32` | DDR3 `B=32` Fashion `784→512→10` (**`2.94×` BRAM!**) | `0xEBA200D5` | **`80.00`** (`92.06` STA) | **`11.00% → 69.80%`** (3 ep) | `463.1` inf (`914.5 smp/s` e2e) | **`5.43 / 5.47 s`** (`67.2 MB/s` DDR3) | — | — |
| `mnist_784_256_10_int8sr` | **`INT8+LFSR-SR`** `784→256→10` (`196 KB`, **`-53%` DDR3!**) | `0xEBA200D6` | `66.67` (`82.07` STA) | **`10.40% → 84.90%`** (5 ep) | `253.2` inf (**`1,709.5 smp/s`**) | **`2.88 / 2.92 s`** (`31.4 MB/s` DDR3) | — | — |
| `mnist_784_512_10_int8sr` | **`INT8+LFSR-SR`** `784→512→10` (`392 KB`, **`+12%` vs `D5`**) | `0xEBA200D6` | `66.67` (`82.07` STA) | **`11.20% → 85.90%`** (5 ep) | `504.0` inf (**`862.8 smp/s`**) | **`5.75 / 5.79 s`** (`31.7 MB/s` DDR3) | — | — |
| `fashion_mnist_784_512_10_int8sr` | `INT8+LFSR-SR` Fashion `784→512→10` (ablation) | `0xEBA200D6` | `66.67` (`82.07` STA) | `11.00% → 39.30%` (best ep) | `504.0` inf (`862.8 smp/s`) | `5.75 / 5.79 s` (`31.7 MB/s` DDR3) | — | — |
| `mnist_784_512_10_bfp8sr` | **`BFP8(g=32)+SR`** `784→512→10` (**`400 KB`, `87.4%`!**) | `0xEBA200D7` | `50.00` (`72.03` STA) | **`11.20% → 87.40%`** (`86.8%` @ `66.7`) | `669.7` inf (`652.2 smp/s`) | **`7.62 / 7.67 s`** (`24.3 MB/s` DDR3) | — | — |
| `mnist_784_512_10_q8sr` | **`Q8.8+LFSR-SR`** `784→512→10` (**`88.70%` RECORD!**) | `0xEBA200D8` | `66.67` (`85.48` STA) | **`11.70% → 88.70%`** (**`+6.2%`** vs `D5`!) | `642.5` inf (`639.0 smp/s`) | **`7.78 / 7.83 s`** (`91.9 MB/s` DDR3) | — | — |
| `fashion_mnist_784_512_10_q8sr` | `Q8.8+LFSR-SR` Fashion `784→512→10` (shared `D8`) | `0xEBA200D8` | `66.67` (`85.48` STA) | **`11.00% → 70.60%`** (3 ep) | `642.5` inf (`639.0 smp/s`) | **`7.78 / 7.83 s`** (`91.9 MB/s` DDR3) | — | — |
| `mnist_784_1024_10_q8sr` | **`Q8.8+LFSR-SR` `784→1024→10` (`1.59 MB = 5.88×` BRAM!)** | `0xEBA200D8` | `66.67` (`85.48` STA) | **`15.90% → 86.50%`** (`85.6%` ep3) | `1,283` inf (`320.6 smp/s`) | **`15.55 / 15.60 s`** (`0.27%` ovh) | — | — |
| `fashion_mnist_784_1024_10_q8sr` | **`Q8.8+LFSR-SR` Fashion `1024` (`72.80%` RECORD!)** | `0xEBA200D8` | `66.67` (`85.48` STA) | **`11.30% → 72.80%`** (**`+19.8%`** vs `32`!) | `1,283` inf (`320.6 smp/s`) | **`15.55 / 15.60 s`** (`92.2 MB/s` DDR3) | — | — |
| `mnist_full60k_512_q8sr` | **FULL `60k/10k` `MNIST` `784→512→10` (`Q8.8+SR`)** | `0xEBA200D8` | `66.67` (`85.48` STA) | **`13.52% → 91.37%`** (ep 1, `10k` test!) | `641.0` inf (`639.3 smp/s`) | **`93.34 / 93.85 s`** (`0.54%` ovh) | — | — |
| `fashion_mnist_full60k_512_q8sr` | **FULL `60k/10k` `Fashion` `784→512→10` (`Q8.8+SR`)** | `0xEBA200D8` | `66.67` (`85.48` STA) | **`10.11% → 80.99%`** (2 ep, `10k` test!) | `641.0` inf (`639.3 smp/s`) | **`93.34 / 93.85 s`** (`91.8 MB/s` DDR3) | — | — |

## Queued Embedded / Wild Additions
- **Full DeepFilterNet3-style denoiser:** `ERB+GRU` + **5-tap `Q1.7` temporal `DF` FIR** ([train_dfn3_df5.py](file:///home/johtok/openxc7-lab/ml_e2e/train_dfn3_df5.py): validated **`3.63 → 14.63 dB` (`ERB+GRU`) → `15.66 dB` (`+DF5 Q1.7`, `+1.04 dB` extra, `-0.01 dB` vs `FP32`)**; next: fuse into `0xEBA200C4` `PH_OUT`)
- **Scale `BF16` (`0xEBA200C6`) / `FP32` (`0xEBA200C7`) to full `MNIST` (`784→64→32→10`):** `BF16` needs `48 RAMB18E1` (40% of chip), `FP32` needs `96 RAMB18E1` (80% of chip)
- **Trainer `0xEBA200C5` `80.56% → 97.22%`:** needs `iverilog`/`verilator` installed to dump exact cycle-1 divergence vs Python (FSM timing already exact at `208.1 cyc/sample`)
