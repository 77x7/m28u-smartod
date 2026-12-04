#!/usr/bin/env python3
"""Tests for tools/m28u_measure_probe.py. No hardware: a fake Isp keeps the wire log.

Run: python3 -I -m unittest discover -s tests -v
"""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "m28u_measure_probe.py")

spec = importlib.util.spec_from_file_location("m28u_measure_probe", TOOL)
mp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mp)

F4, F5 = mp.ISP_INDEX_REG, mp.ISP_DATA_REG


class FakeIsp:
    """Minimal RTD scaler: F4 latches the index, F5 reads/writes it; 0x9F selects the page."""

    def __init__(self, page=0x05):
        self.writes = []
        self.reads = []
        self.page = page
        self.index = 0x9F
        self.mem = {}
        self.fail_on_index = None   # raise on the first F5 read of this index

    def write(self, reg, val):
        self.writes.append((reg, val))
        if reg == 0xF4:
            self.index = val
        elif reg == 0xF5:
            if self.index == 0x9F:
                self.page = val
            else:
                self.mem[(self.page, self.index)] = val

    def read(self, reg):
        self.reads.append((reg, self.index))
        if reg == 0x6F:
            return 0x80
        if reg == F5:
            if self.index == self.fail_on_index:
                self.fail_on_index = None
                raise RuntimeError("simulated bus error")
            if self.index == 0x9F:
                return self.page
            return self.mem.get((self.page, self.index), 0)
        raise AssertionError("unexpected read of ISP 0x%02X" % reg)


def armed_fake():
    """Fake with plausible measure-block contents; 0x1602 bit7 clear so one poll suffices."""
    f = FakeIsp()
    m = f.mem
    m[(0x16, 0x01)] = 0x00   # old time_clk_sel
    m[(0x16, 0x02)] = 0x21   # already armed by run()
    m[(0x16, 0x03)] = 0x00
    m[(0x16, 0x05)] = 0x12
    m[(0x16, 0x06)] = 0x34
    m[(0x16, 0x08)] = 0x08
    m[(0x16, 0x09)] = 0x07
    m[(0x16, 0x11)] = 0x08
    m[(0x16, 0x12)] = 0x07
    return f


FIXTURE = os.path.join(ROOT, "tests", "data", "measure_probe_expected_writes.txt")


def expected_writes():
    """Exact ISP wire writes for one full run, frozen from the required sequence.

    Layout of the fixture: enter, page_before read, snapshot (5 page groups), arm,
    read-backs, 10 identical samples, resume. The fixture carries section comments.
    """
    with open(FIXTURE) as f:
        rows = [line.split() for line in f if line.strip() and not line.lstrip().startswith("#")]
        return [(int(reg, 16), int(val, 16)) for reg, val in rows]


class TestMeasureProbe(unittest.TestCase):
    def test_full_run_write_sequence(self):
        fake = armed_fake()
        res = mp.run(fake, 7, sleep=lambda _s: None)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(fake.writes, expected_writes())
        self.assertEqual(res["page_before"], 0x05)
        self.assertFalse(res["summary"]["poll_timeouts"])
        self.assertTrue(res["summary"]["page16_present"])
        self.assertEqual(res["summary"]["hs_periods"], [4661] * mp.SAMPLES)
        self.assertEqual(res["summary"]["vs_periods"], [2056] * mp.SAMPLES)
        self.assertEqual(res["summary"]["vs_period_d"], [2055] * mp.SAMPLES)

    def test_disallowed_write_raises_before_bus(self):
        fake = FakeIsp()
        g = mp.WriteGuard(fake)
        with self.assertRaises(mp.ProbeSafetyError):
            g.write(0x60, 0x46)            # SPI engine
        self.assertEqual(fake.writes, [])
        with self.assertRaises(mp.ProbeSafetyError):
            g.write(0x6F, 0x81)            # bad enter value
        self.assertEqual(fake.writes, [])
        with self.assertRaises(mp.ProbeSafetyError):
            g.read(0x60)                   # no ISP 0x60-0x6E access, not even a read

        # A syntactically valid path, but F5 would write a non-allowlisted scaler register.
        g.write(F4, 0x9F)
        g.write(F5, 0x16)
        g.write(F4, 0x05)
        sent = list(fake.writes)
        with self.assertRaises(mp.ProbeSafetyError):
            g.write(F5, 0x55)
        self.assertEqual(fake.writes, sent)
        # And 0x1601 is only writable in page 0x16.
        g2 = mp.WriteGuard(FakeIsp())
        g2.write(F4, 0x9F)
        g2.write(F5, 0x30)
        g2.write(F4, 0x01)
        sent = list(g2._isp.writes)
        with self.assertRaises(mp.ProbeSafetyError):
            g2.write(F5, 0xC0)
        self.assertEqual(g2._isp.writes, sent)

    def test_resume_after_mid_run_exception(self):
        fake = armed_fake()
        fake.fail_on_index = 0x01        # blow up on the first arm read
        res = mp.run(fake, 7, sleep=lambda _s: None)
        self.assertFalse(res["ok"])
        self.assertIn("simulated bus error", res["error"])
        self.assertTrue(res["resumed"])
        self.assertEqual(fake.writes[-1], (0xEE, 0x02))

    def test_resume_oserror_is_expected(self):
        class ResetBus(FakeIsp):
            def write(self, reg, val):
                if reg == 0xEE:
                    raise OSError(110, "connection timed out")
                super().write(reg, val)

        fake = ResetBus()
        fake.fail_on_index = 0x01
        res = mp.run(fake, 7, sleep=lambda _s: None)
        self.assertFalse(res["ok"])
        self.assertTrue(res["resumed"])

    def test_period_decode(self):
        self.assertEqual(mp.decode_periods(0x1F, 0xFF, 0x3F, 0xFF, 0x3F, 0xFF),
                         (8192, 16384, 16383))
        self.assertEqual(mp.decode_periods(0, 0, 0, 0, 0, 0), (1, 1, 0))
        # Only bits [4:0] / [5:0] are high bits: 0xE5/0xC7 must not leak above bit 4 / 5.
        self.assertEqual(mp.decode_periods(0xE0 | 0x03, 0x02, 0xC0 | 0x02, 0x04, 0xC0 | 0x01, 0x00),
                         (0x0302 + 1, 0x0204 + 1, 0x0100))


if __name__ == "__main__":
    unittest.main()
