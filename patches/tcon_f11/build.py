"""Build the reviewed SDCC payload and regenerate the F11 JSON patch spec."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

SOURCE = Path(__file__).resolve().parent
BASE_SHA256 = "1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0"


def load_hex(path):
    image = {}
    eof = False
    for line in path.read_text().splitlines():
        record = bytes.fromhex(line.removeprefix(":"))
        length, high, low, typ = record[:4]
        if eof or len(record) != length + 5 or sum(record) & 255:
            raise ValueError(f"invalid Intel HEX record {line}")
        if typ == 1 and length == 0:
            eof = True
            continue
        if typ != 0:
            raise ValueError(f"unexpected Intel HEX record {line}")
        address = high * 256 + low
        for index, byte in enumerate(record[4:-1], address):
            if index in image:
                raise ValueError(f"overlapping Intel HEX at {index:04X}")
            image[index] = byte
    if not eof:
        raise ValueError("missing Intel HEX EOF")
    return image


def make_spec(image):
    body = bytes(image.pop(addr) for addr in range(0xE000, max(a for a in image if a < 0xFF00) + 1))
    trampoline = bytes(image.pop(addr) for addr in range(0xFF00, max(image) + 1))
    if image or body[0] != 0x02 or not trampoline.startswith(bytes.fromhex("44 03 f0")):
        raise ValueError("unexpected entry, trampoline or extra code")

    def patch(bank, addr, expect, new, why):
        return dict(bank=bank, addr=addr, expect=expect.hex(), new=new.hex(), why=why)

    return {
        "base_sha256": BASE_SHA256,
        "patches": [
            patch(5, 0xC524, bytes.fromhex("44 03 f0"), bytes.fromhex("02 ff 00"),
                  "Redirect F11 panel-init tail to the bank-05 trampoline"),
            patch(5, 0xFF00, b"\xff" * len(trampoline), trampoline,
                  "Replay the stock write, preserve registers, call bank 14, and return to F11"),
            patch(0x14, 0xE000, b"\xff" * len(body), body,
                  "Neutralize all three Novatek TCON LUTs on both AUX ports, including column 17"),
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("output_spec", type=Path)
    args = parser.parse_args()
    base = args.base.read_bytes()
    if hashlib.sha256(base).hexdigest() != BASE_SHA256:
        parser.error("F11 base SHA-256 mismatch")
    args.build_dir.mkdir(parents=True, exist_ok=True)
    commands = [
        ["sdcc-sdas8051", "-plosgff", "entry.rel", str(SOURCE / "entry.asm")],
        ["sdcc-sdcc", "-mmcs51", "--stack-auto", "--fomit-frame-pointer",
         "--opt-code-size", "-c", str(SOURCE / "code.c")],
        ["sdcc-sdcc", "-mmcs51", "--stack-auto", "--nostdlib", "--code-loc", "0xe000",
         "-o", "tcon.ihx", "entry.rel", "code.rel"],
    ]
    for cmd in commands:
        print("+", " ".join(cmd), flush=True)
        subprocess.run(cmd, cwd=args.build_dir, check=True)
    spec = make_spec(load_hex(args.build_dir / "tcon.ihx"))
    for patch in spec["patches"]:
        expect = bytes.fromhex(patch["expect"])
        start = patch["bank"] * 65536 + patch["addr"]
        if base[start:start + len(expect)] != expect:
            raise ValueError(f"unexpected stock bytes at file offset {start:06X}")
        print(f'{patch["bank"]:02X}:{patch["addr"]:04X} {len(expect):4} bytes')
    args.output_spec.write_text(json.dumps(spec, indent=2) + "\n")


if __name__ == "__main__":
    main()
