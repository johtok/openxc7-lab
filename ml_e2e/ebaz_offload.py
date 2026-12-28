#!/usr/bin/env python3
"""Real end-to-end torch.compile backend for EBAZ4205 Native BF16 overlays
(0xEBA200C6 digits 64->32->16->10 & 0xEBA200C9 full MNIST 784->64->32->10).

When host=... is passed, connects to ebaz_bf16_server over TCP, uploads the
model's BF16 weights once at compile time, and executes real FPGA HP0/HP1 DMA
inference on every call (with clean CPU fallback if unreachable/unsupported).
"""
from __future__ import annotations
import socket
import struct
from typing import Callable
import numpy as np
import torch
import torch.nn as nn


def _f32_to_bf16_u16(x: np.ndarray) -> np.ndarray:
    u32 = x.astype(np.float32).view(np.uint32)
    lsb = (u32 >> 16) & 1
    return ((u32 + 0x7FFF + lsb) >> 16).astype(np.uint16)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("short read from ebaz_bf16_server")
        buf.extend(chunk)
    return bytes(buf)


def _pack_bf16_mlp(mod_or_gm):
    """Extract (W1,b1,W2,b2,W3,b3) from a 3-layer Module/GraphModule and pack for 0xEBA200C6/C9."""
    ps = list(mod_or_gm.parameters())
    if len(ps) < 6:
        return None
    w1, b1, w2, b2, w3, b3 = [p.detach().cpu().float().numpy() for p in ps[:6]]
    if w1.ndim != 2 or w2.ndim != 2 or w3.ndim != 2:
        return None
    W1, W2, W3 = w1.T, w2.T, w3.T
    K0, H1 = W1.shape
    H2 = W2.shape[1]
    if (K0, H1, H2, W3.shape[1]) not in ((64, 32, 16, 10), (784, 64, 32, 10)):
        return None
    bW1, bW2, bW3 = _f32_to_bf16_u16(W1), _f32_to_bf16_u16(W2), _f32_to_bf16_u16(W3)
    e_anc0 = e_anc1 = e_anc2 = 127

    def enc_b(b, anc):
        return np.clip(np.rint(b * (2.0 ** (20 - anc))), -2**30, 2**30 - 1).astype(np.int32)

    biases = np.zeros(112, dtype=np.int32)
    biases[:H1] = enc_b(b1, e_anc0)
    biases[64 : 64 + H2] = enc_b(b2, e_anc1)
    biases[96:106] = enc_b(b3, e_anc2)

    g0, g1 = H1 // 16, H2 // 16
    l2_base = g0 * K0
    l3_base = l2_base + g1 * H1
    total_slots = l3_base + H2
    slots = np.zeros((total_slots, 16), dtype=np.uint16)
    for g in range(g0):
        for k in range(K0):
            slots[g * K0 + k, :] = bW1[k, g * 16 : (g + 1) * 16]
    for g in range(g1):
        for k in range(H1):
            slots[l2_base + g * H1 + k, :] = bW2[k, g * 16 : (g + 1) * 16]
    for k in range(H2):
        slots[l3_base + k, :10] = bW3[k, :10]

    k_reg = ((H2 - 1) << 20) | ((H1 - 1) << 10) | (K0 - 1)
    g_reg = ((g1 - 1) << 8) | (g0 - 1)
    anc_reg = (e_anc2 << 16) | (e_anc1 << 8) | e_anc0
    return K0, total_slots, (K0 // 4) - 1, k_reg, g_reg, l2_base, l3_base, anc_reg, biases, slots


class _EbazBF16Client:
    def __init__(self, host: str, port: int, packed):
        self.K0 = packed[0]
        self.sock = socket.create_connection((host, port), timeout=5.0)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.sendall(struct.pack("<4I", 1, 0, 0, 0))
        self.overlay_id = struct.unpack("<4I", _recv_exact(self.sock, 16))[0]
        _, total_slots, bpi_m1, k_reg, g_reg, l2_base, l3_base, anc_reg, biases, slots = packed
        self.sock.sendall(struct.pack("<4I", 2, total_slots, bpi_m1, 0))
        self.sock.sendall(struct.pack("<5I", k_reg, g_reg, l2_base, l3_base, anc_reg))
        self.sock.sendall(biases.tobytes())
        self.sock.sendall(slots.tobytes())
        _recv_exact(self.sock, 16)
        self.last_cyc = 0

    def infer_preds(self, x: torch.Tensor) -> torch.Tensor:
        xb = _f32_to_bf16_u16(x.detach().cpu().float().numpy().reshape(-1, self.K0))
        n = xb.shape[0]
        # Single coalesced send() avoids Nagle / delayed-ACK extra RTT!
        self.sock.sendall(struct.pack("<4I", 3, n, self.K0, 0) + xb.tobytes())
        raw = _recv_exact(self.sock, 16 + n)
        cyc, st, n_rep, _ = struct.unpack_from("<4I", raw, 0)
        self.last_cyc = cyc
        preds = np.frombuffer(raw, dtype=np.uint8, offset=16, count=n_rep).copy()
        return torch.from_numpy(preds.astype(np.int64))


def _signature(gm: torch.fx.GraphModule) -> dict:
    linear_shapes = []
    conv_shapes = []
    has_lstm = has_gru = False
    for node in gm.graph.nodes:
        if node.op == "call_function" and node.target in (torch._C._nn.linear, torch.nn.functional.linear):
            val = node.args[1].meta.get("example_value")
            if val is not None and len(val.shape) == 2:
                linear_shapes.append((int(val.shape[1]), int(val.shape[0])))
        elif node.op == "call_module":
            mod = gm.get_submodule(node.target)
            if isinstance(mod, nn.Linear):
                linear_shapes.append((mod.in_features, mod.out_features))
            elif isinstance(mod, nn.Conv2d):
                conv_shapes.append((mod.in_channels, mod.out_channels, mod.kernel_size, mod.stride))
            elif isinstance(mod, nn.LSTM):
                has_lstm = True
            elif isinstance(mod, nn.GRU):
                has_gru = True
    if not linear_shapes:
        for _, p in gm.named_parameters():
            if p.ndim == 2:
                linear_shapes.append((int(p.shape[1]), int(p.shape[0])))
    return {"linears": linear_shapes, "convs": conv_shapes, "has_lstm": has_lstm, "has_gru": has_gru}


def match_overlay(gm: torch.fx.GraphModule, example_inputs: list[torch.Tensor]) -> str | None:
    sig = _signature(gm)
    if not example_inputs:
        return None
    dtype = example_inputs[0].dtype
    ls = sig["linears"]
    if ls == [(784, 64), (64, 32), (32, 10)] and dtype == torch.bfloat16:
        return "0xEBA200C9"
    if ls == [(784, 32), (32, 16), (16, 10)] and dtype == torch.float32:
        return "0xEBA200CA"
    if ls == [(784, 128), (128, 64), (64, 10)]:
        return "0xEBA200C1"
    if ls == [(64, 32), (32, 16), (16, 10)] and dtype == torch.bfloat16:
        return "0xEBA200C6"
    if ls == [(64, 32), (32, 16), (16, 10)] and dtype == torch.float32:
        return "0xEBA200C7"
    if len(sig["convs"]) == 2:
        return "0xEBA200CC" if sig["convs"][0][0] == 3 else "0xEBA200C2"
    if sig["has_lstm"]:
        return "0xEBA200C3"
    if sig["has_gru"]:
        return "0xEBA200C4"
    return None


_CLIENT_CACHE: dict[tuple[str, int, int], _EbazBF16Client] = {}


def make_ebaz_backend(
    host: str | None = None,
    port: int = 5556,
    model: nn.Module | None = None,
    verbose: bool = True,
    log: list[str] | None = None,
) -> Callable:
    """Return a torch.compile(model, backend=...) callable.

    If host is provided and reachable for a BF16 overlay (0xEBA200C6/C9), returns
    a real FPGA-executing callable that outputs a 10-class one-hot logits tensor
    matching the FPGA hardware argmax (preserving exact PyTorch API shape!).
    """
    def backend(gm: torch.fx.GraphModule, example_inputs: list[torch.Tensor]):
        oid = match_overlay(gm, example_inputs)
        if log is not None:
            log.append(oid or "cpu_fallback")
        if host and oid in ("0xEBA200C6", "0xEBA200C9"):
            packed = _pack_bf16_mlp(model if model is not None else gm)
            if packed is not None:
                try:
                    key = (host, port, id(model if model is not None else gm))
                    cli = _CLIENT_CACHE.get(key)
                    if cli is None:
                        cli = _EbazBF16Client(host, port, packed)
                        _CLIENT_CACHE[key] = cli
                        if verbose:
                            print(f"[ebaz_offload] LIVE FPGA OFFLOAD -> {host}:{port} (ID=0x{cli.overlay_id:08X})")

                    def fpga_forward(*args: torch.Tensor) -> tuple[torch.Tensor]:
                        x = next(a for a in args if isinstance(a, torch.Tensor) and a.ndim == 2 and a.shape[1] == cli.K0 and not isinstance(a, nn.Parameter))
                        preds = cli.infer_preds(x)
                        out = torch.full((preds.shape[0], 10), -1.0, dtype=x.dtype)
                        out.scatter_(1, preds.unsqueeze(1), 1.0)
                        return (out,)

                    fpga_forward.ebaz_client = cli  # type: ignore[attr-defined]
                    return fpga_forward
                except Exception as exc:
                    if verbose:
                        print(f"[ebaz_offload] FPGA unavailable ({exc}) -> CPU fallback")
        if verbose:
            print(f"[ebaz_offload] matched {oid} (CPU fallback)" if oid else "[ebaz_offload] no match -> CPU fallback")
        return gm.forward
    return backend


if __name__ == "__main__":
    import sys
    host = sys.argv[1] if len(sys.argv) > 1 else None

    class MNISTBF16(nn.Module):
        def __init__(self):
            super().__init__()
            self.net = nn.Sequential(
                nn.Linear(784, 64), nn.ReLU(),
                nn.Linear(64, 32), nn.ReLU(),
                nn.Linear(32, 10),
            )
        def forward(self, x):
            return self.net(x)

    d = np.load("artifacts/ml_models/mnist_bf16_64_32.npz")
    m = MNISTBF16().eval()
    with torch.no_grad():
        m.net[0].weight.copy_(torch.from_numpy(d["W1"]))
        m.net[0].bias.copy_(torch.from_numpy(d["b1"]))
        m.net[2].weight.copy_(torch.from_numpy(d["W2"]))
        m.net[2].bias.copy_(torch.from_numpy(d["b2"]))
        m.net[4].weight.copy_(torch.from_numpy(d["W3"]))
        m.net[4].bias.copy_(torch.from_numpy(d["b3"]))
    m_bf16 = m.to(torch.bfloat16)
    x_te = torch.from_numpy(d["X_te"][:160]).to(torch.bfloat16)
    y_te = d["y_te"][:160]

    log: list[str] = []
    cm = torch.compile(m_bf16, backend=make_ebaz_backend(host=host, port=5556, model=m_bf16, verbose=True, log=log))
    preds = []
    with torch.no_grad():
        for i in range(0, len(x_te), 16):
            logits = cm(x_te[i : i + 16])
            preds.append(logits.argmax(1).numpy())
    preds = np.concatenate(preds)
    acc = float((preds == y_te).mean())
    print(f"Live torch.compile accuracy on {len(y_te)} MNIST images: {100*acc:.2f}% (log={log})")
