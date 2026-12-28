#!/usr/bin/env python3
"""QAT TinyViT (T=16, D=32, pos+ReLU, STE int8 weights & activations, exp-LUT softmax)
closing the 36% PTQ -> ~85%+ BFP8 gap for a future 0xEBA200CD Transformer overlay."""
from __future__ import annotations
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from train_tiny_vit import load_idx_images, load_idx_labels, patchify_16x32, build_exp_lut, sim_bfp8_vit


def ste_i8(x: torch.Tensor, scale: float) -> torch.Tensor:
    q = torch.clamp(torch.round(x / scale), -127.0, 127.0) * scale
    return x + (q - x).detach()


class QATTinyViT(nn.Module):
    def __init__(self, T: int = 16, D: int = 32, C: int = 10):
        super().__init__()
        self.D = D
        self.pos = nn.Parameter(torch.randn(1, T, D) * 0.05)
        self.wq = nn.Linear(D, D, bias=False)
        self.wk = nn.Linear(D, D, bias=False)
        self.wv = nn.Linear(D, D, bias=False)
        self.wo = nn.Linear(D, D, bias=False)
        self.cls = nn.Linear(D, C, bias=True)

    def _qlin(self, layer: nn.Linear, x: torch.Tensor) -> torch.Tensor:
        sw = float(layer.weight.detach().abs().max().clamp(min=1e-6)) / 127.0
        wq = ste_i8(layer.weight, sw)
        return F.linear(x, wq, layer.bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        xp = ste_i8(x + self.pos, 1.0 / 127.0)
        q = ste_i8(self._qlin(self.wq, xp), 4.0 / 127.0)
        k = ste_i8(self._qlin(self.wk, xp), 4.0 / 127.0)
        v = ste_i8(self._qlin(self.wv, xp), 4.0 / 127.0)
        p = F.softmax((q @ k.transpose(-1, -2)) / (self.D ** 0.5), dim=-1)
        p = ste_i8(p, 1.0 / 127.0)
        c = ste_i8(p @ v, 4.0 / 127.0)
        y = F.relu(self._qlin(self.wo, c) + xp)
        y = ste_i8(y, 2.0 / 127.0)
        return self._qlin(self.cls, y.mean(dim=1))


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr = patchify_16x32(load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz"))
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = patchify_16x32(load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz"))
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    m = QATTinyViT(16, 32, 10)
    opt = torch.optim.AdamW(m.parameters(), lr=4e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=15)
    xt, yt = torch.from_numpy(X_tr), torch.from_numpy(y_tr)
    xte, yte = torch.from_numpy(X_te[:1000]), y_te[:1000]
    for _ in range(15):
        m.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i : i + 256]
            opt.zero_grad()
            F.cross_entropy(m(xt[idx]), yt[idx]).backward()
            torch.nn.utils.clip_grad_norm_(m.parameters(), 2.0)
            opt.step()
        sched.step()
    m.eval()
    with torch.no_grad():
        acc_qat = float((m(xte).argmax(1).numpy() == yte).mean())
    print(f"QAT TinyViT (FP32-STE): {100*acc_qat:.2f}%")

    # Exact power-of-2 shift: q_in * q_w * (s_in * sw / s_out) == (q_in * q_w) >> sh
    def q_pow2(w: np.ndarray, s_in: float, s_out: float):
        s_raw = max(float(np.max(np.abs(w))), 1e-6) / 127.0
        sh = int(np.clip(np.rint(np.log2(s_out / (s_in * s_raw))), 1, 14))
        sw = (s_out / s_in) * (2.0 ** (-sh))
        return np.clip(np.rint(w / sw), -127, 127).astype(np.int32), sw, sh

    qPos = np.clip(np.rint(m.pos.detach().numpy()[0] * 127.0), -127, 127).astype(np.int32)
    qWq, _, sh_q = q_pow2(m.wq.weight.detach().numpy(), 1.0 / 127.0, 4.0 / 127.0)
    qWk, _, sh_k = q_pow2(m.wk.weight.detach().numpy(), 1.0 / 127.0, 4.0 / 127.0)
    qWv, _, sh_v = q_pow2(m.wv.weight.detach().numpy(), 1.0 / 127.0, 4.0 / 127.0)
    qWo, _, sh_o = q_pow2(m.wo.weight.detach().numpy(), 4.0 / 127.0, 1.0 / 127.0)
    sw_c = max(float(np.max(np.abs(m.cls.weight.detach().numpy()))), 1e-6) / 127.0
    qWc = np.clip(np.rint(m.cls.weight.detach().numpy() / sw_c), -127, 127).astype(np.int32)
    ibc = np.rint(m.cls.bias.detach().numpy() / ((1.0 / 127.0) * sw_c)).astype(np.int32)
    qX_te = np.clip(np.rint(X_te[:1000] * 127.0), 0, 127).astype(np.int32)
    # Match exp_lut to Q,K scale (s_qk = (4/127)^2 / sqrt(32))
    d_idx = np.arange(256, dtype=np.float64)
    scale_s = ((4.0 / 127.0) ** 2) / np.sqrt(32.0)
    exp_lut = np.clip(np.rint(127.0 * np.exp(-d_idx * scale_s * 16.0)), 0, 127).astype(np.uint8)

    # Exact per-matrix shift simulation
    Xp = np.clip(qX_te + qPos[None, :, :], -127, 127)
    Q = np.clip((Xp @ qWq.T) >> sh_q, -127, 127)
    K = np.clip((Xp @ qWk.T) >> sh_k, -127, 127)
    V = np.clip((Xp @ qWv.T) >> sh_v, -127, 127)
    S = np.einsum("ntd,nsd->nts", Q, K) >> 4
    E = exp_lut[np.clip(S.max(axis=-1, keepdims=True) - S, 0, 255)].astype(np.int32)
    P = (E * 127) // np.maximum(1, E.sum(axis=-1, keepdims=True))
    C = np.clip(np.einsum("nts,nsd->ntd", P, V) >> 7, -127, 127)
    Y = np.clip(np.maximum(0, ((C @ qWo.T) >> sh_o) + Xp), 0, 127)
    out = Y.mean(axis=1).astype(np.int32) @ qWc.T + ibc
    acc_int = float((out.argmax(1) == yte).mean())
    sh_s = 4
    print(f"BFP8 QAT TinyViT EXACT INTEGER: {100*acc_int:.2f}%  sh_qkv=({sh_q},{sh_k},{sh_v}) sh_s={sh_s} sh_o={sh_o}")
    out_path = Path("artifacts/ml_models/bfp8_tiny_vit_qat.npz")
    np.savez_compressed(
        out_path,
        qPos=qPos.astype(np.int8), qWq=qWq.astype(np.int8), qWk=qWk.astype(np.int8),
        qWv=qWv.astype(np.int8), qWo=qWo.astype(np.int8), qWc=qWc.astype(np.int8),
        ibc=ibc, sh_q=np.int32(sh_q), sh_k=np.int32(sh_k), sh_v=np.int32(sh_v),
        sh_s=np.int32(sh_s), sh_o=np.int32(sh_o), exp_lut=exp_lut,
        qX_te=qX_te.astype(np.uint8), y_te=yte.astype(np.uint8),
        acc_qat=np.float32(acc_qat), acc_int=np.float32(acc_int),
    )
    print(f"SAVED {out_path}")


if __name__ == "__main__":
    main()
