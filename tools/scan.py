#!/usr/bin/env python3
"""Tiny byte-pattern scanner for the M28U image.

Usage:
  scan.py IMAGE HEXBYTES [HEXBYTES2 ...]
Prints bank:addr for every occurrence of each pattern (hex, spaces optional).
"""
import sys

img = open(sys.argv[1], 'rb').read()

for arg in sys.argv[2:]:
    pat = bytes.fromhex(arg.replace(' ', ''))
    print('== %s (%d bytes)' % (arg, len(pat)))
    i = img.find(pat)
    n = 0
    while i >= 0:
        print('  %02X:%04X' % (i // 0x10000, i % 0x10000))
        n += 1
        i = img.find(pat, i + 1)
    if n == 0:
        print('  (none)')
