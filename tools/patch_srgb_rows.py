#!/usr/bin/env python3
"""Apply / verify the Super Resolution (0x08) + Display Mode (0x0B) sRGB unlock.

P1  predicate-table retarget to the shared "enabled" stub 03:9F64  (4 bytes)
P2  neutralise the three `XRL A,#0x04` (D0F1==4) tests in 14:A4BB  (3 bytes)

Usage:
    python3 -I tools/patch_srgb_rows.py --verify            # self-check on stock F11
    python3 -I tools/patch_srgb_rows.py IN.bin OUT.bin      # write patched image
"""
import sys

STOCK = str(__import__("pathlib").Path(__file__).resolve().parents[1] / "firmware/M28U_F11_stock.bin")
BANK = 0x10000

# (label, bank, addr, expect, new)
EDITS = [
    ("P1", 0x03, 0x9CF9, 0x9E, 0x9F),   # item 0x08 pred target hi
    ("P1", 0x03, 0x9CFA, 0x70, 0x64),   # item 0x08 pred target lo -> 0x9F64
    ("P1", 0x03, 0x9D02, 0x9E, 0x9F),   # item 0x0B pred target hi
    ("P1", 0x03, 0x9D03, 0x86, 0x64),   # item 0x0B pred target lo -> 0x9F64
    ("P2", 0x14, 0xA4CB, 0x04, 0xFF),   # 14:A4CA XRL A,#0x04  (branch 1)
    ("P2", 0x14, 0xA4EF, 0x04, 0xFF),   # 14:A4EE XRL A,#0x04  (branch 2)
    ("P2", 0x14, 0xA504, 0x04, 0xFF),   # 14:A503 XRL A,#0x04  (branch 3)
]


def apply(img, strict=True):
    for label, bank, addr, expect, new in EDITS:
        off = bank * BANK + addr
        got = img[off]
        if got != expect:
            msg = "%s %02X:%04X expect %02x got %02x" % (label, bank, addr, expect, got)
            if strict:
                raise SystemExit("MISMATCH: " + msg)
            print("skip  " + msg)
            continue
        img = img[:off] + bytes([new]) + img[off + 1:]
        print("%s %02X:%04X %02x -> %02x  OK" % (label, bank, addr, expect, new))
    return img


def main():
    args = sys.argv[1:]
    if args == ["--verify"]:
        img = bytearray(open(STOCK, "rb").read())
        img = apply(img)
        d3 = img[0x03 * BANK:0x04 * BANK]
        print("pred 9CF9 = %s ; pred 9D02 = %s"
              % (d3[0x9CF9:0x9CFC].hex(), d3[0x9D02:0x9D05].hex()))
        assert d3[0x9CF9:0x9CFC] == bytes([0x9F, 0x64, 0x08])
        assert d3[0x9D02:0x9D05] == bytes([0x9F, 0x64, 0x0B])
        print("all assertions passed")
        return 0
    if len(args) != 2:
        raise SystemExit(__doc__)
    img = bytearray(open(args[0], "rb").read())
    img = apply(img)
    open(args[1], "wb").write(img)
    print("wrote " + args[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
