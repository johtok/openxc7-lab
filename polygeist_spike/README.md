# Polygeist + CIRCT Spike (Isolated from Production Overlays)

Goal: lift [tiny_vit_attn.c](tiny_vit_attn.c) through `cgeist` -> MLIR `affine`/`scf`
to inspect polyhedral loop tiling/fusion options for the EBAZ4205 (`XC7Z010CLG400-1`).

> **Local disk note:** `/` currently has **20 GB free (96% used)**, so building
> `llvm/Polygeist` + `Clang` + `MLIR` from source (~25-50 GB build tree) is
> intentionally **not** run locally to avoid exhausting disk.

## Reproducible Commands (run on a host with >= 60 GB free)

```bash
# 1. Build isolated container image
podman build -t localhost/polygeist-spike -f Containerfile .

# 2. Lift TinyViT attention kernel to affine MLIR
podman run --rm -v "$PWD:/work:rw" localhost/polygeist-spike \
  cgeist /work/tiny_vit_attn.c -function=tiny_vit_forward -S \
    --raise-scf-to-affine -O2 -o /work/tiny_vit_attn.affine.mlir

# 3. Inspect affine loop nests / tile for XC7Z010 (32 DSP48E1, 48 RAMB18E1)
podman run --rm -v "$PWD:/work:rw" localhost/polygeist-spike \
  polygeist-opt /work/tiny_vit_attn.affine.mlir \
    --affine-loop-tile="tile-size=16" --affine-loop-fusion \
    -o /work/tiny_vit_attn.tiled.mlir
```

## Comparison Target (Hand-Tuned `0xEBA200CD` Baseline)
- `ebaz_hp01_bfp8_vit_dsp32`: `32 DSP48E1`, `34 RAMB18E1`, `74.34 MHz` STA (`PH_ARG` pipelined)
- `MNIST`: `88.80%` exact @ `80.00 MHz` (`85.83 / 88.01 us`, `11,701 img/s`)
- `Fashion-MNIST`: `79.70%` exact @ `100.00 MHz` (`68.70 / 70.81 us`, `14,626 img/s`)
