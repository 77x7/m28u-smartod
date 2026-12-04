#!/usr/bin/env python3
"""Reproduce every byte-level claim made in notes/RE_STROBE.md.

Read-only. Prints disassembly windows and byte patterns from the stock F11
image. No hardware access, no writes.

Usage: python3 tools/ev_strobe.py > analysis/strobe_evidence.txt
"""
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, 'firmware', 'M28U_F11_stock.bin')
DIS = os.path.join(ROOT, 'tools', 'dis8051.py')
REGTSV = os.path.join(ROOT, 'tools', 'awto-ddc', 're', 'regmap', 'regs.tsv')

D = open(IMG, 'rb').read()


def raw(bank, addr, n):
    off = bank * 0x10000 + addr
    return D[off:off + n]


def dis(bank, addr, n):
    out = subprocess.run(
        [sys.executable, '-I', DIS, IMG, str(bank), hex(addr), str(n)],
        capture_output=True, text=True)
    return out.stdout.rstrip() + out.stderr.rstrip()


def find(pat):
    hits = []
    for b in range(0x15):
        seg = D[b * 0x10000:(b + 1) * 0x10000]
        i = 0
        while True:
            j = seg.find(pat, i)
            if j < 0:
                break
            hits.append((b, j))
            i = j + 1
    return hits


def fmt_hits(hits):
    return ' '.join('%02X:%04X' % h for h in hits) if hits else '(none)'


def hdr(t):
    print()
    print('=' * 78)
    print(t)
    print('=' * 78)


def main():
    print('image  : %s' % IMG)
    print('sha256 : %s' % hashlib.sha256(D).hexdigest())
    print('size   : 0x%X' % len(D))

    hdr('A. OSD page 0x19 item row table (bank 0x03)')
    print('03:571F .. 03:5726 =', raw(0x03, 0x571F, 8).hex(' '))
    print('row builder entry 03:91E0:')
    print(dis(3, 0x91E0, 22))

    hdr('B. inline dispatch table reached by 03:9CF3 LCALL 0x3DAC')
    print('raw 03:9CF6 .. 03:9D5F:')
    print(raw(0x03, 0x9CF6, 0x6A).hex(' '))
    ent = raw(0x03, 0x9CF6, 0x60)
    print('decoded [addr_hi addr_lo key] triples until 00 00 terminator:')
    for i in range(0, len(ent) - 3, 3):
        hi, lo, key = ent[i], ent[i + 1], ent[i + 2]
        if hi == 0 and lo == 0:
            print('   terminator -> default 03:%02X%02X' % (ent[i + 2], ent[i + 3]))
            break
        print('   key 0x%02X -> 03:%02X%02X' % (key, hi, lo))

    hdr('C. Aim row label: 03:9207 gates on D11E.0')
    print(dis(3, 0x9207, 26))

    hdr('D. item 0x07 (Aim) predicate 03:9D86')
    print(dis(3, 0x9D86, 40))

    hdr('E. item 0x0D (FreeSync) predicate 03:9EAF')
    print(dis(3, 0x9EAF, 20))
    print('03:9F64 (enabled return):')
    print(dis(3, 0x9F64, 4))
    print('item 0x0B (Display Mode) predicate 03:9E86:')
    print(dis(3, 0x9E86, 22))

    hdr('F. carry(04:E019) = the FreeSync interlock predicate')
    print(dis(4, 0xE019, 93))
    print('the 0x117B veneer used by the last term:')
    print(dis(4, 0x117B, 8))

    hdr('G. every call site of the 0x2D41 veneer (= 04:E019)')
    print('LCALL 0x2D41 :', fmt_hits(find(bytes([0x12, 0x2D, 0x41]))))
    print('LJMP  0x2D41 :', fmt_hits(find(bytes([0x02, 0x2D, 0x41]))))

    hdr('H. 14:BBC9 returns 0 while FreeSync active, else 100/0')
    print(dis(0x14, 0xBBC9, 12))
    print('caller 04:8C50 .. 04:8C60:')
    print(dis(4, 0x8C50, 16))

    hdr('I. D6FB (the 0/100 value) consumers')
    print('MOV DPTR,#0xD6FB :', fmt_hits(find(bytes([0x90, 0xD6, 0xFB]))))
    print('0A:B088 .. 0A:B09A:')
    print(dis(0x0A, 0xB088, 18))
    print('0C:CA76 .. 0C:CA8F:')
    print(dis(0x0C, 0xCA76, 26))

    hdr('J. 0x0D:FE25 picks a 3-byte constant by FreeSync state')
    print(dis(0x0D, 0xFE20, 22))
    print('MOVC fetcher 0D:E971 .. 0D:E97E:')
    print(dis(0x0D, 0xE971, 14))
    print('bank 0x0D data 5940..597F :', raw(0x0D, 0x5940, 0x40).hex(' '))
    print('0D:5959 triple =', raw(0x0D, 0x5959, 3).hex(' '),
          ' 0D:595C triple =', raw(0x0D, 0x595C, 3).hex(' '))
    print('bank 0x00 data 5940..597F :', raw(0x00, 0x5940, 0x40).hex(' '))
    print('(bank 0x0D 0x59xx is a local constant table; bank 0x00 has code there)')

    hdr('K. same constants appear as immediate triples in bank 0x14')
    print('14:BE01 .. 14:BE10:')
    print(dis(0x14, 0xBE01, 16))
    print('14:BE21 .. 14:BE30:')
    print(dis(0x14, 0xBE21, 16))

    hdr('L. MCU PWM block: code that programs it')
    print('00:8A9B .. 00:8AF8 (channel dispatcher head):')
    print(dis(0, 0x8A9B, 94))
    print('00:8C30 .. 00:8C48 (FF47 write):')
    print(dis(0, 0x8C30, 24))
    print('XREF DPTR=FF47 :', fmt_hits(find(bytes([0x90, 0xFF, 0x47]))))
    print('XREF DPTR=FF48 :', fmt_hits(find(bytes([0x90, 0xFF, 0x48]))))
    print('XREF DPTR=FF53 :', fmt_hits(find(bytes([0x90, 0xFF, 0x53]))))
    print('XREF DPTR=FF54 :', fmt_hits(find(bytes([0x90, 0xFF, 0x54]))))

    hdr('M. regmap names for the MCU PWM block')
    names = {'FF3A', 'FF47', 'FF48', 'FF49', 'FF4A', 'FF4B', 'FF4C', 'FF4D',
             'FF4E', 'FF4F', 'FF50', 'FF51', 'FF52', 'FF53', 'FF54',
             'FF90', 'FF92', 'FF93', 'FF95', 'FF96', 'B530', 'B610'}
    for line in open(REGTSV, encoding='utf-8', errors='replace'):
        f = line.split('\t')
        if f and f[0] in names:
            print('\t'.join(f[:6]))

    hdr('N. 0F:8EF4 clears B530.disp_en and B51E bit7 on item change')
    print(dis(0x0F, 0x8EE4, 34))

    hdr('O. D11E xref census: bit0 is read-only, bits 1/5/6/7 have writers')
    print('all MOV DPTR,#0xD11E sites and the next 4 bytes:')
    for b, j in find(bytes([0x90, 0xD1, 0x1E])):
        print('   %02X:%04X  %s' % (b, j, D[b * 0x10000 + j:b * 0x10000 + j + 8].hex(' ')))

    hdr('P. the FreeSync-gated call sites, first instructions each')
    sites = [(0x03, 0x5ADB, 'item write 0x07 / INC A'),
             (0x03, 0x825F, 'C9E9 = carry'),
             (0x0D, 0xFE25, '3-byte constant select'),
             (0x14, 0x6598, 'D120 = 0 when active'),
             (0x14, 0x7170, 'D0E9 bit1 / bit0'),
             (0x14, 0x85FC, 'blocks when active'),
             (0x14, 0xA118, 'D0E9 bit1 / bit0'),
             (0x14, 0xAD91, 'returns 2'),
             (0x14, 0xBDE1, 'returns 0x23'),
             (0x14, 0xBDF1, 'returns 0x1E')]
    for bank, addr, what in sites:
        print('--- %02X:%04X  (%s)' % (bank, addr, what))
        print(dis(bank, addr, 20))


if __name__ == '__main__':
    main()
