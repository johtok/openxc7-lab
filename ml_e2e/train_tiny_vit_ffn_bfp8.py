#!/usr/bin/env python3
"""Track A: Train & calibrate EXACT-INTEGER BFP8 TinyViT + FFN Encoder Block
(T=16, D=32: Attn(Q/K/V + exp-LUT softmax + PV + O-proj + pow2 res + ReLU)
             + FFN(32->64->32, ReLU + pow2 res + ReLU)
             + Mean-Pool + CLS head).
"""
from __future__ import annotations
from pathlib import Path
import sys
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_tiny_vit import load_idx_images, load_idx_labels, patchify_16x32


class TinyViTFFN(nn.Module):
    def __init__(self, T: int = 16, D: int = 32, H: int = 64, C: int = 10):
        super().__init__()
        self.D = D
        self.pos = nn.Parameter(torch.randn(1, T, D) * 0.05)
        self.wq = nn.Linear(D, D, bias=False)
        self.wk = nn.Linear(D, D, bias=False)
        self.wv = nn.Linear(D, D, bias=False)
        self.wo = nn.Linear(D, D, bias=False)
        self.f1 = nn.Linear(D, H, bias=False)
        self.f2 = nn.Linear(H, D, bias=False)
        self.cls = nn.Linear(D, C, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        xp = x + self.pos
        q, k, v = self.wq(xp), self.wk(xp), self.wv(xp)
        att = F.softmax((q @ k.transpose(-2, -1)) / (self.D ** 0.5), dim=-1)
        y = F.relu(self.wo(att @ v) + xp)
        z = F.relu(self.f2(F.relu(self.f1(y))) + y)
        return self.cls(z.mean(dim=1))


def q_pow2(W: np.ndarray, s_in: float, target_max: float) -> tuple[np.ndarray, float, int]:
    sw_raw = float(np.max(np.abs(W))) / 127.0
    s_out = max(target_max / 127.0, 1e-6)
    sh = max(0, int(np.floor(np.log2(max(1e-9, s_out / (s_in * sw_raw))))))
    sw = s_out * (2.0 ** (-sh)) / s_in
    return np.clip(np.rint(W / sw), -127, 127).astype(np.int32), s_out, sh


def train_and_export(name: str, data_dir: str, out_path: str) -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr = patchify_16x32(load_idx_images(f"{data_dir}/train-images-idx3-ubyte.gz"))
    y_tr = load_idx_labels(f"{data_dir}/train-labels-idx1-ubyte.gz")
    X_te = patchify_16x32(load_idx_images(f"{data_dir}/t10k-images-idx3-ubyte.gz"))
    y_te = load_idx_labels(f"{data_dir}/t10k-labels-idx1-ubyte.gz")

    m = TinyViTFFN(16, 32, 64, 10)
    opt = torch.optim.AdamW(m.parameters(), lr=4e-3, weight_decay=1e-4)
    xt, yt = torch.from_numpy(X_tr), torch.from_numpy(y_tr)
    xte, yte = torch.from_numpy(X_te[:1000]), y_te[:1000]
    for _ in range(15):
        m.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i : i + 256]
            opt.zero_grad()
            F.cross_entropy(m(xt[idx]), yt[idx]).backward()
            opt.step()
    m.eval()

    with torch.no_grad():
        xp_f = (xte + m.pos).numpy()
        q_f = m.wq(torch.from_numpy(xp_f)).numpy()
        k_f = m.wk(torch.from_numpy(xp_f)).numpy()
        v_f = m.wv(torch.from_numpy(xp_f)).numpy()
        p_f = F.softmax(torch.from_numpy(np.einsum("ntd,nsd->nts", q_f, k_f) / np.sqrt(32.0)), dim=-1).numpy()
        c_f = np.einsum("nts,nsd->ntd", p_f, v_f).astype(np.float32)
        o_f = m.wo(torch.from_numpy(c_f)).numpy()
        y_f = np.maximum(0.0, o_f + xp_f)
        h_f = np.maximum(0.0, m.f1(torch.from_numpy(y_f)).numpy())
        z_f = np.maximum(0.0, m.f2(torch.from_numpy(h_f)).numpy() + y_f)
        out_f = m.cls(torch.from_numpy(z_f.mean(axis=1))).numpy()

    s_xp = float(np.max(np.abs(xp_f))) / 127.0
    qPos = np.clip(np.rint(m.pos.detach().numpy()[0] / s_xp), -127, 127).astype(np.int32)
    qX_te = np.clip(np.rint(X_te[:1000] / s_xp), 0, 127).astype(np.int32)
    qXp = np.clip(qX_te + qPos[None, :, :], -127, 127)

    qWq, s_q, sh_q = q_pow2(m.wq.weight.detach().numpy(), s_xp, float(np.max(np.abs(q_f))))
    qWk, s_k, sh_k = q_pow2(m.wk.weight.detach().numpy(), s_xp, float(np.max(np.abs(k_f))))
    qWv, s_v, sh_v = q_pow2(m.wv.weight.detach().numpy(), s_xp, float(np.max(np.abs(v_f))))

    Q = np.clip((qXp @ qWq.T) >> sh_q, -127, 127)
    K = np.clip((qXp @ qWk.T) >> sh_k, -127, 127)
    V = np.clip((qXp @ qWv.T) >> sh_v, -127, 127)

    S_raw = np.einsum("ntd,nsd->nts", Q, K)
    s_s_raw = (s_q * s_k) / np.sqrt(32.0)
    sh_s = max(0, int(np.ceil(np.log2(max(1.0, float(np.max(S_raw.max(-1, keepdims=True) - S_raw))) / 255.0))))
    S = S_raw >> sh_s
    d_idx = np.arange(256, dtype=np.float64)
    exp_lut = np.clip(np.rint(127.0 * np.exp(-d_idx * (s_s_raw * (2.0 ** sh_s)))), 0, 127).astype(np.uint8)
    E = exp_lut[np.clip(S.max(axis=-1, keepdims=True) - S, 0, 255)].astype(np.int32)
    P = (E * 127) // np.maximum(1, E.sum(axis=-1, keepdims=True))
    C = np.clip(np.einsum("nts,nsd->ntd", P, V) >> 7, -127, 127)

    sh_res1 = max(0, int(np.ceil(np.log2(max(1.0, float(np.max(np.abs(y_f))) / float(np.max(np.abs(xp_f))))))))
    s_y = s_xp * (2.0 ** sh_res1)
    qWo, _, sh_o = q_pow2(m.wo.weight.detach().numpy(), s_v, s_y * 127.0)
    Y = np.clip(np.maximum(0, ((C @ qWo.T) >> sh_o) + (qXp >> sh_res1)), 0, 127)

    qF1, s_h, sh_f1 = q_pow2(m.f1.weight.detach().numpy(), s_y, float(np.max(np.abs(h_f))))
    H = np.clip(np.maximum(0, (Y @ qF1.T) >> sh_f1), 0, 127)

    sh_res2 = max(0, int(np.ceil(np.log2(max(1.0, float(np.max(np.abs(z_f))) / float(np.max(np.abs(y_f))))))))
    s_z = s_y * (2.0 ** sh_res2)
    qF2, _, sh_f2 = q_pow2(m.f2.weight.detach().numpy(), s_h, s_z * 127.0)
    Z = np.clip(np.maximum(0, ((H @ qF2.T) >> sh_f2) + (Y >> sh_res2)), 0, 127)
    Zm = Z.mean(axis=1).astype(np.int32)

    sw_c = float(np.max(np.abs(m.cls.weight.detach().numpy()))) / 127.0
    qWc = np.clip(np.rint(m.cls.weight.detach().numpy() / sw_c), -127, 127).astype(np.int32)
    ibc = np.rint(m.cls.bias.detach().numpy() / (s_z * sw_c)).astype(np.int32)
    out_q = Zm @ qWc.T + ibc

    acc_fp32 = float((out_f.argmax(1) == yte).mean())
    acc_int = float((out_q.argmax(1) == yte).mean())
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        qPos=qPos.astype(np.int8), qWq=qWq.astype(np.int8), qWk=qWk.astype(np.int8),
        qWv=qWv.astype(np.int8), qWo=qWo.astype(np.int8),
        qF1=qF1.astype(np.int8), qF2=qF2.astype(np.int8),
        qWc=qWc.astype(np.int8), ibc=ibc, exp_lut=exp_lut,
        sh_q=np.int32(sh_q), sh_k=np.int32(sh_k), sh_v=np.int32(sh_v),
        sh_s=np.int32(sh_s), sh_o=np.int32(sh_o), sh_res1=np.int32(sh_res1),
        sh_f1=np.int32(sh_f1), sh_f2=np.int32(sh_f2), sh_res2=np.int32(sh_res2),
        qX_te=qX_te.astype(np.uint8), y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_int),
    )
    print(f"[{name}] FP32: {100*acc_fp32:.2f}% | BFP8 EXACT INT: {100*acc_int:.2f}% "
          f"sh=({sh_q},{sh_k},{sh_v},{sh_s},{sh_o},r1={sh_res1},f1={sh_f1},f2={sh_f2},r2={sh_res2})")


if __name__ == "__main__":
    train_and_export("MNIST", "/tmp/mnist", "artifacts/ml_models/bfp8_tiny_vit_ffn_exact.npz")
    train_and_export("Fashion-MNIST", "/tmp/fashion_mnist", "artifacts/ml_models/bfp8_fashion_tiny_vit_ffn_exact.npz")
