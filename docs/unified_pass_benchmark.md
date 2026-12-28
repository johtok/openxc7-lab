# Unified `xilinx_dsp_pack.so` — 5-Seed Routed Benchmark Report

Target: `XC7Z010CLG400-1` · Seeds: `1..5` · All RTL unmodified & pragma-free · Pass: `patches/yosys/xilinx_dsp_pack.so`

| Benchmark | Mode | DSP48E1 | `SLICE_LUTX` | `SLICE_FFX` | CARRY4 | Fmax mean (min–max) MHz | P&R mean (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gemv_relu_u4xs4` (64 MAC/cyc ReLU UINT4 x INT4 (borrow-corr)) | Baseline | 64 | 534 | 128 | 0 | 553.5* (463.0–620.4) | 8.9s |
| `gemv_relu_u4xs4` (64 MAC/cyc ReLU UINT4 x INT4 (borrow-corr)) | **`xilinx_dsp_pack`** | 32 | 1908 | 128 | 160 | 585.2* (480.3–690.6) | 24.0s |
| `sys_u4_8x8_bcast` (64 MAC/cyc UINT4 x UINT4) | Baseline | 0 | 5027 | 1472 | 320 | 170.2 (163.9–173.1) | 18.4s |
| `sys_u4_8x8_bcast` (64 MAC/cyc UINT4 x UINT4) | **`xilinx_dsp_pack`** | 32 | 245 | 320 | 0 | 732.4* (689.2–766.3) | 25.2s |
| `sys_u2_240mac_bcast` (240 MAC/cyc UINT2 x UINT2 (100% DSP)) | Baseline | 0 | 7622 | 2528 | 720 | 208.1 (195.1–222.0) | 25.6s |
| `sys_u2_240mac_bcast` (240 MAC/cyc UINT2 x UINT2 (100% DSP)) | **`xilinx_dsp_pack`** | 80 | 1209 | 128 | 0 | 477.5* (437.1–497.3) | 15.0s |

*`Fmax` values marked `*` exceed the XC7Z010-1 DS187 `DSP48E1` silicon limit (~`464 MHz`) due to missing internal/min-period arcs in `nextpnr-xilinx 7077312a` (see [nextpnr_dsp_timing_issue.md](nextpnr_dsp_timing_issue.md)).*
