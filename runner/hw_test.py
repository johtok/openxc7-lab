#!/usr/bin/env python3
"""Minimal userspace client for the OpenXC7 Lab 0x00-0x24 AXI3 GP0 register map.

Runs ON the EBAZ4205 as root using /dev/mem (CONFIG_STRICT_DEVMEM is off on the
stock 5.1.5 kernel). Base address defaults to Zynq M_AXI_GP0 (0x4000_0000).
"""

from __future__ import annotations

import argparse
import mmap
import os
import struct
import time

BASE_ADDR = int(os.environ.get("EBAZ_GP0_BASE", "0x40000000"), 16)
MAP_SIZE = 4096

REG_DESIGN_ID = 0x00
REG_VERSION   = 0x04
REG_CONTROL   = 0x08
REG_STATUS    = 0x0C
REG_CYC_LO    = 0x10
REG_CYC_HI    = 0x14
REG_SEED      = 0x18
REG_ERR_CNT   = 0x1C
REG_CHECKSUM  = 0x20
REG_ITEMS     = 0x24


class RegMap:
    def __init__(self, base: int = BASE_ADDR) -> None:
        self.fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        self.mm = mmap.mmap(self.fd, MAP_SIZE, offset=base)

    def close(self) -> None:
        self.mm.close()
        os.close(self.fd)

    def rd(self, off: int) -> int:
        return struct.unpack_from("<I", self.mm, off)[0]

    def wr(self, off: int, val: int) -> None:
        struct.pack_into("<I", self.mm, off, val & 0xFFFFFFFF)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=lambda s: int(s, 0), default=0xACE1BEEF)
    ap.add_argument("--items", type=int, default=1024)
    ap.add_argument("--timeout-s", type=float, default=2.0)
    args = ap.parse_args()

    regs = RegMap()
    try:
        design_id = regs.rd(REG_DESIGN_ID)
        version = regs.rd(REG_VERSION)
        print(f"design_id=0x{design_id:08x} version=0x{version:08x}")

        regs.wr(REG_CONTROL, 0x2)  # soft reset
        regs.wr(REG_SEED, args.seed)
        regs.wr(REG_ITEMS, args.items)
        t0 = time.monotonic()
        regs.wr(REG_CONTROL, 0x1)  # start

        while True:
            status = regs.rd(REG_STATUS)
            if status & 0x2:  # done
                break
            if time.monotonic() - t0 > args.timeout_s:
                raise SystemExit(f"TIMEOUT waiting for done (status=0x{status:08x})")
        dt_ms = (time.monotonic() - t0) * 1000.0

        cycles = regs.rd(REG_CYC_LO) | (regs.rd(REG_CYC_HI) << 32)
        err_cnt = regs.rd(REG_ERR_CNT)
        checksum = regs.rd(REG_CHECKSUM)
        print(f"status=0x{status:08x} cycles={cycles} errors={err_cnt} checksum=0x{checksum:08x} wall_ms={dt_ms:.3f}")
        return 0 if err_cnt == 0 else 1
    finally:
        regs.close()


if __name__ == "__main__":
    raise SystemExit(main())
