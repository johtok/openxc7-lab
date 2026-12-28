#!/usr/bin/env python3
"""Benchmark exact same Digits MLP (64->32->16->10) on AMD BC-250 ROCm (PyTorch)."""
import time
import numpy as np
import torch

data = np.load("/tmp/digits_mlp.npz")
X_te = torch.from_numpy(data["X_te"]).to("cuda")
y_te = torch.from_numpy(data["y_te"]).to("cuda")
W1 = torch.from_numpy(data["W1"]).to("cuda")
b1 = torch.from_numpy(data["b1"]).to("cuda")
W2 = torch.from_numpy(data["W2"]).to("cuda")
b2 = torch.from_numpy(data["b2"]).to("cuda")
W3 = torch.from_numpy(data["W3"]).to("cuda")
b3 = torch.from_numpy(data["b3"]).to("cuda")

# Warmup
for _ in range(50):
    h1 = torch.relu(X_te @ W1 + b1)
    h2 = torch.relu(h1 @ W2 + b2)
    out = h2 @ W3 + b3
torch.cuda.synchronize()

# 1. Batch=360 throughput benchmark (FP32)
N_ITERS = 2000
t0 = time.perf_counter()
for _ in range(N_ITERS):
    h1 = torch.relu(X_te @ W1 + b1)
    h2 = torch.relu(h1 @ W2 + b2)
    out = h2 @ W3 + b3
torch.cuda.synchronize()
dt = time.perf_counter() - t0
acc = float((out.argmax(dim=1) == y_te).float().mean().item()) * 100.0
ips = (N_ITERS * len(X_te)) / dt
print(f"BC-250 ROCm ({torch.cuda.get_device_name(0)}) FP32 batch=360:")
print(f"  acc={acc:.2f}%  total={dt*1e3:.2f} ms ({N_ITERS} iters)  {ips:,.0f} img/s  ({dt/N_ITERS*1e6:.2f} us/batch)")

# 2. Batch=1 latency benchmark (like streaming 1 image at a time on edge!)
x1 = X_te[:1]
for _ in range(50):
    _ = torch.relu(torch.relu(x1 @ W1 + b1) @ W2 + b2) @ W3 + b3
torch.cuda.synchronize()
N1 = 1000
t0 = time.perf_counter()
for _ in range(N1):
    _ = torch.relu(torch.relu(x1 @ W1 + b1) @ W2 + b2) @ W3 + b3
torch.cuda.synchronize()
dt1 = time.perf_counter() - t0
print(f"BC-250 ROCm FP32 batch=1:")
print(f"  {N1/dt1:,.0f} img/s  ({dt1/N1*1e6:.2f} us/img)")
print(f"  MACs/img = {64*32 + 32*16 + 16*10}  OPs/img = {2*(64*32 + 32*16 + 16*10)}")
# 3. Peak GEMM throughput (large 2048x2048 FP32 & BF16 for fair ceiling comparison)
for dtype, name in [(torch.float32, "FP32"), (torch.bfloat16, "BF16")]:
    A = torch.randn(2048, 2048, device="cuda", dtype=dtype)
    B = torch.randn(2048, 2048, device="cuda", dtype=dtype)
    for _ in range(10):
        C = A @ B
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for _ in range(50):
        C = A @ B
    torch.cuda.synchronize()
    d = time.perf_counter() - t0
    tflops = (50 * 2 * (2048 ** 3)) / d / 1e12
    print(f"BC-250 ROCm 2048x2048 GEMM {name}: {tflops:.3f} TOP/s ({d/50*1e3:.3f} ms/gemm)")
