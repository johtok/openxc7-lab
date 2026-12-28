#!/usr/bin/env python3
"""
Audio mu-law Companding (mu=255): 16-bit PCM -> 8-bit before ml_kws_conv1d.
Demonstrates huge SNR gain on quiet speech frames vs uniform 8-bit PCM!
"""
from __future__ import annotations
import numpy as np


def mulaw_enc_dec(x: np.ndarray, mu: float = 255.0) -> np.ndarray:
    xc = np.clip(x, -1.0, 1.0)
    y = np.sign(xc) * np.log1p(mu * np.abs(xc)) / np.log1p(mu)
    yq = np.round((y + 1.0) * 127.5) / 127.5 - 1.0
    return np.sign(yq) * ((1.0 + mu) ** np.abs(yq) - 1.0) / mu


def snr_db(ref: np.ndarray, got: np.ndarray) -> float:
    return float(10.0 * np.log10(np.sum(ref ** 2) / max(1e-18, np.sum((ref - got) ** 2))))


def main() -> None:
    rng = np.random.default_rng(85)
    # Realistic quiet-speech + loud-peak KWS audio frame
    quiet = rng.normal(0.0, 0.015, size=3000)
    loud = rng.normal(0.0, 0.6, size=1000)
    x = np.clip(np.concatenate([quiet, loud]), -1.0, 1.0)
    y_lin8 = np.round(x * 127.0) / 127.0
    y_mu8 = mulaw_enc_dec(x, 255.0)
    print("=== Audio mu-law Companding (16-bit -> 8-bit, mu=255) for ml_kws_conv1d ===")
    print(f"  Quiet speech SNR : linear 8b={snr_db(quiet, y_lin8[:3000]):5.2f} dB  |  mu-law 8b={snr_db(quiet, y_mu8[:3000]):5.2f} dB  (+{snr_db(quiet, y_mu8[:3000]) - snr_db(quiet, y_lin8[:3000]):.1f} dB!)")
    print(f"  Full frame SNR   : linear 8b={snr_db(x, y_lin8):5.2f} dB  |  mu-law 8b={snr_db(x, y_mu8):5.2f} dB")


if __name__ == "__main__":
    main()
