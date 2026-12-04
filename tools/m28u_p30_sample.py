#!/usr/bin/env python3
"""Sample the RTD2718QD off-line measure block (page 0x30) repeatedly in one ISP session.

Purpose: check whether the VS period (lines per frame) follows the live frame rate (VRR/LFC).
Reuses m28u_measure_probe.WriteGuard; the only scaler register written is 0x3002 (pop-up bit6,
other bits kept), plus the page select 0x9F. MCU is halted during sampling; resume in finally.

usage: m28u_p30_sample.py BUS OUT.json [--seconds S] [--interval MS]
Frame rate = MEAS_CLK / (hs_period * vs_period); MEAS_CLK is not assumed here (raw counts stored).
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m28u_measure_probe as P  # noqa: E402

P.WRITABLE_SCALER_REGS = frozenset({(0x30, 0x02)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bus", type=int)
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--interval", type=int, default=0, help="extra ms between samples")
    a = ap.parse_args()
    if os.path.exists(a.out):
        ap.error("%s exists; refusing to overwrite" % a.out)
    isp = P.WriteGuard(P.make_isp(a.bus))
    res = {"tool": "m28u_p30_sample", "samples": []}
    isp.write(P.ISP_CTL_REG, P.ISP_CTL_ENTER)
    try:
        if not isp.read(P.ISP_CTL_REG) & 0x80:
            res["error"] = "ISP not enabled"
            return 3
        t0 = time.time()
        while time.time() - t0 < a.seconds:
            P.select_page(isp, 0x30)
            ctl = P.read_index(isp, 0x02)
            isp.write(P.ISP_INDEX_REG, 0x02)
            isp.write(P.ISP_DATA_REG, ctl | 0x40)
            r = {i: P.read_index(isp, i) for i in (0x03, 0x05, 0x06, 0x08, 0x09)}
            hs = ((r[0x05] & 0x1F) << 8 | r[0x06]) + 1
            vs = ((r[0x08] & 0x3F) << 8 | r[0x09]) + 1
            res["samples"].append({"t": round(time.time() - t0, 3), "ctl": ctl, "err": r[0x03],
                                   "hs": hs, "vs": vs})
            if a.interval:
                time.sleep(a.interval / 1000)
    finally:
        try:
            isp.write(P.ISP_RESUME_REG, P.ISP_RESUME_VAL)
        except OSError:
            pass
        with open(a.out, "x") as f:
            json.dump(res, f, indent=1)
    vs = [s["vs"] for s in res["samples"]]
    hs = [s["hs"] for s in res["samples"]]
    print("samples %d  hs %s..%s  vs %s..%s  distinct vs %d" % (
        len(vs), min(hs, default=None), max(hs, default=None), min(vs, default=None),
        max(vs, default=None), len(set(vs))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
