#!/usr/bin/env python3
"""One-shot probe of the RTD2718QD on-line measure block (scaler page 0x16).

Answers two questions with a single ISP session and writes the result as JSON:
  * does the page-0x16 on-line measure block exist (writes read back)?
  * if so, what HS/VS periods does one-frame/continuous measurement report?

usage: m28u_measure_probe.py BUS OUT.json

Only these scaler registers are ever written (see WriteGuard):
  0x9F             page select
  0x1601 / 0x1602  measure control (arm / pop-up)
through the ISP window used by tools/awto-ddc/scripts/rtd_scaler.py:33-37
  `wr(r, v)` = ISP 0xF4 <- r (index), ISP 0xF5 <- v, after selecting the page with
  ISP 0xF4 <- 0x9F, ISP 0xF5 <- page (tools/awto-ddc/docs/flash-unprotect.md:14
  `F4<-9F, F5<-page, F4<-reg, F5<-val`).
ISP control writes are limited to 0x6F <- 0x80 (enter), 0xF4/0xF5 (window),
0xEE <- 0x02 (resume). No SPI flash opcode is sent and no ISP register 0x60-0x6E
is touched (the guard rejects such a write before it reaches the bus).

Register meanings: notes/RE_VRR.md 1.1 (page 0x16, bits 7/6/5/0 on 0x1602).
"""
import argparse
import json
import sys
import time
from pathlib import Path

AWTO = Path(__file__).resolve().parent / "awto-ddc" / "scripts"

ISP_ADDR = 0x4A                # rtd_isp_probe.ISP_ADDR; kept local so tests need no awto tree
ISP_CTL_REG = 0x6F
ISP_CTL_ENTER = 0x80
ISP_RESUME_REG = 0xEE
ISP_RESUME_VAL = 0x02
ISP_INDEX_REG = 0xF4
ISP_DATA_REG = 0xF5

SCALER_PAGE_REG = 0x9F
# Pages this probe reads: 0x16/0x30 measure, 0x40/0x01/0x80 clock selects.
ALLOWED_PAGES = frozenset({0x01, 0x16, 0x30, 0x40, 0x80})
# (page, index) pairs the probe may WRITE. Page 0x16 measure control only.
WRITABLE_SCALER_REGS = frozenset({(0x16, 0x01), (0x16, 0x02)})
# ISP F4 values used: page select, snapshot indices 0x00-0x1F, page 0x01 index 0xE5.
ALLOWED_INDEXES = frozenset({SCALER_PAGE_REG}) | frozenset(range(0x20)) | frozenset({0xE5})

# Snapshot: (page, indices). Read-only.
SNAPSHOT = (
    (0x16, range(0x20)),   # on-line measure block
    (0x30, range(0x20)),   # off-line measure block (same layout)
    (0x40, (0x07,)),       # 0x4007 sync -> measure clock divider
    (0x01, (0xE5,)),       # 0x01E5
    (0x80, (0x06,)),       # 0x8006 GDI clock divider
)

SAMPLES = 10
POLL_MAX = 50
SAMPLE_GAP = 0.1
ERROR_MASK = 0xB0          # 0x1603 bits 7/5/4


class ProbeSafetyError(ValueError):
    """A write/read outside the probe's allowlist; raised before the bus is touched."""


class WriteGuard:
    """Wraps one Isp and enforces the probe's access policy on every transfer.

    Tracks the latched F4 index and the selected page so an ISP F5 data write is only
    accepted when it targets 0x1601/0x1602 on page 0x16. Every rejected call raises
    ProbeSafetyError before the wrapped Isp is used, so no byte reaches the bus.
    """

    def __init__(self, isp):
        self._isp = isp
        self._f4 = None
        self._page = None
        self.writes = []      # (reg, val) accepted, in order

    def read(self, reg):
        if reg not in (ISP_CTL_REG, ISP_DATA_REG):
            raise ProbeSafetyError("refusing to read ISP reg 0x%02X" % reg)
        return self._isp.read(reg)

    def write(self, reg, val):
        if reg == ISP_CTL_REG:
            if val != ISP_CTL_ENTER:
                raise ProbeSafetyError("refusing ISP 0x6F <- 0x%02X (enter is 0x80)" % val)
        elif reg == ISP_RESUME_REG:
            if val != ISP_RESUME_VAL:
                raise ProbeSafetyError("refusing ISP 0xEE <- 0x%02X (resume is 0x02)" % val)
        elif reg == ISP_INDEX_REG:
            if val not in ALLOWED_INDEXES:
                raise ProbeSafetyError("refusing ISP 0xF4 <- 0x%02X (index not allowed)" % val)
        elif reg == ISP_DATA_REG:
            if self._f4 == SCALER_PAGE_REG:
                if val not in ALLOWED_PAGES:
                    raise ProbeSafetyError("refusing page select 0x%02X (page not allowed)" % val)
            elif (self._page, self._f4) not in WRITABLE_SCALER_REGS:
                raise ProbeSafetyError(
                    "refusing scaler write page 0x%02X index 0x%02X"
                    % (self._page or 0, self._f4 if self._f4 is not None else 0))
        else:
            raise ProbeSafetyError("refusing ISP write reg 0x%02X (0x60-0x6E/SPI window banned)" % reg)
        self._isp.write(reg, val)
        self.writes.append((reg, val))
        if reg == ISP_INDEX_REG:
            self._f4 = val
        elif reg == ISP_DATA_REG and self._f4 == SCALER_PAGE_REG:
            self._page = val


def select_page(isp, page):
    isp.write(ISP_INDEX_REG, SCALER_PAGE_REG)
    isp.write(ISP_DATA_REG, page)


def read_index(isp, index):
    """Read a scaler register index in the currently selected page (rtd_scaler.py:33-34)."""
    isp.write(ISP_INDEX_REG, index)
    return isp.read(ISP_DATA_REG)


def read_scaler(isp, page, index):
    select_page(isp, page)
    return read_index(isp, index)


def write_scaler(isp, page, index, val):
    """Write a scaler register (rtd_scaler.py:36-37: F4 <- reg, F5 <- value)."""
    select_page(isp, page)
    isp.write(ISP_INDEX_REG, index)
    isp.write(ISP_DATA_REG, val)


def decode_periods(r05, r06, r08, r09, r11, r12):
    hs = ((r05 & 0x1F) << 8 | r06) + 1
    vs = ((r08 & 0x3F) << 8 | r09) + 1
    vsd = (r11 & 0x3F) << 8 | r12
    return hs, vs, vsd


def run(raw_isp, bus, sleep=time.sleep):
    """Run the whole sequence on an already constructed Isp-like object."""
    isp = WriteGuard(raw_isp)
    result = {
        "tool": "m28u_measure_probe",
        "bus": bus,
        "isp_addr": "0x%02X" % ISP_ADDR,
        "ok": False,
        "snapshot": {},
        "arm": {},
        "samples": [],
    }
    isp.write(ISP_CTL_REG, ISP_CTL_ENTER)
    try:
        v = isp.read(ISP_CTL_REG)
        result["isp_enter_readback"] = v
        if not v & 0x80:
            result["error"] = "ISP mode not enabled (0x6F bit7 clear after 0x80)"
            return result

        # 2. read-only snapshot; 0x9F is the page register, read it before selecting a page
        isp.write(ISP_INDEX_REG, SCALER_PAGE_REG)
        result["page_before"] = isp.read(ISP_DATA_REG)
        snap = {}
        for page, indexes in SNAPSHOT:
            regs = {}
            select_page(isp, page)
            for i in indexes:
                regs["0x%04X" % ((page << 8) | i)] = read_index(isp, i)
            snap["0x%02X" % page] = regs
        result["snapshot"] = snap

        # 3. arm continuous measurement on page 0x16
        old01 = read_scaler(isp, 0x16, 0x01)
        new01 = (old01 & 0x3F) | 0xC0
        write_scaler(isp, 0x16, 0x01, new01)
        write_scaler(isp, 0x16, 0x02, 0x21)
        result["arm"] = {
            "old_1601": old01,
            "written_1601": new01,
            "readback_1601": read_scaler(isp, 0x16, 0x01),
            "readback_1602": read_scaler(isp, 0x16, 0x02),
        }

        # 4. ten samples, ~100 ms apart
        samples = []
        for n in range(SAMPLES):
            select_page(isp, 0x16)
            ctl = 0
            polls = 0
            while polls < POLL_MAX:
                ctl = read_index(isp, 0x02)
                polls += 1
                if not ctl & 0x80:
                    break
            timed_out = bool(ctl & 0x80)
            err = read_index(isp, 0x03)
            isp.write(ISP_INDEX_REG, 0x02)
            isp.write(ISP_DATA_REG, (ctl | 0x40) & 0xFF)
            r05 = read_index(isp, 0x05)
            r06 = read_index(isp, 0x06)
            r08 = read_index(isp, 0x08)
            r09 = read_index(isp, 0x09)
            r11 = read_index(isp, 0x11)
            r12 = read_index(isp, 0x12)
            hs, vs, vsd = decode_periods(r05, r06, r08, r09, r11, r12)
            samples.append({
                "n": n,
                "polls": polls,
                "poll_timeout": timed_out,
                "meas_1602": ctl,
                "error_1603": err,
                "error_flags": bool(err & ERROR_MASK),
                "hs_period": hs,
                "vs_period": vs,
                "vs_period_d": vsd,
                "raw": {"0x1605": r05, "0x1606": r06, "0x1608": r08,
                        "0x1609": r09, "0x1611": r11, "0x1612": r12},
            })
            if n != SAMPLES - 1:
                sleep(SAMPLE_GAP)
        result["samples"] = samples

        rb01 = result["arm"]["readback_1601"]
        rb02 = result["arm"]["readback_1602"]
        result["summary"] = {
            # page 0x16 exists if the arm writes read back (a missing page reads 0x00/0xFF)
            "page16_present": rb01 == new01 and bool(rb02 & 0x20),
            "readback_1601_matches": rb01 == new01,
            "conti_bit_set": bool(rb02 & 0x20),
            "measuring_seen": any(s["polls"] > 1 for s in samples),
            "poll_timeouts": sum(1 for s in samples if s["poll_timeout"]),
            "error_samples": sum(1 for s in samples if s["error_flags"]),
            "hs_periods": [s["hs_period"] for s in samples],
            "vs_periods": [s["vs_period"] for s in samples],
            "vs_period_d": [s["vs_period_d"] for s in samples],
        }
        result["ok"] = True
    except Exception as e:  # noqa: BLE001 - recorded, then resumed
        result["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        try:
            isp.write(ISP_RESUME_REG, ISP_RESUME_VAL)
            result["resumed"] = True
        except OSError:
            # expected: the scaler resets and drops the transfer (rtd_isp_dump.py:48-50)
            result["resumed"] = True
    return result


def make_isp(bus):
    sys.path.insert(0, str(AWTO))
    import rtd_isp_probe as probe  # noqa: PLC0415
    return probe.Isp(bus)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bus", type=int)
    ap.add_argument("out", type=Path)
    a = ap.parse_args(argv)

    if a.out.exists():
        ap.error("%s exists; refusing to overwrite" % a.out)

    sys.path.insert(0, str(AWTO))
    import rtd_isp_probe as probe  # noqa: PLC0415
    import rtd_proto  # noqa: PLC0415
    probe.LOG = rtd_proto.setup_logs("m28u_measure_probe").main
    try:
        isp = make_isp(a.bus)
    except OSError as e:
        res = {"tool": "m28u_measure_probe", "bus": a.bus, "ok": False,
               "error": "open bus: %s" % e, "snapshot": {}, "arm": {}, "samples": []}
    else:
        res = run(isp, a.bus)
    with a.out.open("x") as f:
        json.dump(res, f, indent=2)
        f.write("\n")
    summary = {"ok": res["ok"], "error": res.get("error"),
               "page_before": res.get("page_before"),
               "summary": res.get("summary"), "out": str(a.out)}
    print(json.dumps(summary, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
