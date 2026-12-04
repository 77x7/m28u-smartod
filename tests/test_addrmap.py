#!/usr/bin/env python3
"""Tests for tools/addrmap.py against the real M28U F10/F11 images.

Run: python3 -I -m unittest discover -s tests -v
"""
import hashlib
import importlib.util
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'tools', 'addrmap.py')

F10_SHA = 'cfdfd5dc5c96208c6f98ca23e444a50f6c4a4cd60c742157df4e1d399c1a4381'
F11_SHA = '1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0'


def find_image(name, env, fallback):
    for path in (os.environ.get(env), os.path.join(ROOT, 'firmware', name), fallback):
        if path and os.path.isfile(path):
            return path
    return None


F10 = find_image('M28U_F10_stock_from_gzf.bin', 'F10_BIN',
                 '~/Projects/m28u-smartod/firmware/M28U_F10_stock_from_gzf.bin')
F11 = find_image('M28U_F11_stock.bin', 'F11_BIN',
                 '~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin')

# (F10 address, expected F11 address) — the eleven required oracle pairs.
# Every one of them must map `unique` to exactly the stated F11 address.
ORACLES = [
    ('0D:EE26', '0D:EE3E'),   # Smart OD thresholds
    ('0D:EDEC', '0D:EE04'),   # gain-table copy / Smart OD entry
    ('0D:6589', '0D:65A1'),   # gain table 00 10 08 10 94
    ('0D:56FF', '0D:5717'),   # normal OD LUT
    ('0D:5820', '0D:5838'),   # VRR/FreeSync OD LUT (near-duplicate table)
    ('00:E24A', '00:E1FA'),
    ('13:D881', '13:D844'),
    ('13:FBEB', '13:FC45'),
    ('13:EB57', '13:EC19'),
    ('13:ED16', '13:EDD8'),
    ('08:CFE6', '08:D016'),
]

BANK = 0x10000


def blank_image(banks=2):
    return bytearray(b'\xff' * (banks * BANK))


def put(img, bank, addr, data):
    base = bank * BANK + addr
    end = base + len(data)
    if end > len(img):
        raise AssertionError(
            'write %02X:%04X+%d exceeds the %d-bank image'
            % (bank, addr, len(data), len(img) // BANK))
    img[base:end] = data


def mov_a(*values):
    """MOV A,#imm instructions (opcode 0x74 + one operand byte each)."""
    out = bytearray()
    for v in values:
        out.extend((0x74, v))
    return bytes(out)


def load_module():
    spec = importlib.util.spec_from_file_location('addrmap', TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


@unittest.skipUnless(F10 and F11, 'stock F10/F11 images not present')
class AddrMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert sha256_file(F10) == F10_SHA, 'F10 image has the wrong sha256'
        assert sha256_file(F11) == F11_SHA, 'F11 image has the wrong sha256'
        cls.m = load_module()
        cls.f10 = cls.m.load(F10)
        cls.f11 = cls.m.load(F11)

    def map(self, text):
        bank, addr = self.m.parse_addr(text)
        return self.m.map_address(self.f10, self.f11, bank, addr)

    # -- the required oracle pairs --------------------------------------
    def test_oracle_pairs(self):
        for src, want in ORACLES:
            with self.subTest(src=src):
                res = self.map(src)
                self.assertEqual(res['confidence'], 'unique')
                self.assertEqual('%02X:%04X' % (res['bank'], res['addr']), want)
                self.assertGreater(res['length'], 0)

    def test_vrr_lut_is_not_confused_with_normal_lut(self):
        # The two LUTs are byte-identical through byte 285 of 289.
        res = self.map('0D:5820')
        self.assertEqual('%02X:%04X' % (res['bank'], res['addr']), '0D:5838')
        self.assertNotEqual('%02X:%04X' % (res['bank'], res['addr']), '0D:5717')
        self.assertGreater(res['length'], 285)

    # -- masking rules --------------------------------------------------
    def test_lcall_target_is_masked(self):
        pat, wild, _ = self.m.code_signature(self.f10, 0x0D, 0xEDFC, 1)
        self.assertEqual(pat.hex(), '123759')
        self.assertEqual(wild, [False, True, True])

    def test_ljmp_target_is_masked(self):
        pat, wild, _ = self.m.code_signature(self.f10, 0x01, 0xDD8E, 1)
        self.assertEqual(pat.hex(), '02de09')
        self.assertEqual(wild, [False, True, True])

    def test_mov_dptr_xdata_immediate_is_kept(self):
        pat, wild, _ = self.m.code_signature(self.f10, 0x0D, 0xEE1E, 1)
        self.assertEqual(pat.hex(), '90c9e9')
        self.assertEqual(wild, [False, False, False])

    def test_mov_dptr_code_immediate_is_masked(self):
        pat, wild, _ = self.m.code_signature(self.f10, 0x00, 0x02D2, 1)
        self.assertEqual(pat.hex(), '90fe3b')
        self.assertEqual(wild, [False, True, True])

    def test_mov_dptr_special_xdata_is_kept(self):
        # 0xFFEB is an XDATA timer register in this firmware.
        pat, wild, _ = self.m.code_signature(self.f10, 0x00, 0x53B1, 1)
        self.assertEqual(pat.hex(), '90ffeb')
        self.assertEqual(wild, [False, False, False])

    def test_ajmp_and_acall_low_byte_are_masked(self):
        _, wild_ajmp, _ = self.m.code_signature(self.f10, 0x00, 0x003F, 1)
        _, wild_acall, _ = self.m.code_signature(self.f10, 0x00, 0x0102, 1)
        self.assertEqual(wild_ajmp, [False, True])
        self.assertEqual(wild_acall, [False, True])

    def test_xdata_ranges(self):
        self.assertTrue(self.m.is_xdata(0x03A1))
        self.assertTrue(self.m.is_xdata(0xC9E9))
        self.assertTrue(self.m.is_xdata(0xFFEB))
        self.assertTrue(self.m.is_xdata(0xFFFF))
        self.assertFalse(self.m.is_xdata(0xE000))
        self.assertFalse(self.m.is_xdata(0xFE3B))
        self.assertFalse(self.m.is_xdata(0xC800))

    # -- behaviour on addresses that are not normal code ----------------
    def test_unaligned_note_address_maps_with_offset(self):
        # 05:E04C is the second byte of LCALL 0xCA1A; F11 has LCALL 0xCA32 at 05:E063.
        res = self.map('05:E04C')
        self.assertEqual(res['confidence'], 'unique')
        self.assertEqual('%02X:%04X' % (res['bank'], res['addr']), '05:E064')
        self.assertGreater(res['align_off'], 0)

    def test_stock_padding_is_not_reported_as_code(self):
        # These are 0xFF in stock F10; they only exist in the mod image.
        for src in ('05:FEEE', '14:E000'):
            with self.subTest(src=src):
                res = self.map(src)
                self.assertEqual(res['confidence'], 'not-found')
                self.assertIn('padding', res['reason'])

    def test_common_area_is_unique(self):
        res = self.map('00:0000')
        self.assertEqual(res['confidence'], 'unique')
        self.assertEqual('%02X:%04X' % (res['bank'], res['addr']), '00:0000')

    # -- one test per review finding, on synthetic images -----------------
    def test_same_bank_is_searched_before_other_banks(self):
        """Finding 1: cross-bank is only tried when the source bank has nothing."""
        code = mov_a(0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88)   # 16 bytes
        f10 = blank_image(3)
        f11 = blank_image(3)
        put(f10, 0x01, 0x0100, code)
        put(f11, 0x02, 0x0200, code)                       # long window matches here
        put(f11, 0x01, 0x0300, code[:12] + b'\x74\x99')     # short window, same bank

        res = self.m.map_address(f10, f11, 0x01, 0x0100)
        self.assertEqual(res['confidence'], 'unique')
        self.assertEqual((res['bank'], res['addr']), (0x01, 0x0300))

        # Source bank empty at every length -> other bank, labelled.
        f11b = blank_image(3)
        put(f11b, 0x02, 0x0500, code)
        res = self.m.map_address(f10, f11b, 0x01, 0x0100)
        self.assertEqual(res['confidence'], 'unique-other-bank')
        self.assertEqual((res['bank'], res['addr']), (0x02, 0x0500))

    def test_two_matching_locations_are_ambiguous(self):
        """Finding 2: `unique` needs exactly one location in the searched scope."""
        code = mov_a(0x11, 0x22, 0x33, 0x44, 0x55, 0x66)    # 12 bytes
        f10 = blank_image(2)
        f11 = blank_image(2)
        put(f10, 0x01, 0x0600, code)
        put(f11, 0x01, 0x0700, code + b'\x74\x99')
        put(f11, 0x01, 0x0800, code + b'\x74\x88')
        res = self.m.map_address(f10, f11, 0x01, 0x0600)
        self.assertEqual(res['confidence'], 'ambiguous')
        self.assertEqual({(b, a) for b, a in res['candidates']},
                         {(0x01, 0x0700), (0x01, 0x0800)})

        # The same signature at the same low address in two other banks is two
        # locations: the common-area collapse must not turn it into one.
        f11b = blank_image(4)
        put(f11b, 0x02, 0x0A00, code)
        put(f11b, 0x03, 0x0A00, code)
        res = self.m.map_address(f10, f11b, 0x01, 0x0600)
        self.assertEqual(res['confidence'], 'ambiguous')
        self.assertEqual({(b, a) for b, a in res['candidates']},
                         {(0x02, 0x0A00), (0x03, 0x0A00)})

    def test_minimum_signature_content(self):
        """Finding 3: >= 12 unmasked bytes, at most half of them 0x00/0xFF."""
        f10 = blank_image(2)
        f11 = blank_image(2)
        put(f10, 0x01, 0x0A00, b'\x00' * 32)       # NOP run: all content is 0x00
        put(f11, 0x01, 0x0B00, b'\x00' * 32)
        pat, wild, ln = self.m.code_signature(f10, 0x01, 0x0A00, 20)
        self.assertEqual(ln, 20)
        self.assertFalse(self.m.signature_content_ok(pat, wild))
        hit, _, _, _ = self.m._code_attempt(
            f10, f11, 0x01, 0x0A00, False, self.m.MIN_CODE_INSTR)
        self.assertIsNone(hit)
        res = self.m.map_address(f10, f11, 0x01, 0x0A00)
        if res['confidence'] == 'unique':
            self.assertFalse(res['method'].startswith('code'))

        # Exactly half of twelve unmasked bytes trivial -> accepted.
        f10b = blank_image(1)
        put(f10b, 0x00, 0x0200, mov_a(0x11, 0x00, 0x22, 0x00, 0x33, 0x00))
        pat, wild, _ = self.m.code_signature(f10b, 0x00, 0x0200, 6)
        self.assertTrue(self.m.signature_content_ok(pat, wild))

        # Seven trivial bytes of thirteen -> more than half -> rejected.
        f10c = blank_image(1)
        put(f10c, 0x00, 0x0200,
            mov_a(0x00, 0x00, 0x00, 0x00, 0x00, 0x00) + b'\x00')
        pat, wild, ln = self.m.code_signature(f10c, 0x00, 0x0200, 7)
        self.assertEqual(ln, 13)
        self.assertFalse(self.m.signature_content_ok(pat, wild))

    def test_relaxed_fallback_is_labelled_and_bank_local(self):
        """Finding 4: relaxed results are `relaxed`, and unique in-bank only."""
        tail = mov_a(*range(0x11, 0x1B))                   # 20 bytes, 10 MOVs
        body10 = bytes((0x90, 0xC9, 0xE9)) + tail          # DPTR #0xC9E9 kept
        body11 = bytes((0x90, 0xC9, 0x11)) + tail          # changed in F11
        f10 = blank_image(2)
        f11 = blank_image(2)
        put(f10, 0x01, 0x0C00, body10)
        put(f11, 0x01, 0x0D00, body11)

        res = self.m.map_address(f10, f11, 0x01, 0x0C00)
        self.assertEqual(res['confidence'], 'relaxed')
        self.assertEqual(res['method'], 'code-relaxed')
        self.assertEqual((res['bank'], res['addr']), (0x01, 0x0D00))

        # Two relaxed matches in the source bank: ambiguous, never relaxed.
        put(f11, 0x01, 0x0E00, bytes((0x90, 0xC9, 0x22)) + tail)
        res = self.m.map_address(f10, f11, 0x01, 0x0C00)
        self.assertEqual(res['confidence'], 'ambiguous')
        self.assertEqual(len(res['candidates']), 2)

        # A relaxed match in another bank is not accepted at all.
        f11b = blank_image(3)
        put(f11b, 0x02, 0x0D00, body11)
        res = self.m.map_address(f10, f11b, 0x01, 0x0C00)
        self.assertEqual(res['confidence'], 'not-found')

    def test_data_context_needs_two_agreeing_seeds(self):
        """Finding 5: >= 2 independent non-overlapping seeds, same delta."""
        prefix = bytes((0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0x11, 0x22, 0x33))
        moved = bytes((0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08))
        tail = bytes(range(0x40, 0x58))                    # 24 unchanged bytes

        def images(tail_bytes):
            img10 = blank_image(2)
            img11 = blank_image(2)
            put(img10, 0x01, 0x0D00, prefix + tail_bytes)
            put(img11, 0x01, 0x0E00, moved + tail_bytes)
            # F11 continues with 0x5A so no seed can extend past the tail into
            # the F10 0xFF padding and match by accident.
            put(img11, 0x01, 0x0E00 + 8 + len(tail_bytes), b'\x5a' * 16)
            return img10, img11

        # Every unique seed overlaps the next (offsets 8..12): not found.
        img10, img11 = images(tail[:12])
        res = self.m.map_address(img10, img11, 0x01, 0x0D00)
        self.assertEqual(res['confidence'], 'not-found')

        # Only one seed can be unique at all: not found.
        img10, img11 = images(tail[:8])
        res = self.m.map_address(img10, img11, 0x01, 0x0D00)
        self.assertEqual(res['confidence'], 'not-found')

        # Seeds at k=8 and k=16 are 8 bytes apart and agree on delta 0.
        img10, img11 = images(tail)
        res = self.m.map_address(img10, img11, 0x01, 0x0D00)
        self.assertEqual(res['confidence'], 'inferred')
        self.assertEqual(res['method'], 'data-ctx')
        self.assertEqual((res['bank'], res['addr']), (0x01, 0x0E00))

    def test_instruction_window_stays_inside_source_bank(self):
        """Finding 6: addr + length <= 0x10000 for every decoded byte."""
        f10 = blank_image(3)
        put(f10, 0x01, 0xFFFE, b'\x74\x12')       # MOV A,#0x12: ends at the edge
        put(f10, 0x02, 0x0000, b'\x90\x11\x22')   # must never enter the signature
        pat, _, ln = self.m.code_signature(f10, 0x01, 0xFFFE, 4)
        self.assertEqual(ln, 2)
        self.assertEqual(pat.hex(), '7412')

        # A 3-byte instruction starting at 0xFFFE would cross the edge.
        f10b = blank_image(3)
        put(f10b, 0x01, 0xFFFE, b'\x90\x11')
        put(f10b, 0x02, 0x0000, b'\x22')
        _, _, ln = self.m.code_signature(f10b, 0x01, 0xFFFE, 4)
        self.assertEqual(ln, 0)

        # Last byte of the bank: even its opcode must be dropped.
        f10c = blank_image(3)
        put(f10c, 0x01, 0xFFFF, b'\x74')
        put(f10c, 0x02, 0x0000, b'\x12')
        _, _, ln = self.m.code_signature(f10c, 0x01, 0xFFFF, 4)
        self.assertEqual(ln, 0)

    # -- CLI ------------------------------------------------------------
    def test_cli_output(self):
        proc = subprocess.run(
            [sys.executable, '-I', TOOL, F10, F11, '0D:EE26', '0D:5820',
             '13:FBEB'],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('0D:EE26 -> 0D:EE3E  confidence=unique', proc.stdout)
        self.assertIn('0D:5820 -> 0D:5838  confidence=unique', proc.stdout)
        self.assertIn('13:FBEB -> 13:FC45  confidence=unique', proc.stdout)


if __name__ == '__main__':
    unittest.main()
