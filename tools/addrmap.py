#!/usr/bin/env python3
"""Byte-signature address mapper between two banked 8051 (RTD2718QD) images.

Usage:
    addrmap.py F10 F11 BB:AAAA [BB:AAAA ...]

One line per input address:
    BB:AAAA -> BB:AAAA  confidence=unique            len=N method=...
    BB:AAAA -> BB:AAAA  confidence=unique-other-bank len=N method=...
    BB:AAAA -> BB:AAAA  confidence=relaxed           len=N method=...
    BB:AAAA -> ambiguous confidence=ambiguous len=N candidates=...
    BB:AAAA -> not-found confidence=not-found reason=...

Confidence levels and what they mean for hook placement
-------------------------------------------------------
unique            Exactly one location in the *source bank* matches the chosen
                  signature.  This is the only confidence a hook may be built
                  from, and the address must still be confirmed by disassembly
                  before it is patched.
unique-other-bank The source bank matched nothing at any window length, so the
                  whole search was repeated across the other banks and exactly
                  one location matched there.  Weaker evidence (the code was
                  relocated into another bank); verify before patching.
relaxed           Only the relaxed tier (every ``MOV DPTR,#imm16`` masked)
                  matched, and it matched exactly once in the source bank.
                  Never reported as ``unique``.
ambiguous         The longest matching window matched more than one location.
                  Candidates are listed.  Not usable.
not-found         Nothing matched (including every fallback).  Not usable.

Why a plain byte search fails
-----------------------------
Both images are full rebuilds.  Code is relocated by a few dozen bytes, so every
absolute operand that names code changes while the surrounding opcodes and
constants stay identical:

    F10 0D:EDFC  12 37 59   LCALL 0x3759
    F11 0D:EE14  12 37 5F   LCALL 0x375F

Masked instruction signature
----------------------------
For a code address the mapper decodes an instruction-aligned window starting at
the address (lengths from tools/dis8051.py) and makes these operand bytes
wildcards:

  * LCALL / LJMP (opcodes 0x12 / 0x02): both target bytes.
  * AJMP / ACALL (0x01+0x20n / 0x11+0x20n): the low target byte.  The opcode
    itself carries target bits 10:8, so it stays in the signature.
  * MOV DPTR,#imm16 (opcode 0x90): both immediate bytes when the immediate is a
    code address rather than an XDATA address.

XDATA rule (tier "strict", the rule from the task brief plus one documented
extension): the scaler decodes XDATA as registers 0x0000-0xBFFF plus RAM
0xC900-0xDFFF.  This firmware also has XDATA control registers at 0xFF00-0xFFFF
(bank select 0xFFFF, timer 0xFFEB/0xFFF4), so that range is included too.  A
0x90 immediate inside those ranges is kept as an exact anchor; anything else is
masked.  This keeps 0x03A1, 0x03A3, 0xD0F3, 0xC9E9, 0x3005 ... as anchors and
masks 0xE980, 0xFEBD, 0xFEEE ...

Tier "relaxed" (fallback): mask every 0x90 immediate.  A few code-space tables
live inside the 0xC900-0xDFFF window and are read with MOVC, not MOVX, so their
absolute addresses changed even though the range rule calls them XDATA.  The
relaxed tier recovers those sites; because it drops the strongest anchors it is
only tried when the strict tier finds nothing, it needs a longer window, it
never leaves the source bank, and its result is labelled ``relaxed``.

Every other byte must match exactly, including relative branch offsets: a
relocated basic block keeps its internal relative offsets unchanged, and those
offsets are strong anchors.

Minimum signature content
-------------------------
A window only counts as a signature when it has at least 12 *unmasked* bytes and
at most half of those unmasked bytes are 0x00 or 0xFF.  Short or padding-like
windows carry no information, so they are skipped and the window keeps growing.
If no window up to the cap qualifies, the code tier reports no match and never
contributes a `unique`: the remaining tiers (data, unaligned, data-ctx) decide
on their own evidence.

Windows are grown from the shortest length (`MIN_CODE_INSTR` instructions) up to
`MAX_CODE_INSTR`, and the *longest* qualifying window that is unique is
reported, so the reported length is the longest instruction-aligned window that
still matches.  If a changed *unmasked* operand sits in the middle of a longer
window, that window simply does not match and the next shorter one is used.
Example: 0D:EDEC builds its table pointer with MOV R1,#0x89 (a one-byte
absolute operand the mask rules do not cover), so its longest matching window
ends before that byte.

Search order and uniqueness
---------------------------
The source bank is searched first, at every window length, before any other
bank is looked at.  Only when the source bank matches at *no* length is the
whole search repeated across the other banks, and those results are reported as
`unique-other-bank`, never as plain `unique`.  A result is only `unique` when
exactly one location in the searched scope matches the chosen signature; two or
more locations make it `ambiguous` and the candidates are listed.  Every hit is
counted: nothing is collapsed, so two real matches can never become one.

Instruction windows never cross a bank boundary: the start address and every
operand byte must stay inside the source bank, otherwise decoding stops there.

Data addresses (tables / LUTs) are matched by raw bytes, source bank first.
Because this image contains near-duplicate tables (the two OD LUTs differ only
at byte 285 of 289), the mapper seeds on 8 bytes, extends every occurrence to
its maximal common prefix and accepts only a single longest candidate; a tie
between equally long prefixes is reported as ambiguous.  A "data-ctx" fallback
maps a table whose leading pointer bytes changed by seeding on unchanged bytes
further in and subtracting the skipped offset; it is only accepted when at
least two independent, non-overlapping (>= 8 byte) unique seeds agree on the
same delta.

Unaligned addresses: a note may point a byte or two into an instruction (the
data-record table in bank 01 is an example).  If the direct mapping fails, the
mapper tries starting 1-4 bytes earlier and adds the offset back, requiring the
instruction at the matched site to span that offset.

Duplicate hits at the same 16-bit address in different banks are not collapsed:
a signature that occurs in more than one bank is reported as `ambiguous`, even
when the copies sit in the common area (0x0000-0x56FE) that the BL51-style
linker duplicates verbatim in every bank.  Two locations are two locations.

The mapper never modifies the images.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dis8051 import OPS  # noqa: E402  (instruction lengths)

BANK_SIZE = 0x10000
MIN_CODE_INSTR = 4           # shortest strict code window (about 8 bytes)
MIN_RELAXED_INSTR = 10       # relaxed tier needs more instructions
MAX_CODE_INSTR = 32          # cap for the code window
MIN_DATA_BYTES = 8           # data seed
MAX_DATA_BYTES = 4096        # longest raw prefix compared (OD LUT = 0x121 B)
MAX_UNALIGN = 4              # how far into an instruction a note address may be
MIN_CONTEXT_SKIP = 3         # data-ctx: skip at least this many leading bytes
MAX_CONTEXT_SKIP = 16
MIN_CONTEXT_SEEDS = 2        # data-ctx: independent seeds that must agree
MIN_SIG_UNMASKED = 12        # minimum unmasked bytes in a code signature
TRIVIAL_BYTES = (0x00, 0xFF)  # padding-like content
XDATA_REG_END = 0xBFFF       # registers 0x0000-0xBFFF
XDATA_RAM_LO = 0xC900        # RAM 0xC900-0xDFFF
XDATA_RAM_HI = 0xDFFF
XDATA_SPECIAL_LO = 0xFF00    # bank select 0xFFFF and timer regs 0xFFEB/0xFFF4

CONF_UNIQUE = 'unique'
CONF_OTHER_BANK = 'unique-other-bank'
CONF_RELAXED = 'relaxed'
CONF_INFERRED = 'inferred'   # data-context: start extrapolated from seeds; never a patch target
CONF_AMBIGUOUS = 'ambiguous'
CONF_NOT_FOUND = 'not-found'


def is_xdata(imm):
    """True when a 16-bit immediate names an XDATA register/RAM location.

    The brief's ranges are 0x0000-0xBFFF and 0xC900-0xDFFF.  This firmware also
    keeps XDATA control registers at 0xFF00-0xFFFF (bank select 0xFFFF,
    0xFFEB/0xFFF4 timer control), which the notes use as XDATA; that range is
    included so those reads stay as exact anchors instead of being masked.
    """
    return ((0x0000 <= imm <= XDATA_REG_END)
            or (XDATA_RAM_LO <= imm <= XDATA_RAM_HI)
            or (XDATA_SPECIAL_LO <= imm <= 0xFFFF))


def instr_len(opcode):
    return OPS.get(opcode, (None, 1, ''))[1]


def load(path):
    with open(path, 'rb') as fh:
        return fh.read()


def resolve(img, bank, addr):
    if not 0 <= bank < len(img) // BANK_SIZE:
        raise ValueError('bank %02X out of range' % bank)
    if not 0 <= addr < BANK_SIZE:
        raise ValueError('address %04X out of range' % addr)
    return bank * BANK_SIZE + addr


def signature_content_ok(pat, wild):
    """Minimum signature content (unmasked bytes, padding-like fraction).

    A window with fewer than 12 unmasked bytes, or with more than half of those
    bytes 0x00/0xFF, carries too little information to identify an address.
    """
    content = [b for b, w in zip(pat, wild) if not w]
    if len(content) < MIN_SIG_UNMASKED:
        return False
    trivial = sum(1 for b in content if b in TRIVIAL_BYTES)
    return trivial * 2 <= len(content)


def code_signature(img, bank, addr, n_instr, relaxed=False):
    """(pattern, wildcard_flags, byte_length) for n_instr instructions.

    Decoding stops at the source bank boundary: the start address and every
    instruction (opcode plus operands) must satisfy addr + length <= 0x10000.
    """
    base = resolve(img, bank, addr)
    pat = bytearray()
    wild = []
    off = 0
    while n_instr > 0 and off < MAX_DATA_BYTES:
        if addr + off >= BANK_SIZE:
            break
        op = img[base + off]
        ln = instr_len(op)
        if addr + off + ln > BANK_SIZE:      # instruction would cross the bank
            break
        raw = img[base + off:base + off + ln]
        w = [False] * ln
        if op in (0x12, 0x02):                          # LCALL / LJMP
            w[1] = w[2] = True
        elif (op & 0x1F) in (0x01, 0x11):               # AJMP / ACALL
            w[1] = True
        elif op == 0x90:                                # MOV DPTR,#imm16
            if relaxed:
                w[1] = w[2] = True
            else:
                imm = (raw[1] << 8) | raw[2]
                if not is_xdata(imm):
                    w[1] = w[2] = True
        pat.extend(raw)
        wild.extend(w)
        off += ln
        n_instr -= 1
    return bytes(pat), wild, off


def _matches_abs(img, off_abs, pat, wild):
    if off_abs < 0 or off_abs + len(pat) > len(img):
        return False
    for i, want in enumerate(pat):
        if not wild[i] and img[off_abs + i] != want:
            return False
    return True


def _search(img, pat, wild, banks):
    """All (bank, addr) matches, anchored on the first fixed byte."""
    hits = []
    n = len(img)
    patlen = len(pat)
    anchor = None
    for i, w in enumerate(wild):
        if not w:
            anchor = (i, pat[i])
            break
    if anchor is None:
        return hits
    ai, ab = anchor
    an = bytes([ab])
    for bank in banks:
        start = bank * BANK_SIZE
        end = min(start + BANK_SIZE, n) - patlen
        if end < start:
            continue
        pos = start
        while True:
            j = img.find(an, pos + ai, end + ai + 1)
            if j < 0:
                break
            off_abs = j - ai
            if off_abs > end:
                break
            if off_abs >= start and _matches_abs(img, off_abs, pat, wild):
                hits.append((bank, off_abs - start))
            pos = off_abs + 1
    return hits


def _is_padding(img, bank, addr, n=8):
    base = bank * BANK_SIZE + addr
    chunk = img[base:base + n]
    return len(chunk) == n and all(b == 0xFF for b in chunk)


def _code_attempt(img10, img11, bank, addr, relaxed, min_instr):
    """Instruction-window match, source bank first.

    Returns (hit, length, confidence, ambiguity):
      hit        (bank, addr) or None
      confidence 'unique', 'unique-other-bank' or 'relaxed'
      ambiguity  (hits, length) for the longest qualifying window that matched
                 more than one location, or None
    """
    other_banks = [b for b in range(len(img11) // BANK_SIZE) if b != bank]
    ambiguity = None
    scopes = [([bank], CONF_RELAXED if relaxed else CONF_UNIQUE)]
    if not relaxed:
        # Item 4: the relaxed tier is only trusted inside the source bank.
        scopes.append((other_banks, CONF_OTHER_BANK))
    for scope, confidence in scopes:
        if not scope:
            continue
        qualifying = []          # (byte_length, hits) for content-valid windows
        saw_any = False          # any match at any length, content-valid or not
        for n_instr in range(min_instr, MAX_CODE_INSTR + 1):
            pat, wild, blen = code_signature(img10, bank, addr, n_instr, relaxed)
            if blen == 0:
                break            # end of the bank
            hits = _search(img11, pat, wild, scope)
            if hits:
                saw_any = True
            if signature_content_ok(pat, wild):
                qualifying.append((blen, hits))
        winners = [(blen, hits[0]) for blen, hits in qualifying
                   if len(hits) == 1
                   and not _is_padding(img11, hits[0][0], hits[0][1], blen)]
        if winners:
            blen, hit = winners[-1]          # longest qualifying unique window
            return hit, blen, confidence, None
        if saw_any:
            # The source bank has matches but never exactly one: the longest
            # qualifying window with more than one match is the ambiguity.
            multi = [(blen, hits) for blen, hits in qualifying if len(hits) > 1]
            if multi:
                blen, hits = multi[-1]
                ambiguity = (hits, blen)
            return None, 0, None, ambiguity
    return None, 0, None, ambiguity


def _prefix_len(img10, base10, img11, base11, cap):
    n = 0
    while n < cap:
        if base10 + n >= len(img10) or base11 + n >= len(img11):
            break
        # stay inside both source and target bank
        if (base10 + n) // BANK_SIZE != base10 // BANK_SIZE or \
                (base11 + n) // BANK_SIZE != base11 // BANK_SIZE:
            break
        if img10[base10 + n] != img11[base11 + n]:
            break
        n += 1
    return n


def _find_in_banks(img, needle, banks):
    out = []
    for b in banks:
        start = b * BANK_SIZE
        end = start + BANK_SIZE - len(needle)
        pos = start
        while True:
            j = img.find(needle, pos, end + len(needle))
            if j < 0:
                break
            out.append((b, j - start))
            pos = j + 1
    return out


def _data_attempt(img10, img11, bank, addr):
    """Maximal raw-prefix match, source bank first.

    Returns (hit, length, confidence, ambiguity).  A tie between equally long
    prefixes is ambiguous: only a single longest location may be called unique.
    """
    base10 = bank * BANK_SIZE + addr
    seed = img10[base10:base10 + MIN_DATA_BYTES]
    if len(seed) < MIN_DATA_BYTES or addr + MIN_DATA_BYTES > BANK_SIZE:
        return None, 0, None, None
    other_banks = [b for b in range(len(img11) // BANK_SIZE) if b != bank]
    for scope, confidence in (([bank], CONF_UNIQUE),
                              (other_banks, CONF_OTHER_BANK)):
        if not scope:
            continue
        candidates = _find_in_banks(img11, seed, scope)
        if not candidates:
            continue
        ranked = []
        for b, a in candidates:
            ln = _prefix_len(img10, base10, img11, b * BANK_SIZE + a,
                             MAX_DATA_BYTES)
            ranked.append((ln, b, a))
        best = max(r[0] for r in ranked)
        winners = [(b, a) for ln, b, a in ranked if ln == best]
        if best < MIN_DATA_BYTES or len(winners) != 1:
            return None, best, None, (winners[:4], best)
        b, a = winners[0]
        if _is_padding(img11, b, a, best):
            return None, best, None, None
        return (b, a), best, confidence, None
    return None, 0, None, None


def _data_context(img10, img11, bank, addr):
    """Map a table whose leading pointer bytes changed (seed shifted, then back up).

    Only accepted when at least MIN_CONTEXT_SEEDS independent, non-overlapping
    (>= 8 byte) unique seeds agree on the same delta; a single seed is not
    enough.
    """
    base10 = bank * BANK_SIZE + addr
    agreeing = {}                      # delta -> [seed offsets]
    for k in range(MIN_CONTEXT_SKIP, MAX_CONTEXT_SKIP + 1):
        seed = img10[base10 + k:base10 + k + MIN_DATA_BYTES]
        if len(seed) < MIN_DATA_BYTES:
            break
        hits = _find_in_banks(img11, seed, [bank])
        if len(hits) != 1 or hits[0][1] < addr + k:
            continue
        agreeing.setdefault(hits[0][1] - (addr + k), []).append(k)
    best = None
    for delta, offsets in agreeing.items():
        if len(offsets) < MIN_CONTEXT_SEEDS:
            continue
        first = min(offsets)
        partners = [k for k in offsets if k - first >= MIN_DATA_BYTES]
        if not partners:               # every agreeing seed overlaps the first
            continue
        length = max(partners) + MIN_DATA_BYTES
        if best is None or length > best[1]:
            best = ((bank, addr + delta), length)
    if best is None:
        return None, 0
    return best


def map_address(img10, img11, bank, addr):
    """Map one BB:AAAA.

    Returns dict(bank, addr, confidence, length, method, candidates, reason,
    align_off).
    """
    base10 = resolve(img10, bank, addr)
    if _is_padding(img10, bank, addr):
        return dict(bank=None, addr=None, confidence=CONF_NOT_FOUND, length=0,
                    method='-', candidates=[], reason='F10 is 0xFF padding here',
                    align_off=0)

    last_ambiguity = None

    # 1. Instruction-aligned signature: strict (source bank, then other banks).
    hit, ln, conf, ambiguity = _code_attempt(
        img10, img11, bank, addr, False, MIN_CODE_INSTR)
    if hit:
        return dict(bank=hit[0], addr=hit[1], confidence=conf, length=ln,
                    method='code', candidates=[], reason='', align_off=0)
    if ambiguity:
        last_ambiguity = (ambiguity, 'code')

    # 2. Relaxed tier: every MOV DPTR immediate masked, source bank only.
    hit, ln, conf, ambiguity = _code_attempt(
        img10, img11, bank, addr, True, MIN_RELAXED_INSTR)
    if hit:
        return dict(bank=hit[0], addr=hit[1], confidence=conf, length=ln,
                    method='code-relaxed', candidates=[], reason='', align_off=0)
    if ambiguity and last_ambiguity is None:
        last_ambiguity = (ambiguity, 'code-relaxed')

    # 3. Raw data signature, source bank first.
    hit, ln, conf, ambiguity = _data_attempt(img10, img11, bank, addr)
    if hit:
        return dict(bank=hit[0], addr=hit[1], confidence=conf, length=ln,
                    method='data', candidates=[], reason='', align_off=0)
    if ambiguity and last_ambiguity is None:
        last_ambiguity = (ambiguity, 'data')

    # 4. Unaligned note address: start inside the containing instruction.
    for d in range(1, MAX_UNALIGN + 1):
        if addr - d < 0:
            break
        f10_ln = instr_len(img10[base10 - d])
        if f10_ln <= d:
            break
        for relaxed, min_instr, label in (
                (False, MIN_CODE_INSTR, 'code+off'),
                (True, MIN_RELAXED_INSTR, 'code-relaxed+off')):
            hit, ln, conf, _ = _code_attempt(
                img10, img11, bank, addr - d, relaxed, min_instr)
            if not hit:
                continue
            b, a = hit
            if a + d >= BANK_SIZE or instr_len(img11[b * BANK_SIZE + a]) <= d:
                continue
            return dict(bank=b, addr=a + d, confidence=conf, length=ln,
                        method=label, candidates=[], reason='', align_off=d)

    # 5. Table whose leading pointer bytes changed (two independent seeds).
    hit, ln = _data_context(img10, img11, bank, addr)
    if hit:
        return dict(bank=hit[0], addr=hit[1], confidence=CONF_INFERRED, length=ln,
                    method='data-ctx', candidates=[], reason='', align_off=0)

    if last_ambiguity:
        (hits, ln), method = last_ambiguity
        return dict(bank=None, addr=None, confidence=CONF_AMBIGUOUS, length=ln,
                    method=method, candidates=hits[:4],
                    reason='%d candidates' % len(hits), align_off=0)
    return dict(bank=None, addr=None, confidence=CONF_NOT_FOUND, length=0,
                method='-', candidates=[], reason='no matching signature',
                align_off=0)


def parse_addr(text):
    m = re.fullmatch(r'([0-9A-Fa-f]{1,2}):([0-9A-Fa-f]{4})', text.strip())
    if not m:
        raise ValueError('bad address %r (want BB:AAAA)' % text)
    return int(m.group(1), 16), int(m.group(2), 16)


def format_result(text, res):
    bank, addr = parse_addr(text)
    head = '%02X:%04X ->' % (bank, addr)
    if res['confidence'] in (CONF_UNIQUE, CONF_OTHER_BANK, CONF_RELAXED):
        return '%s %02X:%04X  confidence=%-16s len=%-4d method=%s' % (
            head, res['bank'], res['addr'], res['confidence'], res['length'],
            res['method'])
    if res['confidence'] == CONF_AMBIGUOUS:
        cands = ' '.join('%02X:%04X' % (b, a) for b, a in res['candidates'])
        return '%s ambiguous     confidence=ambiguous len=%-4d candidates=%s' % (
            head, res['length'], cands)
    return '%s not-found     confidence=not-found reason=%s' % (
        head, res['reason'])


def main(argv):
    if len(argv) < 4:
        sys.stderr.write('usage: %s F10 F11 BB:AAAA [...]\n' % os.path.basename(argv[0]))
        return 2
    img10 = load(argv[1])
    img11 = load(argv[2])
    rc = 0
    for text in argv[3:]:
        try:
            res = map_address(img10, img11, *parse_addr(text))
        except ValueError as exc:
            print('%s -> error: %s' % (text.upper(), exc))
            rc = 1
            continue
        print(format_result(text, res))
        if res['confidence'] != CONF_UNIQUE:
            rc = 1
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv))
