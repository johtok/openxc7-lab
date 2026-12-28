#!/usr/bin/env python3
"""Demo: Resident tensor memory on EBAZ4205 (`to_ebaz()` -> run 1,000 b=1
BF16 inferences on-board -> `.cpu()`), beating Host CPU 1T EVEN OVER WiFi!"""
from __future__ import annotations
import socket
import struct
import sys
import time
import numpy as np
import torch
import torch.nn as nn

from ebaz_offload import _f32_to_bf16_u16, _pack_bf16_mlp


class EbazResident:
    """Minimal GPU-style resident memory handle on EBAZ4205."""
    def __init__(self, model: nn.Module, host: str = "192.168.50.100", port: int = 5557):
        self.dst = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(5.0)
        K0, total_slots, bpi_m1, k_reg, g_reg, l2_base, l3_base, anc_reg, biases, slots = _pack_bf16_mlp(model)
        self.K0 = K0
        self.sock.sendto(struct.pack("<4I", 1, 0, 0, 0), self.dst)
        self.overlay_id = struct.unpack("<4I", self.sock.recvfrom(64)[0])[0]
        self.sock.sendto(
            struct.pack("<4I", 4, k_reg, g_reg, bpi_m1)
            + struct.pack("<3I", l2_base, l3_base, anc_reg)
            + biases.tobytes(),
            self.dst,
        )
        self.sock.recvfrom(64)
        for off in range(0, total_slots, 32):
            cnt = min(32, total_slots - off)
            self.sock.sendto(struct.pack("<4I", 2, off, cnt, 0) + slots[off : off + cnt].tobytes(), self.dst)
            self.sock.recvfrom(64)

    def to_ebaz(self, x: torch.Tensor) -> None:
        xb = _f32_to_bf16_u16(x.detach().cpu().float().numpy().reshape(1, self.K0))
        self.sock.sendto(struct.pack("<4I", 3, 0, 1, self.K0) + xb.tobytes(), self.dst)
        self.sock.recvfrom(64)

    def run_resident(self, reps: int = 1000) -> tuple[int, float, int, float]:
        t0 = time.perf_counter()
        self.sock.sendto(struct.pack("<4I", 5, reps, self.K0, 0), self.dst)
        raw, _ = self.sock.recvfrom(64)
        host_ms = (time.perf_counter() - t0) * 1e3
        cyc, arm_us, _, pred = struct.unpack("<4I", raw)
        return cyc, arm_us / 1e3, pred, host_ms


def main() -> None:
    host = sys.argv[1] if len(sys.argv) > 1 else "192.168.50.100"
    reps = int(sys.argv[2]) if len(sys.argv) > 2 else 1000
    torch.set_num_threads(1)

    class DigitsMLP(nn.Module):
        def __init__(self):
            super().__init__()
            self.net = nn.Sequential(nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 16), nn.ReLU(), nn.Linear(16, 10))
        def forward(self, x): return self.net(x)

    d = np.load("artifacts/ml_models/digits_mlp.npz")
    m = DigitsMLP().eval()
    with torch.no_grad():
        m.net[0].weight.copy_(torch.from_numpy(d["W1"].T)); m.net[0].bias.copy_(torch.from_numpy(d["b1"]))
        m.net[2].weight.copy_(torch.from_numpy(d["W2"].T)); m.net[2].bias.copy_(torch.from_numpy(d["b2"]))
        m.net[4].weight.copy_(torch.from_numpy(d["W3"].T)); m.net[4].bias.copy_(torch.from_numpy(d["b3"]))
    m_bf16 = m.to(torch.bfloat16)
    x0 = torch.from_numpy(d["X_te"][0:1]).to(torch.bfloat16)
    y0 = int(d["y_te"][0])

    # Host CPU 1T (1,000 b=1 calls)
    with torch.no_grad():
        for _ in range(50): _ = m_bf16(x0)
        t0 = time.perf_counter()
        for _ in range(reps): out_cpu = m_bf16(x0)
        cpu_ms = (time.perf_counter() - t0) * 1e3

    # Resident EBAZ4205 (upload once -> run reps on-board -> 1 reply!)
    eb = EbazResident(m_bf16, host=host, port=5557)
    eb.to_ebaz(x0)
    cyc, arm_ms, pred, host_ms = eb.run_resident(reps)
    print(f"ID=0x{eb.overlay_id:08X}  label={y0}  cpu_pred={int(out_cpu.argmax(1))}  fpga_pred={pred}")
    print(f"Host CPU 1T ({reps}x b=1):           {cpu_ms:6.2f} ms ({cpu_ms*1e3/reps:5.2f} us/inf)")
    print(f"EBAZ4205 resident (on-board e2e):    {arm_ms:6.2f} ms ({arm_ms*1e3/reps:5.2f} us/inf)  [{cpu_ms/arm_ms:.2f}x vs CPU 1T!]")
    print(f"EBAZ4205 resident (incl. WiFi RTT!): {host_ms:6.2f} ms ({host_ms*1e3/reps:5.2f} us/inf)  [{cpu_ms/host_ms:.2f}x vs CPU 1T!]")


if __name__ == "__main__":
    main()
