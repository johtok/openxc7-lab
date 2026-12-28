#!/usr/bin/env python3
"""
Train real MNIST 784 -> 128 -> 64 -> 10 BNN/XNOR-Popcount model (1-bit weights + 1-bit activations)
in PyTorch with straight-through estimator (STE) + sign(x) binarization.
109,184 params = 13.3 KiB total (fits 4.8x inside 64 KiB BRAM!), enabling
2,048-4,096 OP/cyc XNOR-popcount throughput on XC7Z010 (chasing BC-250 ROCm at b=1000!).
"""
from __future__ import annotations
import gzip
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def load_idx_images(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=16).reshape(-1, 784).astype(np.float32) / 255.0


def load_idx_labels(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=8).astype(np.int64)


class BinSign(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x):
        ctx.save_for_backward(x)
        return torch.where(x >= 0, torch.ones_like(x), -torch.ones_like(x))

    @staticmethod
    def backward(ctx, grad_out):
        (x,) = ctx.saved_tensors
        return grad_out * (x.abs() <= 1.0).float()


def bin_ste(x):
    return BinSign.apply(x)


class BinLinear(nn.Module):
    def __init__(self, in_f, out_f):
        super().__init__()
        self.weight = nn.Parameter(torch.empty(out_f, in_f))
        nn.init.kaiming_uniform_(self.weight, a=1.0)
        self.bias = nn.Parameter(torch.zeros(out_f))

    def forward(self, x):
        return F.linear(x, bin_ste(self.weight), self.bias)


class XnorMNIST(nn.Module):
    def __init__(self):
        super().__init__()
        self.fc1 = BinLinear(784, 128)
        self.bn1 = nn.BatchNorm1d(128)
        self.fc2 = BinLinear(128, 64)
        self.bn2 = nn.BatchNorm1d(64)
        self.fc3 = BinLinear(64, 10)

    def forward(self, x):
        # Input thresholded at 0.25 -> {0->-1, 1->+1}
        xb = bin_ste(x - 0.25)
        h1 = self.bn1(self.fc1(xb))
        h1b = bin_ste(h1)
        h2 = self.bn2(self.fc2(h1b))
        h2b = bin_ste(h2)
        return self.fc3(h2b)


def fold_bn_threshold(bn: nn.BatchNorm1d, bias: torch.Tensor) -> np.ndarray:
    """Fold BatchNorm1d into a single integer XNOR-popcount threshold per neuron!"""
    w = bn.weight.detach().numpy()
    b = bn.bias.detach().numpy()
    m = bn.running_mean.detach().numpy()
    v = bn.running_var.detach().numpy()
    eps = bn.eps
    bb = bias.detach().numpy()
    # sign( (w / sqrt(v+eps)) * (y + bb - m) + b ) >= 0
    scale = w / np.sqrt(v + eps)
    # Effective shift in dot-product space: (w/sqrt(v+eps)) * (y + bb - m) + b >= 0
    # When scale > 0: y >= m - bb - b / scale
    # When scale < 0: y <= m - bb - b / scale  <=>  -y >= -(m - bb - b / scale)
    raw_thr = m - bb - b / np.where(np.abs(scale) > 1e-8, scale, 1e-8)
    thr = np.where(scale < 0, -raw_thr, raw_thr)
    flip = (scale < 0).astype(np.int8)
    return thr.astype(np.float32), flip


def main():
    torch.manual_seed(42)
    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    X_tr_t = torch.from_numpy(X_tr)
    y_tr_t = torch.from_numpy(y_tr)
    X_te_t = torch.from_numpy(X_te)

    model = XnorMNIST()
    opt = torch.optim.AdamW(model.parameters(), lr=5e-3, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=20)
    for ep in range(20):
        model.train()
        perm = torch.randperm(len(X_tr_t))
        for i in range(0, len(X_tr_t), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(model(X_tr_t[idx]), y_tr_t[idx])
            loss.backward()
            opt.step()
        sched.step()
        with torch.no_grad():
            for p in (model.fc1.weight, model.fc2.weight, model.fc3.weight):
                p.clamp_(-1.0, 1.0)
        if (ep + 1) in (5, 10, 15, 20):
            model.eval()
            with torch.no_grad():
                acc = (model(X_te_t).argmax(1).numpy() == y_te).mean()
            print(f"  XNOR ep {ep+1:2d}: 10k test acc = {acc*100:.2f}%")

    model.eval()
    # Convert to pure 1-bit {0,1} XNOR-popcount!
    # dot({-1,+1}) = 2 * popcount(XNOR(a,b)) - K
    # So dot >= thr  <=>  popcount >= ceil((thr + K) / 2)
    W1 = (model.fc1.weight.detach().numpy() >= 0).astype(np.uint8)
    W2 = (model.fc2.weight.detach().numpy() >= 0).astype(np.uint8)
    W3 = (model.fc3.weight.detach().numpy() >= 0).astype(np.uint8)
    X_bin = (X_te >= 0.25).astype(np.uint8)

    thr1, flip1 = fold_bn_threshold(model.bn1, model.fc1.bias)
    thr2, flip2 = fold_bn_threshold(model.bn2, model.fc2.bias)
    # Flip weights & negate threshold where BN scale < 0 so HW only does `popcnt >= thr`!
    for j in range(128):
        if flip1[j]:
            W1[j] = 1 - W1[j]
    for j in range(64):
        if flip2[j]:
            W2[j] = 1 - W2[j]
    pt1 = np.ceil((thr1 + 784.0) / 2.0).astype(np.int16)
    pt2 = np.ceil((thr2 + 128.0) / 2.0).astype(np.int16)
    b3 = np.round(model.fc3.bias.detach().numpy() / 2.0).astype(np.int16)

    # Exact HW simulation using ONLY XNOR + popcount + integer threshold!
    xi, wi1, wi2, wi3 = X_bin.astype(np.int32), W1.astype(np.int32), W2.astype(np.int32), W3.astype(np.int32)
    pc1 = (xi @ wi1.T) + ((1 - xi) @ (1 - wi1).T)
    h1 = (pc1 >= pt1[None, :]).astype(np.uint8)
    h1i = h1.astype(np.int32)
    pc2 = (h1i @ wi2.T) + ((1 - h1i) @ (1 - wi2).T)
    h2 = (pc2 >= pt2[None, :]).astype(np.uint8)
    h2i = h2.astype(np.int32)
    pc3 = (h2i @ wi3.T) + ((1 - h2i) @ (1 - wi3).T) + b3[None, :]
    # Verify layer-by-layer match with PyTorch eval()
    with torch.no_grad():
        xb_t = torch.where(X_te_t >= 0.25, torch.ones_like(X_te_t), -torch.ones_like(X_te_t))
        h1_t = (model.bn1(model.fc1(xb_t)) >= 0).numpy().astype(np.uint8)
        h2_t = (model.bn2(model.fc2(torch.from_numpy(np.where(h1_t==1, 1.0, -1.0).astype(np.float32)))) >= 0).numpy().astype(np.uint8)
    print(f"  Layer1 bit match vs PyTorch: {(h1 == h1_t).mean()*100:.2f}%")
    print(f"  Layer2 bit match vs PyTorch: {(h2 == h2_t).mean()*100:.2f}%")
    acc_hw = float(np.mean(np.argmax(pc3, axis=1) == y_te))
    print(f"Pure integer XNOR-POPCOUNT (10k test): {acc_hw*100:.2f}% | pt1=[{pt1.min()},{pt1.max()}] pt2=[{pt2.min()},{pt2.max()}]")

    out = Path(__file__).resolve().parent.parent / "artifacts" / "ml_models" / "mnist_xnor"
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out / "mnist_xnor.npz", W1=W1, W2=W2, W3=W3, pt1=pt1, pt2=pt2, b3=b3,
             X_te=X_bin[:1000], y_te=y_te[:1000], acc_10k=acc_hw)
    print(f"Saved {out / 'mnist_xnor.npz'} | binary weights={((784*128+128*64+64*10)+7)//8:,} bytes")


if __name__ == "__main__":
    main()
