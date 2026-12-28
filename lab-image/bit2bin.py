#!/usr/bin/env python3
"""Convert a Xilinx .bit file to raw bitstream payload (.bin) for zynq-fpga."""

from __future__ import annotations

import argparse
from pathlib import Path
import struct


def extract_bit_payload(data: bytes) -> bytes:
    """Parse standard Xilinx .bit TLV header and return section 'e' payload."""
    if len(data) < 13:
        raise ValueError("File too short to be a Xilinx .bit")
    pos = 0
    hdr_len = struct.unpack_from(">H", data, pos)[0]
    pos += 2 + hdr_len
    key_len = struct.unpack_from(">H", data, pos)[0]
    pos += 2
    if key_len != 1 or data[pos:pos + 1] != b"a":
        raise ValueError("Unexpected .bit header format (missing section 'a')")
    while pos < len(data):
        sec = data[pos:pos + 1]
        pos += 1
        if sec in (b"a", b"b", b"c", b"d"):
            ln = struct.unpack_from(">H", data, pos)[0]
            pos += 2 + ln
        elif sec == b"e":
            ln = struct.unpack_from(">I", data, pos)[0]
            pos += 4
            payload = data[pos:pos + ln]
            if len(payload) != ln:
                raise ValueError("Truncated section 'e' payload")
            return payload
        else:
            raise ValueError(f"Unknown .bit section key: {sec!r} at {pos - 1}")
    raise ValueError("No section 'e' payload found in .bit")


def swap32(data: bytes) -> bytes:
    if len(data) % 4 != 0:
        raise ValueError(f"Payload length {len(data)} is not a multiple of 4")
    words = struct.unpack(f">{len(data) // 4}I", data)
    return struct.pack(f"<{len(data) // 4}I", *words)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_bit", type=Path)
    ap.add_argument("output_bin", type=Path)
    ap.add_argument("--swap32", action="store_true", help="Word-swap 32-bit words (big->little endian)")
    args = ap.parse_args()

    payload = extract_bit_payload(args.input_bit.read_bytes())
    out = swap32(payload) if args.swap32 else payload
    args.output_bin.write_bytes(out)
    print(f"Wrote {len(out)} bytes -> {args.output_bin} (swap32={args.swap32})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
