#!/usr/bin/env python3
"""Tests for tools/m28u_fw.py against the real M28U F10 images."""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "m28u_fw.py")
STOCK = os.path.join(ROOT, "firmware", "M28U_F10_stock_from_gzf.bin")
MOD = os.path.join(ROOT, "firmware", "M28U_F10_mod.bin")

STOCK_SHA = "cfdfd5dc5c96208c6f98ca23e444a50f6c4a4cd60c742157df4e1d399c1a4381"
MOD_SHA = "4e95d6ad2283275bd0477daa6b16d1875a38738792a2d0fbd97e2f5c09cf7278"


def load_module():
    spec = importlib.util.spec_from_file_location("m28u_fw", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args):
    return subprocess.run([sys.executable, "-I", TOOL, *args],
                          capture_output=True, text=True)


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class M28UTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fw = load_module()
        with open(STOCK, "rb") as fh:
            cls.stock = fh.read()
        with open(MOD, "rb") as fh:
            cls.mod = fh.read()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def write_spec(self, spec, name="spec.json"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(spec, fh)
        return path

    # -- info ------------------------------------------------------------
    def test_info_banks_and_versions(self):
        info = self.fw.info_data(self.stock)
        self.assertEqual(info["sha256"], STOCK_SHA)
        self.assertEqual(info["bank_count"], 27)
        self.assertEqual(info["empty_banks"], list(range(0x15, 0x1B)))
        self.assertEqual(info["used_banks"], list(range(0x15)))
        self.assertTrue(info["stub_table"]["ok"])
        texts = [v["text"] for v in info["version_strings"]]
        self.assertIn("FW :F10     20220518", texts)
        scaler = [v["text"] for v in info["scaler_strings"]]
        self.assertTrue(any("GIGABYTE M28U   RTD2718QD" == t for t in scaler))
        # CLI end to end
        proc = run_cli("info", STOCK)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("27 banks", proc.stdout)
        self.assertIn("0x15, 0x16, 0x17, 0x18, 0x19, 0x1A", proc.stdout)
        self.assertIn("FW :F10     20220518", proc.stdout)

    # -- od --------------------------------------------------------------
    def test_od_stock(self):
        od = self.fw.od_data(self.stock)
        addrs = [(lut["bank"], lut["addr"]) for lut in od["luts"]]
        self.assertEqual(addrs, [(0x0D, 0x56FF), (0x0D, 0x5820)])
        for lut in od["luts"]:
            self.assertEqual(len(lut["grid"]), 17)
            for row, values in enumerate(lut["grid"]):
                self.assertEqual(len(values), 17)
                self.assertEqual(values[row], 0)
        self.assertEqual(len(od["smart_od_functions"]), 1)
        fn = od["smart_od_functions"][0]
        self.assertEqual(fn["thresholds"], [1200, 750])
        self.assertEqual(fn["gains"], [0x10, 0x94, 0x10])
        self.assertEqual(len(od["gain_tables"]), 1)
        tab = od["gain_tables"][0]
        self.assertEqual(tab["table"], [0x00, 0x10, 0x08, 0x10, 0x94])

        proc = run_cli("od", STOCK, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual([(x["bank"], x["addr"]) for x in data["luts"]], addrs)
        self.assertEqual(data["gain_tables"][0]["table"],
                         [0x00, 0x10, 0x08, 0x10, 0x94])

    def test_od_mod_same_locations(self):
        od = self.fw.od_data(self.mod)
        addrs = [(lut["bank"], lut["addr"]) for lut in od["luts"]]
        self.assertIn((0x0D, 0x56FF), addrs)
        self.assertIn((0x0D, 0x5820), addrs)
        self.assertEqual(od["smart_od_functions"][0]["gains"], [0x10, 0x94, 0x10])

    # -- diff ------------------------------------------------------------
    def test_diff_three_regions(self):
        runs = self.fw.merged_runs(self.stock, self.mod)
        starts = [self.fw.bank_addr(s) for s, _e in runs]
        self.assertEqual(starts, [(0x05, 0xC50C), (0x05, 0xFEEE), (0x14, 0xE000)])
        self.assertEqual([e - s for s, e in runs], [3, 12, 1649])

        proc = run_cli("diff", STOCK, MOD)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("05:C50C-C50E", proc.stdout)
        self.assertIn("05:FEEE-FEF9", proc.stdout)
        self.assertIn("14:E000-E670", proc.stdout)
        self.assertIn("changed regions: 3", proc.stdout)

    # -- patch refusals ---------------------------------------------------
    def test_patch_refuses_wrong_expect(self):
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [{"bank": 0x0D, "addr": 0x5820,
                         "expect": "00 00 00", "new": "01 01 01",
                         "why": "wrong expect"}],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("expect mismatch", proc.stderr)
        self.assertFalse(os.path.exists(out))

    def test_patch_refuses_overlap(self):
        raw = self.stock[0x05 * 0x10000 + 0xC50C:0x05 * 0x10000 + 0xC50F]
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [
                {"bank": 0x05, "addr": 0xC50C, "expect": raw.hex(),
                 "new": "020000", "why": "first"},
                {"bank": 0x05, "addr": 0xC50D, "expect": raw[1:].hex(),
                 "new": "0000", "why": "second"},
            ],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("overlap", proc.stderr)

    def test_patch_refuses_common_without_flag(self):
        addr = 0x1000
        raw = self.stock[addr:addr + 4]
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [{"bank": 0x00, "addr": addr, "expect": raw.hex(),
                         "new": "00000000", "why": "common write"}],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("common", proc.stderr)

    def test_patch_refuses_bad_base_sha(self):
        spec = self.write_spec({
            "base_sha256": "00" * 32,
            "patches": [{"bank": 0x05, "addr": 0xC50C, "expect": "4403f0",
                         "new": "020000", "why": "x"}],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("base sha256 mismatch", proc.stderr)

    def test_patch_common_with_flag_hits_every_used_bank(self):
        addr = 0x1000
        raw = self.stock[addr:addr + 4]
        new = bytes((b ^ 0xFF) for b in raw)
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [{"bank": 0x00, "addr": addr, "expect": raw.hex(),
                         "new": new.hex(), "why": "common", "common": True}],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(out, "rb") as fh:
            patched = fh.read()
        for bank in range(0x15):
            self.assertEqual(patched[bank * 0x10000 + addr:
                                     bank * 0x10000 + addr + 4], new)
        for bank in range(0x15, 0x1B):
            self.assertEqual(patched[bank * 0x10000 + addr:
                                     bank * 0x10000 + addr + 4],
                             self.stock[bank * 0x10000 + addr:
                                        bank * 0x10000 + addr + 4])
        proc = run_cli("verify-patch", STOCK, out, spec)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_patch_refuses_in_equals_out(self):
        import shutil
        src = os.path.join(self.tmp.name, "in.bin")
        shutil.copyfile(STOCK, src)
        link = os.path.join(self.tmp.name, "link.bin")
        os.link(src, link)
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [{"bank": 0x05, "addr": 0xC50C, "expect": "4403f0",
                         "new": "020000", "why": "x"}],
        })
        for out in (src, link):
            proc = run_cli("patch", src, out, spec)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("same file", proc.stderr)
        self.assertEqual(sha256_file(src), STOCK_SHA)

    def test_patch_common_flag_must_be_bool(self):
        addr = 0x1000
        raw = self.stock[addr:addr + 4]
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [{"bank": 0, "addr": addr, "expect": raw.hex(),
                         "new": "00000000", "common": "false"}],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(os.path.exists(out))

    def test_patch_common_cannot_cross_common_end(self):
        addr = 0x56FE
        raw = self.stock[addr:addr + 4]
        spec = self.write_spec({
            "base_sha256": STOCK_SHA,
            "patches": [{"bank": 0, "addr": addr, "expect": raw.hex(),
                         "new": bytes(b ^ 0xFF for b in raw).hex(),
                         "common": True}],
        })
        out = os.path.join(self.tmp.name, "out.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("outside the common area", proc.stderr)

    def test_range_check_catches_prefix_before_allowed(self):
        before = bytes(16)
        after = bytearray(before)
        after[4] = 1  # not allowed
        after[5] = 1  # allowed
        expanded = [(5, b"\x00", b"\x01", "", "p")]
        bad = self.fw.only_spec_ranges_changed(before, bytes(after), expanded)
        self.assertEqual(len(bad), 1)
        after[4] = 0
        self.assertEqual(
            self.fw.only_spec_ranges_changed(before, bytes(after), expanded), [])

    # -- round trip -------------------------------------------------------
    def test_round_trip_reproduces_mod(self):
        patches = []
        for start, end in self.fw.merged_runs(self.stock, self.mod):
            bank, addr = self.fw.bank_addr(start)
            patches.append({
                "bank": bank,
                "addr": addr,
                "expect": self.stock[start:end].hex(),
                "new": self.mod[start:end].hex(),
                "why": "reproduce mod run at %02X:%04X" % (bank, addr),
            })
        spec = self.write_spec({"base_sha256": STOCK_SHA, "patches": patches})
        out = os.path.join(self.tmp.name, "roundtrip.bin")
        proc = run_cli("patch", STOCK, out, spec)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sha256_file(out), MOD_SHA)
        self.assertIn(MOD_SHA, proc.stdout)

        proc = run_cli("verify-patch", STOCK, out, spec)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("verify-patch: OK", proc.stdout)

        # The supplied stock image must not have been touched.
        self.assertEqual(sha256_file(STOCK), STOCK_SHA)

    def test_round_trip_output_is_byte_identical(self):
        patches = []
        for start, end in self.fw.merged_runs(self.stock, self.mod):
            bank, addr = self.fw.bank_addr(start)
            patches.append({"bank": bank, "addr": addr,
                            "expect": self.stock[start:end].hex(),
                            "new": self.mod[start:end].hex(),
                            "why": "rt"})
        expanded = self.fw.expand_patches(
            {"base_sha256": STOCK_SHA, "patches": patches}, self.stock)
        out = self.fw.apply_expanded(self.stock, expanded)
        self.assertEqual(out, self.mod)


if __name__ == "__main__":
    unittest.main(verbosity=2)
