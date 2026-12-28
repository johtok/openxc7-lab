#!/usr/bin/env python3
"""
PyTorch Quantization-Aware Training (QAT) module matching exact EBAZ4205 BFP8
hardware arithmetic (0xEBA200B7 / 0xEBA200B8 / 0xEBA200B9)!

Usage:
    from ml_e2e.ebaz_bfp8_torch import BFP8Linear, BFP8ReLU, export_ebfp8z4
    model = BFP8MLP(784, 128, 64, 10)
    # Train normally with AdamW / CrossEntropyLoss (STE forward/backward!)
    # Then call model.export_ebaz(X_te, y_te, "/tmp/model.ebfp8z4")!
"""
import struct
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


class _BFP8QuantSTE(torch.autograd.Function):
    """Symmetric signed 8-bit sign-magnitude quantizer [-127, 127] with STE."""
    @staticmethod
    def forward(ctx, x: torch.Tensor):
        amax = x.detach().abs().max().clamp(min=1e-9)
        scale = amax / 127.0
        q = torch.clamp(torch.round(x / scale), -127.0, 127.0)
        return q * scale

    @staticmethod
    def backward(ctx, grad_output: torch.Tensor):
        return grad_output


def bfp8_ste(x: torch.Tensor) -> torch.Tensor:
    return _BFP8QuantSTE.apply(x)


class BFP8Linear(nn.Module):
    """Drop-in replacement for nn.Linear with exact BFP8 STE forward."""
    def __init__(self, in_features: int, out_features: int):
        super().__init__()
        self.linear = nn.Linear(in_features, out_features)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w_q = bfp8_ste(self.linear.weight)
        return F.linear(x, w_q, self.linear.bias)


class BFP8ReLU(nn.Module):
    """ReLU + non-negative 7-bit [0, 127] quantization matching hardware relu_q8."""
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = F.relu(x)
        return bfp8_ste(y)


def _to_sm_u8(W: np.ndarray) -> np.ndarray:
    Wi = np.clip(W.astype(np.int32), -127, 127)
    sgn = (Wi < 0).astype(np.uint8) << 7
    mag = np.abs(Wi).astype(np.uint8) & 0x7F
    return (sgn | mag).astype(np.uint8)


def _pack_layer_4x16_sm(W: np.ndarray) -> np.ndarray:
    K, O = W.shape
    assert K % 4 == 0, f"K={K} must be divisible by 4"
    O_pad = ((O + 15) // 16) * 16
    Wp = np.zeros((K, O_pad), dtype=np.int8)
    Wp[:, :O] = W
    Wsm = _to_sm_u8(Wp)
    n_groups = O_pad // 16
    n_tiles = K // 4
    out = np.zeros((n_groups * n_tiles, 16), dtype=np.uint32)
    idx = 0
    for g in range(n_groups):
        for kt in range(n_tiles):
            for lane in range(16):
                b = Wsm[kt * 4 : (kt + 1) * 4, g * 16 + lane]
                out[idx, lane] = int(b[0]) | (int(b[1]) << 8) | (int(b[2]) << 16) | (int(b[3]) << 24)
            idx += 1
    return out


class BFP8MLP(nn.Module):
    """3-layer BFP8 MLP trainable in PyTorch and directly exportable to 0xEBA200B9."""
    def __init__(self, k0: int, h1: int, h2: int, o: int = 10):
        super().__init__()
        self.fc1 = BFP8Linear(k0, h1)
        self.act1 = BFP8ReLU()
        self.fc2 = BFP8Linear(h1, h2)
        self.act2 = BFP8ReLU()
        self.fc3 = BFP8Linear(h2, o)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = bfp8_ste(x)
        x = self.act1(self.fc1(x))
        x = self.act2(self.fc2(x))
        return self.fc3(x)

    @torch.no_grad()
    def export_ebfp8z4(self, X_te: np.ndarray, y_te: np.ndarray, out_path: str):
        """Quantize trained PyTorch weights -> exact hardware .ebfp8z4 (EBAZBF84)."""
        def q_t(a):
            a64 = a.astype(np.float64)
            sc = max(np.abs(a64).max(), 1e-9) / 127.0
            return np.clip(np.round(a64 / sc), -127, 127).astype(np.int8), sc

        W1 = self.fc1.linear.weight.cpu().numpy().T
        b1 = self.fc1.linear.bias.cpu().numpy()
        W2 = self.fc2.linear.weight.cpu().numpy().T
        b2 = self.fc2.linear.bias.cpu().numpy()
        W3 = self.fc3.linear.weight.cpu().numpy().T
        b3 = self.fc3.linear.bias.cpu().numpy()

        # Pad K0 up to multiple of 8 if needed
        K0_orig, H1 = W1.shape
        K0 = ((K0_orig + 7) // 8) * 8
        if K0 != K0_orig:
            W1p = np.zeros((K0, H1), dtype=W1.dtype); W1p[:K0_orig] = W1; W1 = W1p
            Xp = np.zeros((X_te.shape[0], K0), dtype=X_te.dtype); Xp[:, :K0_orig] = X_te; X_te = Xp

        qX, sx = q_t(X_te)
        qW1, sw1 = q_t(W1); ib1 = np.round(b1 / (sx * sw1)).astype(np.int32)
        h1_acc = np.maximum(0, qX.astype(np.int32) @ qW1.astype(np.int32) + ib1)
        sh1 = max(0, int(np.ceil(np.log2(max(h1_acc.max(), 1) / 127.0))))
        qH1 = np.clip(h1_acc >> sh1, 0, 127).astype(np.int8)
        sh1_s = sx * sw1 * (2 ** sh1)

        qW2, sw2 = q_t(W2); ib2 = np.round(b2 / (sh1_s * sw2)).astype(np.int32)
        h2_acc = np.maximum(0, qH1.astype(np.int32) @ qW2.astype(np.int32) + ib2)
        sh2 = max(0, int(np.ceil(np.log2(max(h2_acc.max(), 1) / 127.0))))
        qH2 = np.clip(h2_acc >> sh2, 0, 127).astype(np.int8)
        sh2_s = sh1_s * sw2 * (2 ** sh2)

        qW3, sw3 = q_t(W3); ib3 = np.round(b3 / (sh2_s * sw3)).astype(np.int32)
        hw_acc = ((qH2.astype(np.int32) @ qW3.astype(np.int32) + ib3).argmax(1) == y_te).mean()

        _, H2 = qW2.shape
        _, O = qW3.shape
        w1 = _pack_layer_4x16_sm(qW1)
        w2 = _pack_layer_4x16_sm(qW2)
        w3 = _pack_layer_4x16_sm(qW3)
        w_all = np.vstack([w1, w2, w3])
        assert w_all.shape[0] <= 2048, f"w_all={w_all.shape[0]} > 2048!"

        l2_base = int(w1.shape[0])
        k0_stride = K0 // 4
        k1_max = H1 // 4 - 1
        k2_max = H2 // 4 - 1
        g0_max = H1 // 16 - 1
        g1_max = H2 // 16 - 1
        bpi_m1 = K0 // 8 - 1

        b_buf = np.zeros(272, dtype=np.int32)
        b_buf[:H1] = ib1[:H1]
        b_buf[128 : 128 + H2] = ib2[:H2]
        b_buf[256 : 256 + O] = ib3[:O]
        x_bytes = _to_sm_u8(qX).tobytes()

        hdr = struct.pack(
            "<8sIIIIIIII",
            b"EBAZBF84",
            int(w_all.shape[0]),
            l2_base,
            (((k0_stride >> 8) & 1) << 24) | (k2_max << 16) | (k1_max << 8) | (k0_stride & 0xFF),
            (sh2 << 20) | (sh1 << 16) | (g1_max << 8) | g0_max,
            bpi_m1,
            int(qX.shape[0]),
            K0 // 8,
            len(x_bytes),
        )
        with open(out_path, "wb") as f:
            f.write(hdr)
            f.write(b_buf.astype("<i4").tobytes())
            f.write(w_all.astype("<u4").tobytes())
            f.write(x_bytes)
            f.write(y_te.astype(np.uint8).tobytes())
        return float(hw_acc), int(w_all.shape[0]), sh1, sh2
