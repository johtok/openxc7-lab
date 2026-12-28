import sys
import time
import torch
import torch.nn as nn

def bench_model(name, model, x, device, dtype, warmup=50, iters=300):
    model = model.to(device=device, dtype=dtype).eval()
    x = x.to(device=device, dtype=dtype)
    sync = (lambda: torch.cuda.synchronize()) if device == "cuda" else (lambda: None)
    with torch.no_grad():
        for _ in range(warmup):
            _ = model(x)
        sync()
        t0 = time.perf_counter()
        for _ in range(iters):
            _ = model(x)
        sync()
        t1 = time.perf_counter()
    us = (t1 - t0) * 1e6 / iters
    print(f"{name:28s} {device:4s} {str(dtype).replace('torch.', ''):8s} b={x.shape[0]:2d}  {us:8.2f} us")
    return us

class MLP(nn.Module):
    def __init__(self, dims):
        super().__init__()
        layers = []
        for i in range(len(dims) - 1):
            layers.append(nn.Linear(dims[i], dims[i + 1]))
            if i < len(dims) - 2:
                layers.append(nn.ReLU())
        self.net = nn.Sequential(*layers)
    def forward(self, x):
        return self.net(x)

class SeqLSTM(nn.Module):
    def __init__(self, in_dim=28, hid=32, num_classes=6):
        super().__init__()
        self.lstm = nn.LSTM(in_dim, hid, batch_first=True)
        self.fc = nn.Linear(hid, num_classes)
    def forward(self, x):
        out, _ = self.lstm(x)
        return self.fc(out[:, -1, :])

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "cpu"
    if mode == "cpu":
        torch.set_num_threads(1)
        device = "cpu"
    else:
        device = "cuda"
    print(f"=== Baseline bench on {device} (threads={torch.get_num_threads()}) ===")
    specs = [
        ("digits_mlp (64-32-16-10)", lambda: MLP([64, 32, 16, 10]), (64,)),
        ("uci_har561_mlp (568-128-64-6)", lambda: MLP([568, 128, 64, 6]), (568,)),
        ("uci_har_raw_lstm (28x28,H32)", lambda: SeqLSTM(28, 32, 6), (28, 28)),
    ]
    for name, ctor, shp in specs:
        for dtype in (torch.float32, torch.bfloat16):
            for b in (1, 32):
                x = torch.randn((b,) + shp)
                bench_model(name, ctor(), x, device, dtype)

if __name__ == "__main__":
    main()
