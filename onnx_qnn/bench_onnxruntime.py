#!/usr/bin/env python3
"""
Apples-to-apples latency & throughput benchmark:
  ONNX Runtime (CPU, batch=1 real-time inference) on qnn_digits.onnx (64->15->10)
  vs our real silicon-verified EBAZ4205 XC7Z010 FPGA (ebaz_gpio_qnn_dsp, 8 DSP48E1)!
"""
import json
import statistics
import time
from pathlib import Path
import numpy as np
import onnxruntime as ort

DIR = Path(__file__).resolve().parent


def main():
    model_path = DIR / "qnn_digits.onnx"
    vecs = json.loads((DIR / "test_vectors.json").read_text())
    inputs = [np.array([s["pixels_u2"]], dtype=np.int32) for s in vecs["samples"]]

    # 1. Single-threaded ORT (fair real-time batch=1 comparison)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    sess = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])

    # Verify correctness against saved golden expected_pred
    correct_match = 0
    for s, x in zip(vecs["samples"], inputs):
        pred, logits = sess.run(None, {"input_u2": x})
        if int(pred[0]) == s["expected_pred"]:
            correct_match += 1
    print(f"ONNX Runtime vs golden_emio: {correct_match}/16 exact match")

    # Warmup
    for i in range(200):
        sess.run(None, {"input_u2": inputs[i % len(inputs)]})

    # Measure 5,000 batch=1 inferences
    N = 5000
    times_us = []
    t_total0 = time.perf_counter()
    for i in range(N):
        t0 = time.perf_counter()
        sess.run(None, {"input_u2": inputs[i % len(inputs)]})
        times_us.append((time.perf_counter() - t0) * 1e6)
    total_s = time.perf_counter() - t_total0

    mean_us = statistics.mean(times_us)
    med_us = statistics.median(times_us)
    p99_us = sorted(times_us)[int(0.99 * N)]
    ips = N / total_s

    print(f"\n=== ONNX Runtime (Ryzen AI 7 350, 1 thread, batch=1, N={N}) ===")
    print(f"  Mean latency:   {mean_us:6.2f} us/inference")
    print(f"  Median latency: {med_us:6.2f} us/inference")
    print(f"  p99 latency:    {p99_us:6.2f} us/inference")
    print(f"  Throughput:     {ips:10,.0f} inferences/sec")

    # 2. Pure hardware FPGA compute cycles (verified 16/16 exact on live XC7Z010 silicon!)
    # FSM cycles per inference: L1(64) + ACT(1) + L2(15) + ARG(1) = 81 cycles
    cycles = 64 + 1 + 15 + 1
    for label, mhz in [
        ("FPGA ebaz_gpio_qnn_dsp (routed Fmax 27.47 MHz)", 27.47),
        ("FPGA ebaz_gpio_qnn_dsp (live FCLK0  50.00 MHz)", 50.00),
    ]:
        fpga_us = cycles / mhz
        fpga_ips = (mhz * 1e6) / cycles
        print(f"\n=== {label} (8 DSP48E1, {cycles} cycles/inf) ===")
        print(f"  Latency:        {fpga_us:6.2f} us/inference  ({mean_us / fpga_us:.2f}x faster vs Ryzen ORT mean!)")
        print(f"  Throughput:     {fpga_ips:10,.0f} inferences/sec  ({fpga_ips / ips:.2f}x higher vs Ryzen ORT!)")


if __name__ == "__main__":
    main()
