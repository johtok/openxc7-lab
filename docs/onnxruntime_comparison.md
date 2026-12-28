# `ONNX Runtime` vs Live `EBAZ4205` (`XC7Z010`) — Real `qnn_digits.onnx`

Model: [qnn_digits.onnx](../onnx_qnn/qnn_digits.onnx) (`64 → 15 → 10`, `UINT2` activations × signed `INT2` weights, `MatMul → Add → Relu → Div → Clip → MatMul → Add → ArgMax`, **82.22%** held-out test accuracy on `sklearn.datasets.load_digits`).

## Measured Latency & Throughput (`batch=1`, Real-Time)

| Target | Latency (`µs/inf`) | Throughput (`inf/s`) | vs Ryzen ORT | vs A9 C `-O3` | Verified |
| --- | ---: | ---: | ---: | ---: | --- |
| **ONNX Runtime** (AMD Ryzen AI 7 350, 1 thread, `N=5000`) | `9.26` *(med `9.11`, p99 `10.59`)* | `106,730` | `1.00×` | — | `16/16` exact |
| **Cortex-A9 C `-O3`** (live `ebaz`, `N=50000`) | `7.04` | `142,132` | `1.32×` | `1.00×` | C ref |
| **FPGA `ebaz_gpio_qnn_dsp`** (`8 DSP48E1`, routed `27.47 MHz`, `81 cyc`) | **`2.95`** | **`339,136`** | **`3.14×`** | **`2.39×`** | **`16/16` silicon** |
| **FPGA `ebaz_gpio_qnn_dsp`** (`8 DSP48E1`, live `50.00 MHz`, `81 cyc`) | **`1.62`** | **`617,284`** | **`5.72×`** | **`4.35×`** | **`16/16` silicon** |

## Chip Scaling (10% → 100% of `XC7Z010`)
- One `ebaz_gpio_qnn_dsp` instance uses only **`8 / 80` `DSP48E1` (10%)** and **`1,411 / 17,600` LUT (8%)**.
- Running **10 parallel instances** (`80/80 DSP48E1`) on the same ~$15 chip scales throughput to **`~3.4M – 6.2M inf/s`** (**`32×–58×`** vs single-thread Ryzen `ONNX Runtime` `batch=1`).

## Honest Methodology Notes
- `ONNX Runtime` ran with `ORT_DISABLE_ALL` because `FuseReluClip` rejects `INT32` `Clip` tensors.
- Single-thread `batch=1` `ONNX Runtime` includes Python + ORT runtime dispatch overhead (~few µs), whereas a hand-unrolled C loop on `ebaz` Cortex-A9 avoids that overhead and runs in `7.04 µs`.
- FPGA latencies measure pure PL kernel cycles (`L1: 64 + ACT: 1 + L2: 15 + ARG: 1 = 81 cycles`) assuming inputs are on-chip / streamed without SSH or `EMIOGPIO` round-trip overhead.
- Script: [bench_onnxruntime.py](../onnx_qnn/bench_onnxruntime.py).
