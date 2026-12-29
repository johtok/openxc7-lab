# OpenXC7 Lab

A reproducible open-source FPGA compiler benchmarking, optimization, and hardware-validation lab targeting the **EBAZ4205 (`XC7Z010CLG400-1`)**.

## Layout
- `AGENTS.md` — operational rules & constraints
- `docs/` — `initial_state.md`, `roadmap.md`, `research_notes.md`
- `benchmarks/manifests/` — machine-readable YAML benchmark manifests
- `benchmarks/micro/` — controlled RTL microbenchmarks
- `runner/lab.py` — lightweight orchestrator using rootless Podman (`localhost/ebaz-openxc7:2026-11-28`)
- `compiler/ebaz_ir_amaranth.py` — **preferred overlay generator** (`PyTorch Sequential` / `LayerOp` IR → **Amaranth HDL** → `RTLIL` → `Yosys` wrapping `bfp8_dot4x16_sm_dsp32`; swept 5/5 real-model benchmarks vs Calyx in `backend_bench/`)
- `model_zoo/` — 22 unique live-verified models across 13 overlays (`0xEBA200C1`–`0xEBA200CE`), runnable via `python3 model_zoo/run.py --model <name>`
- `results/` — ignored SQLite/JSONL/log artifacts from runs
- `artifacts/` — ignored synthesis netlists (cached by config hash), FASM, and bitstreams

## Quick Start
```bash
python3 runner/lab.py doctor
python3 runner/lab.py hw status
python3 runner/lab.py bench suite micro --flows default,abc9 --seeds 1,2
python3 runner/lab.py report
```

Reuses the existing OpenXC7 container and verified board bring-up in `../ebaz4205-bringup/`.
