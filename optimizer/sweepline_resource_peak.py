#!/usr/bin/env python3
"""
Sweep-Line O(N log N) Peak Concurrent Resource Analyzer for Streaming ML Schedules.
Computes exact peak simultaneous DSP48E1 demand and checks against XC7Z010's 80-DSP cap!
"""
from __future__ import annotations


def main() -> None:
    # (layer, start_cyc, end_cyc, dsp_used)
    intervals = [
        ("conv1_stem",     0,  40, 16),
        ("conv2_dw",      20,  65,  9),
        ("conv2_pw",      35,  80, 24),
        ("attn_qkt",      50,  95, 32),
        ("ffn_fc1",       75, 110, 40),
        ("ffn_fc2",      100, 130, 16),
        ("goertzel_trig",  0,  30,  1),
    ]
    events = []
    for _, s, e, d in intervals:
        events.append((s, +d))
        events.append((e, -d))
    events.sort(key=lambda x: (x[0], x[1]))

    cur = peak = peak_t = 0
    for t, delta in events:
        cur += delta
        if cur > peak:
            peak, peak_t = cur, t
    print("=== Sweep-Line Peak Concurrent DSP48E1 Analysis (XC7Z010 budget = 80) ===")
    print(f"  Sum of all layers : {sum(d for _,_,_,d in intervals)} DSPs (naive non-shared)")
    print(f"  Peak concurrent   : {peak} DSPs at cycle t={peak_t}  ({'FITS!' if peak <= 80 else 'EXCEEDS 80 DSP CAP -> serialize/pack!'})")


if __name__ == "__main__":
    main()
