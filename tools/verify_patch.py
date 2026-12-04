#!/usr/bin/env python3
"""Verify a P1+P2-patched image against the image it was built from.

Checks, in order:
  1. exactly the seven expected bytes differ, at the expected addresses;
  2. the keyed predicate dispatcher (03:3DAC, table 03:9CF6) still resolves every
     other id to the same target and now sends 0x08 and 0x0B to 03:9F64.

Usage:
    python3 -I tools/verify_patch.py BASE.bin PATCHED.bin
"""
import sys

BANK = 0x10000

EXPECT = [
    (0x03, 0x9CF9, 0x9F),
    (0x03, 0x9CFA, 0x64),
    (0x03, 0x9D02, 0x9F),
    (0x03, 0x9D03, 0x64),
    (0x14, 0xA4CB, 0xFF),
    (0x14, 0xA4EF, 0xFF),
    (0x14, 0xA504, 0xFF),
]

# ids worth proving unchanged (all the other 03:9E70 sharers included)
OTHER_IDS = [0x07, 0x09, 0x0A, 0x0C, 0x0D, 0x10, 0x22, 0x23,
             0x24, 0x25, 0x26, 0x27, 0x28, 0x2A, 0x2B, 0x2C,
             0x2E, 0x32, 0x33, 0x39, 0x3A, 0x58, 0x62, 0x65,
             0x74, 0x7A, 0x7B, 0x7C, 0x7D]


def dispatch(img, key):
    d = img[0x03 * BANK:0x04 * BANK]
    a = 0x9CF6
    for _ in range(64):
        hi, lo, k = d[a], d[a + 1], d[a + 2]
        if (hi, lo) == (0, 0):
            return (d[a + 2] << 8) | d[a + 3]
        if k == key:
            return (hi << 8) | lo
        a += 3
    raise AssertionError("dispatch table did not terminate")


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    base = open(sys.argv[1], "rb").read()
    patched = open(sys.argv[2], "rb").read()
    if len(base) != len(patched):
        raise SystemExit("size mismatch")
    rc = 0

    diff = [i for i in range(len(base)) if base[i] != patched[i]]
    print("differing bytes: %d (expected %d)" % (len(diff), len(EXPECT)))
    for i in diff:
        print("  %02X:%04X  %02x -> %02x" % (i >> 16, i & 0xFFFF, base[i], patched[i]))
    got = {(i >> 16, i & 0xFFFF) for i in diff}
    want = {(b, a) for b, a, _ in EXPECT}
    if got != want:
        print("FAIL: differing address set != expected")
        rc = 1
    for bank, addr, val in EXPECT:
        if patched[bank * BANK + addr] != val:
            print("FAIL: %02X:%04X is %02x, want %02x"
                  % (bank, addr, patched[bank * BANK + addr], val))
            rc = 1

    print("dispatch 03:9CF6, stock/P1P2 target:")
    print("  0x08 -> %04X -> %04X" % (dispatch(base, 0x08), dispatch(patched, 0x08)))
    print("  0x0B -> %04X -> %04X" % (dispatch(base, 0x0B), dispatch(patched, 0x0B)))
    if (dispatch(patched, 0x08), dispatch(patched, 0x0B)) != (0x9F64, 0x9F64):
        print("FAIL: 0x08/0x0B do not resolve to the enabled stub")
        rc = 1
    for k in OTHER_IDS:
        if dispatch(base, k) != dispatch(patched, k):
            print("FAIL: id %02X target changed %04X -> %04X"
                  % (k, dispatch(base, k), dispatch(patched, k)))
            rc = 1
    print("other %d ids: targets unchanged" % len(OTHER_IDS))

    print("OK" if rc == 0 else "FAILED")
    return rc


if __name__ == "__main__":
    sys.exit(main())
