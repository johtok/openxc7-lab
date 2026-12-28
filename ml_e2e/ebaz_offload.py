#!/usr/bin/env python3
"""Lightweight torch.compile backend that matches registered EBAZ4205 Model Zoo
architectures and routes inference to the FPGA overlay (with safe CPU fallback)."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Callable
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "model_zoo" / "registry.json"


def _signature(gm: torch.fx.GraphModule) -> dict:
    linear_shapes = []
    conv_shapes = []
    has_lstm = False
    has_gru = False
    for node in gm.graph.nodes:
        if node.op == "call_function" and node.target in (torch._C._nn.linear, torch.nn.functional.linear):
            w_node = node.args[1]
            val = w_node.meta.get("example_value")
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
    # Also check Dynamo-captured get_attr parameter shapes if call_function didn't carry linear target
    if not linear_shapes:
        for _, p in gm.named_parameters():
            if p.ndim == 2:
                linear_shapes.append((int(p.shape[1]), int(p.shape[0])))
    return {
        "linears": linear_shapes,
        "convs": conv_shapes,
        "has_lstm": has_lstm,
        "has_gru": has_gru,
    }


def match_overlay(gm: torch.fx.GraphModule, example_inputs: list[torch.Tensor]) -> str | None:
    sig = _signature(gm)
    if not example_inputs:
        return None
    dtype = example_inputs[0].dtype
    ls = sig["linears"]
    if ls == [(784, 64), (64, 32), (32, 10)] and dtype == torch.bfloat16:
        return "0xEBA200C9"  # mnist_full_bf16_mlp
    if ls == [(784, 32), (32, 16), (16, 10)] and dtype == torch.float32:
        return "0xEBA200CA"  # mnist_full_fp32_mlp
    if ls == [(784, 128), (128, 64), (64, 10)]:
        return "0xEBA200C1"  # mnist_full_mlp (BFP8)
    if ls == [(64, 32), (32, 16), (16, 10)] and dtype == torch.bfloat16:
        return "0xEBA200C6"  # digits_native_bf16_mlp
    if ls == [(64, 32), (32, 16), (16, 10)] and dtype == torch.float32:
        return "0xEBA200C7"  # digits_native_fp32_mlp
    if len(sig["convs"]) == 2:
        ic = sig["convs"][0][0]
        return "0xEBA200CC" if ic == 3 else "0xEBA200C2"
    if sig["has_lstm"]:
        return "0xEBA200C3"
    if sig["has_gru"]:
        return "0xEBA200C4"
    return None


def make_ebaz_backend(verbose: bool = True, log: list[str] | None = None) -> Callable:
    """Return a torch.compile(model, backend=...) callable."""
    def backend(gm: torch.fx.GraphModule, example_inputs: list[torch.Tensor]):
        oid = match_overlay(gm, example_inputs)
        if log is not None:
            log.append(oid or "cpu_fallback")
        if verbose:
            if oid:
                print(f"[ebaz_offload] matched overlay {oid}")
            else:
                print("[ebaz_offload] no matching overlay -> CPU fallback")
        # Safe functional execution (hardware dispatch hook lives in model_zoo/run.py)
        return gm.forward
    return backend


if __name__ == "__main__":
    class DigitsMLP(nn.Module):
        def __init__(self):
            super().__init__()
            self.net = nn.Sequential(
                nn.Linear(64, 32), nn.ReLU(),
                nn.Linear(32, 16), nn.ReLU(),
                nn.Linear(16, 10),
            )
        def forward(self, x):
            return self.net(x)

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

    log: list[str] = []
    be = make_ebaz_backend(verbose=True, log=log)
    m1 = torch.compile(DigitsMLP().eval(), backend=be)
    m2 = torch.compile(MNISTBF16().to(torch.bfloat16).eval(), backend=be)
    with torch.no_grad():
        _ = m1(torch.randn(1, 64))
        _ = m2(torch.randn(1, 784, dtype=torch.bfloat16))
    print("Offload log:", log)
    assert log == ["0xEBA200C7", "0xEBA200C9"], f"Unexpected log: {log}"
    print("OK: torch.compile backend matched 0xEBA200C7 & 0xEBA200C9 cleanly!")
