#!/usr/bin/env python3
"""
Metastability MTBF Calculator for Gray-Code Async CDC Synchronizers (2 vs 3 FFs).
Uses standard Xilinx 7-series (-1 speed grade) representative parameters:
  tau = 45 ps, Tw = 25 ps, f_data = 25 MHz async crossing.
"""
from __future__ import annotations
import math


def mtbf_years(f_clk_mhz: float, f_data_mhz: float, stages: int, tau_ps: float = 45.0, tw_ps: float = 25.0) -> float:
    f_clk = f_clk_mhz * 1e6
    f_data = f_data_mhz * 1e6
    t_clk_ps = 1e12 / f_clk
    # Resolution time per extra FF stage ~= t_clk - t_setup - t_clkq (conservative 0.7 * t_clk)
    t_res_ps = (stages - 1) * 0.7 * t_clk_ps
    expo = t_res_ps / tau_ps
    if expo > 700:
        return float("inf")
    sec = math.exp(expo) / (f_clk * f_data * (tw_ps * 1e-12))
    return sec / (365.25 * 86400.0)


def main() -> None:
    print("=== CDC Synchronizer MTBF (Xilinx 7-Series -1 approx, f_data=25 MHz) ===")
    for fclk in (100.0, 160.0, 200.0):
        print(f"  f_clk = {fclk:5.1f} MHz:")
        for st in (1, 2, 3):
            y = mtbf_years(fclk, 25.0, st)
            ys = ">1e200 yrs" if math.isinf(y) else f"{y:.2e} yrs"
            print(f"    {st}-FF sync -> MTBF = {ys}")


if __name__ == "__main__":
    main()
