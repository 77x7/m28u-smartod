#!/usr/bin/env python3
"""Read-only SPI flash dump of the M28U scaler over DDC ISP (I2C 0x4A).

Uses awto-ddc's Isp/i2cbus classes (tools/awto-ddc/scripts, NVIDIA-safe pacing). Only these ISP
registers are ever written:
  0x6F <- 0x80        enter ISP (halts the scaler MCU; screen goes dark)
  0x60/0x61/0x64-66   SPI engine: opcode 0x9F (JEDEC ID) or 0x03 (READ) + address, go
  0xEE <- 0x02        resume (resets the scaler MCU; monitor reboots)   [skipped with --no-resume]
No erase/program/status-write opcode is ever sent; send_spi() refuses any opcode but 0x03/0x9F.

usage: m28u_isp_dump.py BUS OUT.bin [--start HEX] [--length HEX] [--no-resume]
       m28u_isp_dump.py BUS --resume-only
"""
import argparse
import hashlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m28u_flash_slot as fs  # noqa: E402  (awto-ddc lookup and the M28U EDID check)
sys.path.insert(0, str(fs.awto_scripts()))
import rtd_proto  # noqa: E402
import rtd_isp_probe as probe  # noqa: E402

ALLOWED_SPI_OPS = {0x03, 0x9F}
CHUNK = 1024
POLL_MAX = 20


def send_spi(isp, opcode, addr=None):
    if opcode not in ALLOWED_SPI_OPS:
        raise ValueError("refusing SPI opcode 0x%02X (read-only tool)" % opcode)
    isp.write(0x60, 0x46)
    isp.write(0x61, opcode)
    if addr is not None:
        isp.write(0x64, (addr >> 16) & 0xFF)
        isp.write(0x65, (addr >> 8) & 0xFF)
        isp.write(0x66, addr & 0xFF)
    isp.write(0x60, 0x47)
    for _ in range(POLL_MAX):
        if not isp.read(0x60) & 1:
            return
    raise TimeoutError("SPI engine busy (op 0x%02X addr %s)" % (opcode, addr))


def resume(isp):
    try:
        isp.write(0xEE, 0x02)
    except OSError:
        pass  # expected: scaler resets mid-transfer
    print("resume sent (0xEE <- 0x02); monitor reboots", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bus", type=int)
    ap.add_argument("out", nargs="?")
    ap.add_argument("--start", type=lambda s: int(s, 16), default=0)
    ap.add_argument("--length", type=lambda s: int(s, 16), default=None)
    ap.add_argument("--block", type=int, default=64)
    ap.add_argument("--no-resume", action="store_true",
                    help="leave the MCU halted after the dump (default: resume, the monitor restarts)")
    ap.add_argument("--resume-only", action="store_true")
    a = ap.parse_args()

    fs.check_monitor(a.bus)
    probe.LOG = rtd_proto.setup_logs("m28u_isp_dump").main
    isp = probe.Isp(a.bus)
    if a.resume_only:
        resume(isp)
        return 0
    if not a.out or a.start % CHUNK or CHUNK % a.block:
        ap.error("need OUT; --start must be a multiple of 1024; --block must divide 1024")
    out = Path(a.out)
    if out.exists():
        ap.error("%s exists; refusing to overwrite" % out)

    isp.write(0x6F, 0x80)
    if not isp.read(0x6F) & 0x80:
        print("ISP mode not enabled; aborting", flush=True)
        return 3
    try:
        send_spi(isp, 0x9F)
        jid = bytes(isp.read(r) for r in (0x67, 0x68, 0x69))
        size = 1 << jid[2]
        print("JEDEC %s -> flash size %d bytes" % (jid.hex(), size), flush=True)
        if jid[2] < 16 or jid[2] > 25:
            raise RuntimeError("implausible JEDEC capacity byte 0x%02X" % jid[2])
        length = a.length if a.length is not None else size - a.start
        end = min(size, a.start + length)
        h = hashlib.sha256()
        t0 = time.time()
        with open(out, "xb") as f:
            for addr in range(a.start, end, CHUNK):
                send_spi(isp, 0x03, addr)
                buf = b"".join(isp.read_block(0x70, a.block) for _ in range(CHUNK // a.block))
                f.write(buf)
                f.flush()
                h.update(buf)
                if (addr - a.start) % 0x10000 == 0:
                    el = time.time() - t0
                    print("0x%06X  %.0f s" % (addr, el), flush=True)
        print("done 0x%06X-0x%06X in %.0f s sha256 %s" % (a.start, end, time.time() - t0, h.hexdigest()),
              flush=True)
    finally:
        if not a.no_resume:
            resume(isp)
        else:
            print("monitor left in ISP mode; run --resume-only or power-cycle it", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
