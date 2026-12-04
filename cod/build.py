#!/usr/bin/env python3
"""Assemble the absolute-address patch and emit a SHA-pinned m28u_fw spec."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from curve import assembly_table, load_curve

BASE_SHA256 = "1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0"
PATCH_RANGES = (
    (0, 0xE1FA, 0xE1FD, "Redirect main-loop timer call to the trampoline"),
    (0, 0xFE38, 0x10000, "Run stock timer first, then dispatch continuous Smart OD"),
    (0x14, 0xBFDE, 0xDE00, "Guard, latch, and update the Smart OD gain"),
    (0x14, 0xDE00, 0xE000, "Versioned interpolation nodes and their hysteresis thresholds"),
)


def read_ihx(path):
    memory = {}
    for line in path.read_text().splitlines():
        if not line:
            continue
        if not line.startswith(":"):
            raise ValueError(f"invalid Intel HEX record {line}")
        record = bytes.fromhex(line[1:])
        size, address, kind = record[0], int.from_bytes(record[1:3], "big"), record[3]
        if len(record) != size + 5 or sum(record) & 0xff:
            raise ValueError(f"invalid Intel HEX checksum or length {line}")
        if kind == 1:
            return memory
        if kind != 0:
            raise ValueError(f"expected a 16-bit code image, got record type {kind}")
        for offset, value in enumerate(record[4:-1], address):
            if offset in memory:
                raise ValueError(f"overlapping Intel HEX at {offset:04x}")
            memory[offset] = value
    raise ValueError("Intel HEX missing EOF")


def intel_hex(memory):
    def record(address, kind, data):
        raw = bytes([len(data)]) + address.to_bytes(2, "big") + bytes([kind]) + data
        return ":" + (raw + bytes([-sum(raw) & 0xff])).hex().upper()

    lines = []
    addresses = sorted(memory)
    position = 0
    while position < len(addresses):
        start = addresses[position]
        data = bytearray()
        while (position < len(addresses) and addresses[position] == start + len(data)
               and len(data) < 16):
            data.append(memory[addresses[position]])
            position += 1
        lines.append(record(start, 0, data))
    return "\n".join(lines + [record(0, 1, b""), ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("spec", type=Path)
    args = parser.parse_args()
    stock = args.stock.read_bytes()
    if hashlib.sha256(stock).hexdigest() != BASE_SHA256:
        raise SystemExit("stock image SHA-256 mismatch")
    args.build_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("cod_f11.asm"), args.build_dir / "cod_f11.asm")
    (args.build_dir / "curve.inc").write_text(assembly_table(load_curve()))

    for command in (
        ["sdcc-sdas8051", "-los", "cod_f11.asm"],
        ["sdcc-sdld", "-i", "-u", "cod_f11", "cod_f11.rel"],
    ):
        subprocess.run(command, cwd=args.build_dir, check=True)

    memory = read_ihx(args.build_dir / "cod_f11.ihx")
    patches = []
    for bank, first, limit, reason in PATCH_RANGES:
        end = first
        while end in memory and end < limit:
            end += 1
        replacement = bytes(memory.pop(address) for address in range(first, end))
        offset = bank * 0x10000 + first
        expected = stock[offset:offset + len(replacement)]
        if not replacement or expected != (b"\x12\x0f\xad" if first == 0xE1FA
                                           else b"\xff" * len(replacement)):
            raise SystemExit(f"unexpected input bytes or missing payload at {bank:02X}:{first:04X}")
        patches.append(dict(bank=bank, addr=first, expect=expected.hex(" "),
                            new=replacement.hex(" "), why=reason))
        print(f"{bank:02X}:{first:04X}  {len(replacement):3d} B  {reason}")
    if memory:
        raise SystemExit(f"assembled bytes outside declared patch regions at {min(memory):04X}")
    args.spec.write_text(json.dumps({"base_sha256": BASE_SHA256, "patches": patches},
                                    indent=2) + "\n")

    # Read linked instruction addresses for the simulator's interleaving tests.
    names = ("capture_locked", "validate_sample", "commit_locked", "commit_done", "pop_write", "gain_write")
    listing = (args.build_dir / "cod_f11.rst").read_text()
    labels = {}
    for name in names:
        match = re.search(rf"^\s*([0-9A-Fa-f]{{4,6}})\s+\d+\s+{name}:\s*$",
                          listing, re.MULTILINE)
        if not match:
            raise SystemExit(f"linked listing missing {name}")
        labels[name] = int(match[1], 16)
    (args.build_dir / "labels.json").write_text(json.dumps(labels, indent=2) + "\n")
    print(f"Spec written to {args.spec}")


if __name__ == "__main__":
    main()
