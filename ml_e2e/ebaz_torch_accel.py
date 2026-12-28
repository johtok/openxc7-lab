#!/usr/bin/env python3
"""
Live PyTorch -> EBAZ4205 FPGA Accelerator Client.

Connects to ebaz_accel_server (TCP :5555) so PyTorch can push BFP8MLP weights
directly into the XC7Z010's 128 KiB BRAM and run live inference batches on silicon.
"""
import gzip
import socket
import struct
import sys
import time
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ml_e2e.ebaz_bfp8_torch import BFP8MLP, _pack_layer_4x16_sm, _to_sm_u8


def _recv_all(sock: socket.socket, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk:
            raise ConnectionError("socket closed")
        out.extend(chunk)
    return bytes(out)


class EbazAccelerator:
    def __init__(self, host: str = "192.168.50.100", port: int = 5555):
        self.sock = socket.create_connection((host, port), timeout=10.0)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.id = self.ping()
        self.sx = 1.0
        self.bpi = 0

    def close(self):
        self.sock.close()

    def ping(self) -> int:
        self.sock.sendall(struct.pack("<IIII", 1, 0, 0, 0))
        rep = struct.unpack("<IIII", _recv_all(self.sock, 16))
        return rep[0]

    @torch.no_grad()
    def load_model(self, model: BFP8MLP, X_calib: np.ndarray) -> tuple[float, int, int, int]:
        def q_t(a):
            a64 = a.astype(np.float64)
            sc = max(np.abs(a64).max(), 1e-9) / 127.0
            return np.clip(np.round(a64 / sc), -127, 127).astype(np.int8), sc

        W1 = model.fc1.linear.weight.cpu().numpy().T
        b1 = model.fc1.linear.bias.cpu().numpy()
        W2 = model.fc2.linear.weight.cpu().numpy().T
        b2 = model.fc2.linear.bias.cpu().numpy()
        W3 = model.fc3.linear.weight.cpu().numpy().T
        b3 = model.fc3.linear.bias.cpu().numpy()

        K0, H1 = W1.shape
        _, H2 = W2.shape
        _, O = W3.shape
        qX, sx = q_t(X_calib)
        self.sx = sx
        self.bpi = K0 // 8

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
        w_all = np.vstack([_pack_layer_4x16_sm(qW1), _pack_layer_4x16_sm(qW2), _pack_layer_4x16_sm(qW3)])
        n_slots = int(w_all.shape[0])
        l2_base = int((H1 // 16) * (K0 // 4))
        k0_stride = K0 // 4
        k_reg = (((k0_stride >> 8) & 1) << 24) | ((H2 // 4 - 1) << 16) | ((H1 // 4 - 1) << 8) | (k0_stride & 0xFF)
        g_reg = (sh2 << 20) | (sh1 << 16) | ((H2 // 16 - 1) << 8) | (H1 // 16 - 1)
        b_buf = np.zeros(272, dtype=np.int32)
        b_buf[:H1] = ib1[:H1]
        b_buf[128 : 128 + H2] = ib2[:H2]
        b_buf[256 : 256 + O] = ib3[:O]

        hdr = struct.pack("<IIII", 2, n_slots, l2_base, self.bpi - 1)
        payload = struct.pack("<II", k_reg, g_reg) + b_buf.astype("<i4").tobytes() + w_all.astype("<u4").tobytes()
        self.sock.sendall(hdr + payload)
        rep = struct.unpack("<IIII", _recv_all(self.sock, 16))
        return rep[1] / 10.0, n_slots, sh1, sh2

    def infer_batch(self, X: np.ndarray) -> tuple[np.ndarray, int, float]:
        qX = np.clip(np.round(X.astype(np.float64) / self.sx), -127, 127).astype(np.int8)
        x_bytes = _to_sm_u8(qX).tobytes()
        n = int(qX.shape[0])
        self.sock.sendall(struct.pack("<IIII", 3, n, self.bpi, 0) + x_bytes)
        rep = struct.unpack("<IIII", _recv_all(self.sock, 16))
        raw = _recv_all(self.sock, n * 8)
        res = np.frombuffer(raw, dtype="<u8")
        preds = (res & 0xF).astype(np.uint8)
        return preds, rep[0], rep[1] / 10.0


def demo():
    def load_imgs(p):
        with gzip.open(p, "rb") as f:
            return np.frombuffer(f.read(), np.uint8, offset=16).reshape(-1, 784).astype(np.float32) / 255.0
    def load_lbls(p):
        with gzip.open(p, "rb") as f:
            return np.frombuffer(f.read(), np.uint8, offset=8).astype(np.int64)

    Xtr = load_imgs("/tmp/mnist/train-images-idx3-ubyte.gz")
    ytr = load_lbls("/tmp/mnist/train-labels-idx1-ubyte.gz")
    Xte = load_imgs("/tmp/mnist/t10k-images-idx3-ubyte.gz")[:1000]
    yte = load_lbls("/tmp/mnist/t10k-labels-idx1-ubyte.gz")[:1000]

    accel = EbazAccelerator("192.168.50.100", 5555)
    print(f"Connected to EBAZ4205 FPGA accelerator: ID=0x{accel.id:08X}")
    torch.manual_seed(42)
    model = BFP8MLP(784, 128, 64, 10)
    opt = torch.optim.AdamW(model.parameters(), lr=2.5e-3, weight_decay=1e-4)
    crit = nn.CrossEntropyLoss()
    X_t, y_t = torch.from_numpy(Xtr), torch.from_numpy(ytr)

    for ep in range(1, 6):
        perm = torch.randperm(len(X_t))
        for i in range(0, len(X_t), 256):
            idx = perm[i : i + 256]
            opt.zero_grad(); crit(model(X_t[idx]), y_t[idx]).backward(); opt.step()
        with torch.no_grad():
            pt_acc = (model(torch.from_numpy(Xte)).argmax(1).numpy() == yte).mean()
        load_us, slots, s1, s2 = accel.load_model(model, Xte)
        preds, hw_cyc, hw_us = accel.infer_batch(Xte)
        hw_acc = (preds == yte).mean()
        print(
            f"Epoch {ep}: PyTorch={pt_acc*100:5.2f}% | LIVE EBAZ={hw_acc*100:5.2f}% "
            f"| load={load_us/1000:.2f} ms | 1000-img FPGA={hw_us/1000:.2f} ms ({hw_cyc:,} cyc, {hw_us:.1f} us)"
        )
    accel.close()


if __name__ == "__main__":
    demo()
