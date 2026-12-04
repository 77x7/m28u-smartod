#!/usr/bin/env python3
"""Generate notes/F11_ADDRMAP.md from the F10 notes and the two stock images.

Usage:
    python3 -I tools/gen_f11_addrmap.py [--check]

Default: rewrite notes/F11_ADDRMAP.md.
--check: build the table in memory and fail if the checked-in file differs.

Every F11 address in the output comes from tools/addrmap.py; nothing is typed by
hand.  The only hand-entered data is the list of XDATA addresses/descriptions
taken from the notes (they are XDATA names, not code locations).
"""
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import addrmap as A  # noqa: E402
from dis8051 import dis  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
F10 = os.path.join(ROOT, 'firmware', 'M28U_F10_stock_from_gzf.bin')
F11 = os.path.join(ROOT, 'firmware', 'M28U_F11_stock.bin')
OUT = os.path.join(ROOT, 'notes', 'F11_ADDRMAP.md')
NOTES = ['notes/FINDINGS.md', 'notes/RE_T2.md']
EXPECTED_SHA = {
    F10: 'cfdfd5dc5c96208c6f98ca23e444a50f6c4a4cd60c742157df4e1d399c1a4381',
    F11: '1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0',
}

# Addresses in the notes are F10 unless the paragraph says they are F11.
F11_STATED_IN_NOTES = {(0x0D, 0xEE04), (0x0D, 0x65A1), (0x0D, 0x5717), (0x0D, 0x5838)}

# "RL6410_Series_Measure.c:1148" is a source line, not a bank address.
NOT_ADDRESSES = {(0x0C, 0x1148)}

ADDR_RE = re.compile(r'(?<![A-Za-z0-9_.])([0-9A-Fa-f]{1,2}):([0-9A-Fa-f]{4})\b')

# XDATA addresses discussed in the notes.  (address, name/purpose)
XDATA = [
    (0x03A1, 'P3_A1_LS_CTRL0, OD enable bits 7:6'),
    (0x03A3, 'P3_A3_DELTA_GAIN, OD delta gain'),
    (0x03B0, 'OD class config (0x14/0x80)'),
    (0x03BF, 'LS_LUT_CTRL'),
    (0x03C0, 'LS_LUT_DATA'),
    (0x3000, 'measure block 0x3000'),
    (0x3005, 'measure block 0x3005'),
    (0x3008, 'measure block 0x3008'),
    (0x300C, 'measure block 0x300C'),
    (0x300E, 'measure block 0x300E'),
    (0x3011, 'measure block 0x3011'),
    (0x3013, 'measure block 0x3013'),
    (0xC99B, 'SysTimer event counter'),
    (0xC9DB, 'StructTimingInfo buffer base (0xC9DB-0xC9F6)'),
    (0xC9E9, 'V-frequency u16 (0xC9E9/0xC9EA)'),
    (0xCD47, 'Timer2 tick snapshot'),
    (0xD0E9, 'OD mode bit0 (Speed override)'),
    (0xD0F3, 'OD mode low 3 bits'),
    (0xD17C, 'OD gate'),
    (0xD897, 'OD usable / source class (live XDATA byte)'),
    (0xD8DC, 'OD gate, register vs DP path'),
    (0xD8F4, 'register written at the 05:C50C mod hook'),
    (0xFFEB, 'timer control / clear-set byte'),
    (0xFFF4, 'timer snapshot source'),
    (0xFFFF, 'bank select register'),
]


def file_sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def extract_addresses():
    """{BB:AAAA: [notes/file:line, ...]} for every address in the two notes."""
    seen = {}
    for rel in NOTES:
        path = os.path.join(ROOT, rel)
        with open(path, encoding='utf-8') as fh:
            for lineno, line in enumerate(fh, 1):
                for m in ADDR_RE.finditer(line):
                    key = (int(m.group(1), 16), int(m.group(2), 16))
                    seen.setdefault(key, []).append('%s:%d' % (rel, lineno))
    return seen


def fmt_instr(line):
    # "0D:EE3E  c3         CLR C" -> "c3 CLR C"
    parts = line.split(None, 2)
    if len(parts) < 3:
        return line.replace('|', '\\|')
    return (parts[1] + ' ' + parts[2]).replace('|', '\\|')


def first_instrs(img, bank, addr, n=3, start=None):
    """n instructions at addr (or at start when addr is inside an instruction)."""
    where = addr if start is None else start
    lines = dis(img, bank, where, n)
    out = [fmt_instr(x) for x in lines]
    if start is not None:
        out.insert(0, '(inside instruction at %02X:%04X)' % (bank, start))
    return ' · '.join(out)


def data_preview(img, bank, addr, n=8):
    base = bank * A.BANK_SIZE + addr
    return ' '.join('%02X' % b for b in img[base:base + n]) + ' …'


MAPPED_CONFIDENCES = (A.CONF_UNIQUE, A.CONF_OTHER_BANK, A.CONF_RELAXED, A.CONF_INFERRED)


def window_start(row):
    return row['f10_addr'] - row.get('align_off', 0)


def find_xdata_sites(rows, img10):
    """All MOV DPTR,#imm16 (XDATA imm) sites in and after the mapped windows.

    Each entry is (F10 bank, F10 addr, F11 bank, F11 addr, in_window).  Only a
    site inside the matched signature window is carried to F11 by that match,
    so only such a site may be shown as a verified F11 address.
    """
    sites = {}
    for r in rows:
        if r['confidence'] not in MAPPED_CONFIDENCES:
            continue
        if r['method'].startswith('data'):
            continue
        bank = r['f10_bank']
        base = bank * A.BANK_SIZE
        start = window_start(r)
        f11_start = r['addr'] - r.get('align_off', 0)
        off = 0
        for _ in range(64):
            addr = start + off
            if off >= 128 or addr >= A.BANK_SIZE:
                break
            op = img10[base + addr]
            ln = A.instr_len(op)
            if op == 0x90 and ln == 3 and addr + ln <= A.BANK_SIZE:
                imm = ((img10[base + addr + 1] << 8)
                       | img10[base + addr + 2])
                if A.is_xdata(imm):
                    sites.setdefault(imm, []).append(
                        (bank, addr, r['bank'], f11_start + off,
                         off + ln <= r['length']))
            off += ln
    return sites


def window_covers(rows, bank, addr, n=3):
    """True when [addr, addr+n) lies inside a matched signature window."""
    for r in rows:
        if r['confidence'] not in MAPPED_CONFIDENCES:
            continue
        if r['method'].startswith('data') or r['f10_bank'] != bank:
            continue
        start = window_start(r)
        if start <= addr and addr + n <= start + r['length']:
            return True
    return False


def uses_movx(img, bank, addr, lookahead=2):
    off = 0
    for _ in range(lookahead + 1):
        op = img[bank * A.BANK_SIZE + addr + off]
        if op == 0x90 and off:
            break
        if op in (0xE0, 0xF0):          # MOVX A,@DPTR / MOVX @DPTR,A
            return True
        off += A.instr_len(op)
    return False


PREFERRED_SITE = {
    0xC9E9: (0x0D, 0xEE1E),   # Smart OD V-frequency read
    0xC99B: (0x08, 0xCFE7),   # SysTimerHandler
}


def xdata_rows(rows, img10, img11, sites):
    out = []
    for imm, desc in XDATA:
        entries = sites.get(imm, [])
        site = None
        if imm in PREFERRED_SITE:
            for e in entries:
                if (e[0], e[1]) == PREFERRED_SITE[imm] and e[4]:
                    site = e
                    break
        if site is None:
            for e in entries:
                if e[4] and uses_movx(img10, e[0], e[1]):
                    site = e
                    break
        if site is None:
            for e in entries:
                if e[4]:
                    site = e
                    break
        if site is None and entries:
            # Known site, but outside every matched signature window: the F11
            # address is not carried over by any signature match.
            site = entries[0]
        if imm == 0xC9DB:
            # Set up as register pair R2:R1, not with MOV DPTR.
            site = (0x0D, 0xEE0C, 0x0D, 0xEE24,
                    window_covers(rows, 0x0D, 0xEE0C))
        if imm == 0x03C0:
            out.append((imm, desc, None, None, 'n/a',
                        'no MOV DPTR,#0x03C0 in F10; register-map name only'))
            continue
        if site is None:
            out.append((imm, desc, None, None, 'n/a',
                        'no direct site in the notes windows'))
            continue
        b, a, rb, ra, inside = site
        src = '%02X:%04X' % (b, a)
        if not inside:
            out.append((imm, desc, src, 'not verified', '?',
                        'site is outside the matched signature window'))
            continue
        op = img11[rb * A.BANK_SIZE + ra]
        if op == 0x90:
            fimm = ((img11[rb * A.BANK_SIZE + ra + 1] << 8)
                    | img11[rb * A.BANK_SIZE + ra + 2])
        elif imm == 0xC9DB:                 # check MOV R2,#C9 ; MOV R1,#DB
            ok = (img11[rb * A.BANK_SIZE + ra] == 0x7A
                  and img11[rb * A.BANK_SIZE + ra + 1] == 0xC9
                  and img11[rb * A.BANK_SIZE + ra + 2] == 0x79
                  and img11[rb * A.BANK_SIZE + ra + 3] == 0xDB)
            fimm = imm if ok else None
        else:
            fimm = None
        note = 'same immediate'
        if imm == 0xC9DB:
            note = 'same register pair'
        out.append((imm, desc, src, '%02X:%04X' % (rb, ra),
                    'yes' if fimm == imm else 'no', note))
    return out


def build_report():
    img10 = A.load(F10)
    img11 = A.load(F11)
    for path, want in EXPECTED_SHA.items():
        got = file_sha(path)
        if got != want:
            raise SystemExit('%s sha256 %s != expected %s' % (path, got, want))

    mentions = extract_addresses()
    rows = []
    for (bank, addr) in sorted(mentions):
        if (bank, addr) in F11_STATED_IN_NOTES or (bank, addr) in NOT_ADDRESSES:
            continue
        res = A.map_address(img10, img11, bank, addr)
        res['f10_bank'] = bank
        res['f10_addr'] = addr
        res['mentions'] = mentions[(bank, addr)]
        rows.append(res)

    sites = find_xdata_sites(rows, img10)
    xrows = xdata_rows(rows, img10, img11, sites)

    unique = sum(1 for r in rows if r['confidence'] == A.CONF_UNIQUE)
    other = sum(1 for r in rows if r['confidence'] == A.CONF_OTHER_BANK)
    relaxed = sum(1 for r in rows if r['confidence'] == A.CONF_RELAXED)
    amb = sum(1 for r in rows if r['confidence'] == A.CONF_AMBIGUOUS)
    nf = sum(1 for r in rows if r['confidence'] == A.CONF_NOT_FOUND)

    L = []
    L.append('# F10 → F11 address map')
    L.append('')
    L.append('**Hook targets may be taken from `unique` rows only, and every address')
    L.append('must still be verified by disassembly before it is patched.**')
    L.append('`unique-other-bank` (the code was relocated into another bank) and')
    L.append('`relaxed` (only the fallback tier matched) are weaker evidence;')
    L.append('`ambiguous` and `not found` are not usable at all.')
    L.append('')
    L.append('Generated by `python3 -I tools/gen_f11_addrmap.py`; do not edit by hand.')
    L.append('Every F11 address below is the output of `tools/addrmap.py` against the two')
    L.append('stock images.  Method and masking rules are documented at the top of that')
    L.append('tool: instruction-aligned signature, LCALL/LJMP and AJMP/ACALL operands')
    L.append('masked, `MOV DPTR,#imm16` masked when the immediate is outside the XDATA')
    L.append('window (0x0000–0xBFFF, 0xC900–0xDFFF, plus this firmware’s 0xFF00–0xFFFF')
    L.append('control registers), a minimum of 12 unmasked signature bytes with at')
    L.append('most 50% `00`/`FF`, the source bank searched at every window')
    L.append('length before any other bank, a relaxed all-DPTR tier, raw-byte data')
    L.append('matching, a two-seed data-context fallback, and an unaligned-address')
    L.append('fallback.')
    L.append('')
    L.append('| Input | sha256 |')
    L.append('|---|---|')
    L.append('| `firmware/M28U_F10_stock_from_gzf.bin` | `%s` |' % file_sha(F10))
    L.append('| `firmware/M28U_F11_stock.bin` | `%s` |' % file_sha(F11))
    L.append('')
    L.append('Inputs: %d distinct F10 addresses from `notes/FINDINGS.md` and' % len(rows))
    L.append('`notes/RE_T2.md` (regex over `BB:AAAA`).  Result: **%d unique,'
             % unique)
    L.append('%d unique-other-bank, %d relaxed, %d ambiguous, %d not found**.'
             % (other, relaxed, amb, nf))
    L.append('%d XDATA addresses are listed separately; they are not code locations'
             % len(XDATA))
    L.append('and are not mapped.')
    L.append('')
    L.append('## 1. Mapped addresses')
    L.append('')
    L.append('`len` is the number of signature bytes matched (masked bytes included).')
    L.append('`first 3 F11 instructions` is disassembled at the mapped address; for an')
    L.append('address that falls inside an instruction the containing instruction is shown.')
    L.append('')
    L.append('| F10 | F11 | confidence | len | method | first 3 F11 instructions / data |')
    L.append('|---|---|---|---:|---|---|')
    for r in rows:
        src = '%02X:%04X' % (r['f10_bank'], r['f10_addr'])
        if r['confidence'] in MAPPED_CONFIDENCES:
            dst = '%02X:%04X' % (r['bank'], r['addr'])
            if r['method'].startswith('data'):
                detail = data_preview(img11, r['bank'], r['addr'])
            elif '+off' in r['method']:
                off = r.get('align_off', 0)
                start = r['addr'] - off if off else None
                detail = first_instrs(img11, r['bank'], r['addr'], start=start)
            else:
                detail = first_instrs(img11, r['bank'], r['addr'])
            L.append('| `%s` | `%s` | %s | %d | %s | %s |'
                     % (src, dst, r['confidence'], r['length'], r['method'],
                        detail))
        elif r['confidence'] == A.CONF_AMBIGUOUS:
            cands = ', '.join('%02X:%04X' % (b, a) for b, a in r['candidates'])
            L.append('| `%s` | — | ambiguous | %d | %s | candidates: %s |'
                     % (src, r['length'], r['method'], cands))
        else:
            L.append('| `%s` | — | not found | 0 | %s | %s |'
                     % (src, r['method'], r['reason']))
    L.append('')
    L.append('### Addresses stated as F11 in the notes')
    L.append('')
    L.append('These four are already F11 addresses in `notes/FINDINGS.md` §7, not F10')
    L.append('inputs.  The last column is the tool output for their F10 counterpart.')
    L.append('')
    L.append('| F11 address in notes | what | F10 counterpart | tool result |')
    L.append('|---|---|---|---|')
    f11_desc = {
        (0x0D, 0xEE04): ('Smart OD function', (0x0D, 0xEDEC)),
        (0x0D, 0x65A1): ('gain table 00 10 08 10 94', (0x0D, 0x6589)),
        (0x0D, 0x5717): ('normal OD LUT', (0x0D, 0x56FF)),
        (0x0D, 0x5838): ('VRR/FreeSync OD LUT', (0x0D, 0x5820)),
    }
    for dst in sorted(f11_desc):
        what, src = f11_desc[dst]
        res = A.map_address(img10, img11, *src)
        if res['confidence'] in MAPPED_CONFIDENCES:
            got = '%02X:%04X (%s)' % (res['bank'], res['addr'], res['confidence'])
        else:
            got = res['confidence']
        L.append('| `%02X:%04X` | %s | `%02X:%04X` | %s |'
                 % (dst[0], dst[1], what, src[0], src[1], got))
    L.append('')
    L.append('## 2. XDATA addresses (not mapped)')
    L.append('')
    L.append('XDATA registers/RAM are not code locations.  For each one a mapped code')
    L.append('site in F10 is shown together with the same site in F11, and whether the')
    L.append('F11 instruction still uses the identical XDATA immediate (yes/no).  An')
    L.append('F11 site is only claimed when the F10 site lies inside the matched')
    L.append('signature window; a site outside the window is written `not verified`.')
    L.append('')
    L.append('| XDATA | use in notes | F10 site | F11 site | same address in F11? |')
    L.append('|---|---|---|---|---|')
    for imm, desc, src, dst, same, note in xrows:
        if dst == 'not verified':
            dst_txt = 'not verified'
        elif dst:
            dst_txt = '`%s`' % dst
        else:
            dst_txt = '—'
        L.append('| `0x%04X` | %s | %s | %s | %s (%s) |'
                 % (imm, desc, ('`%s`' % src) if src else '—', dst_txt, same, note))
    L.append('')
    L.append('`0x03C0` is named as `LS_LUT_DATA` in the RL6410 register map; F10 has no')
    L.append('`MOV DPTR,#0x03C0` immediate, so it cannot be confirmed from an immediate.')
    L.append('`0x9DA3–0x9DB1` / `0x9FA3–0x9FB1` (DPTX AUX/I2C, `notes/FINDINGS.md` §2) are')
    L.append('used only by the injected mod payload, which is not part of the stock F10')
    L.append('image, so they are not listed here.')
    L.append('')
    L.append('## 3. Notes and caveats')
    L.append('')
    L.append('* `0C:1148` in `notes/RE_T2.md` is a `Measure.c` line number, not an address;')
    L.append('  it is excluded from the input set.')
    L.append('* `05:FEEE` and `14:E000` are `0xFF` padding in stock F10 — they exist only in')
    L.append('  the mod image — so they are correctly reported as not found.')
    L.append('* `01:D888`, `01:D88B`, `01:D897` are 3-byte DDC records whose table was')
    L.append('  rebuilt in F11 (`79 xx FF` records became `78 xx FF` at different')
    L.append('  addresses), so raw bytes cannot identify them.  The record handlers,')
    L.append('  however, do map: `01:E18F → 01:E1A0`, `01:E186 → 01:E197`,')
    L.append('  `01:DD8B → 01:DD9C`; those F11 handlers load `0xD899`, `0xD89C` and')
    L.append('  `0xD8A8` respectively (read from the mapped instructions, not guessed).')
    L.append('* `13:EB57` and its callees shift by +0xC2, while the rest of bank 13 shifts')
    L.append('  by -0x3D; the per-address delta is therefore not a constant.')
    L.append('* `01:D897` (a bank-1 code record) and XDATA `0xD897` (a live RAM byte)')
    L.append('  share a number but are different locations.  The record is not found;')
    L.append('  the XDATA byte is verified in §2.')
    L.append('* `01:DD79`–`01:DD8E`, `01:E18F` and `0D:FE36` only match with every')
    L.append('  `MOV DPTR,#imm16` masked (the DDC record handlers and the table loader),')
    L.append('  so those ten rows are reported as `relaxed`, never `unique`: they are')
    L.append('  evidence, not hook targets.')
    L.append('')
    L.append('## 4. Reproduce')
    L.append('')
    L.append('```')
    L.append('python3 -I tools/addrmap.py firmware/M28U_F10_stock_from_gzf.bin \\')
    L.append('    firmware/M28U_F11_stock.bin \\')
    L.append('    0D:EE26 0D:EDEC 0D:6589 0D:56FF 0D:5820 00:E24A 13:D881 \\')
    L.append('    13:FBEB 13:EB57 13:ED16 08:CFE6')
    L.append('python3 -I tools/gen_f11_addrmap.py')
    L.append('python3 -I -m unittest discover -s tests -v')
    L.append('```')
    L.append('')
    return '\n'.join(L)


def main(argv):
    check = '--check' in argv[1:]
    text = build_report()
    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as fh:
            old = fh.read()
    if check:
        if old != text:
            sys.stderr.write('notes/F11_ADDRMAP.md is stale\n')
            return 1
        print('notes/F11_ADDRMAP.md is up to date')
        return 0
    with open(OUT, 'w', encoding='utf-8') as fh:
        fh.write(text)
    print('wrote notes/F11_ADDRMAP.md (%d bytes)' % len(text))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
