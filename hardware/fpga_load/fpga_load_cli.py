#!/usr/bin/env python3
"""Load a raw Zynq bitstream (.bin) via /dev/fpga_load on the EBAZ4205."""

from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import time

# _IO('F', 1) on Linux armv7l
FPGA_LOAD_COMMIT = (ord("F") << 8) | 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bin_path", type=Path)
    ap.add_argument("--dev", default="/dev/fpga_load")
    args = ap.parse_args()

    data = args.bin_path.read_bytes()
    t0 = time.monotonic()
    fd = os.open(args.dev, os.O_WRONLY)
    try:
        mv = memoryview(data)
        sent = 0
        while sent < len(data):
            n = os.write(fd, mv[sent:])
            if n <= 0:
                raise OSError("short write to /dev/fpga_load")
            sent += n
        fcntl.ioctl(fd, FPGA_LOAD_COMMIT)
    finally:
        os.close(fd)
    dt_ms = (time.monotonic() - t0) * 1000.0
    print(f"loaded {len(data)} bytes in {dt_ms:.1f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
