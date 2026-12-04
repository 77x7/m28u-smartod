#!/usr/bin/env python3
"""Cross-reference helper for banked Realtek 8051 images (Keil + Realtek bank stubs).

Bank-call convention observed in M28U F10 (verified by disassembly):
  MOV DPTR,#target ; LCALL stub      where stub = PUSH ret-bank info, PUSH DPTR, LJMP 0x53xx (bank select)
  bank select stubs at 0x5300 + 4*bank write bank number to XDATA 0xFFFF.

Usage:
  rtdxref.py IMAGE stubs                 list bank-call stubs and their target bank
  rtdxref.py IMAGE calls BANK ADDR       find callers of BANK:ADDR (direct LCALL in same bank, or banked call)
  rtdxref.py IMAGE xdata ADDR            find MOV DPTR,#ADDR occurrences
"""
import re
import sys

STUB_RE = re.compile(rb'\xe5\x2f\x54\x1f\x23\x23\xc0\xe0\x74\x53\xc0\xe0\xc0\x82\xc0\x83\x02\x53(.)', re.S)


def load(p):
    return open(p, 'rb').read()


def stubs(img):
    res = {}
    common = img[:0x5700]
    for m in STUB_RE.finditer(common):
        sel = m.group(1)[0]
        bank = (sel - 0x00) // 4  # 0x5300 + 4*bank
        res[m.start()] = bank
    return res


def callers(img, bank, addr):
    st = stubs(img)
    out = []
    nb = len(img) // 0x10000
    hi, lo = addr >> 8, addr & 0xFF
    # banked calls: MOV DPTR,#addr ; LCALL stub(bank)
    for s, b in st.items():
        if b != bank:
            continue
        pat = bytes([0x90, hi, lo, 0x12, s >> 8, s & 0xFF])
        for m in re.finditer(re.escape(pat), img):
            out.append(('banked', m.start() // 0x10000, m.start() % 0x10000))
        pat2 = bytes([0x90, hi, lo, 0x02, s >> 8, s & 0xFF])  # tail call
        for m in re.finditer(re.escape(pat2), img):
            out.append(('banked-jmp', m.start() // 0x10000, m.start() % 0x10000))
    # same-bank LCALL / LJMP (only meaningful inside `bank`, or anywhere if addr in common area)
    for opc, kind in ((0x12, 'lcall'), (0x02, 'ljmp')):
        pat = bytes([opc, hi, lo])
        for m in re.finditer(re.escape(pat), img):
            b = m.start() // 0x10000
            if addr < 0x5700 or b == bank:
                out.append((kind, b, m.start() % 0x10000))
    return sorted(set(out), key=lambda x: (x[1], x[2]))


def xdata(img, addr):
    pat = bytes([0x90, addr >> 8, addr & 0xFF])
    return [(m.start() // 0x10000, m.start() % 0x10000) for m in re.finditer(re.escape(pat), img)]


if __name__ == '__main__':
    img = load(sys.argv[1])
    cmd = sys.argv[2]
    if cmd == 'stubs':
        for s, b in sorted(stubs(img).items()):
            print('stub %04X -> bank 0x%02X' % (s, b))
    elif cmd == 'calls':
        bank = int(sys.argv[3], 0)
        addr = int(sys.argv[4], 16)
        for k, b, a in callers(img, bank, addr):
            print('%-10s %02X:%04X' % (k, b, a))
    elif cmd == 'xdata':
        addr = int(sys.argv[3], 16)
        for b, a in xdata(img, addr):
            print('%02X:%04X' % (b, a))
