#!/usr/bin/env python3
"""Decode the bank-1 OSD label font.

Font encoding (1 byte per glyph, 0xFF terminates a string):
    0x20..0x39 -> 'A'..'Z'   (+0x21)
    0x3B..0x54 -> 'a'..'z'   (+0x26)
    0x0A..0x13 -> '0'..'9'   (+0x26)
    0x02       -> ' '
Text-id table: 01:D7B6, 3-byte entries [hi][lo][FF].

Usage:
    python3 -I tools/label.py                # decode the ids cited in RE_SRGB2.md
    python3 -I tools/label.py 0x43 0xAC      # decode specific text ids
    python3 -I tools/label.py @0xA534        # decode a raw bank-1 address
"""
import sys

STOCK = str(__import__("pathlib").Path(__file__).resolve().parents[1] / "firmware/M28U_F11_stock.bin")
B1 = 0x10000
TABLE = 0xD7B6


def decode(d, a):
    out = []
    for i in range(256):
        b = d[a + i]
        if b == 0xFF:
            break
        if 0x20 <= b <= 0x39:
            out.append(chr(b + 0x21))
        elif 0x3B <= b <= 0x54:
            out.append(chr(b + 0x26))
        elif 0x0A <= b <= 0x13:
            out.append(chr(b + 0x26))
        elif b == 0x02:
            out.append(" ")
        else:
            out.append("<%02X>" % b)
    return "".join(out)


def main():
    d1 = open(STOCK, "rb").read()[B1:2 * B1]
    ids = sys.argv[1:] or ["0x0C", "0x41", "0x42", "0x43", "0x44", "0x46", "0xAC", "0x3B", "0x3C", "0x3D"]
    for tok in ids:
        if tok.startswith("@0x"):
            print("%-8s %04X  %r" % (tok, int(tok[3:], 16), decode(d1, int(tok[3:], 16))))
            continue
        n = int(tok, 0)
        hi, lo, term = d1[TABLE + 3 * n:TABLE + 3 * n + 3]
        ptr = (hi << 8) | lo
        print("id 0x%02X -> %04X %r" % (n, ptr, decode(d1, ptr)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
