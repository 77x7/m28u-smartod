#!/usr/bin/env python3
"""Probe whether ISP reg 0xE3 (XDATA 0xFFE3 MCU_FFE3_PORT3_PIN_REG) releases flash WP# (P3.2).

ISP slave register N is MCU register 0xFFNN: 0x6F = FF6F PROGRAM_INSTRUCTION (isp_en bit 7),
0xEE = FFEE MCU_CLOCK_CONTROL (sof_rst bit 1). regdb (tools/awto-ddc/re/regmap/regs.tsv):
FFE3 PORT3_PIN_REG, p3[7:0] RW, reset 0xFF. That 0xE3 drives the P3 latch while halted is [H].

  read      enter ISP, read JEDEC, SR1-3, regs 0xE2/0xE3, resume. No writes except ISP enter/resume.
  same-sr   additionally: set 0xE3 bit 2 (P3.2 high), WREN + WRSR1(<current SR1>), i.e. rewrite
            the value already there (flash array untouched), read SR1, put 0xE3 back, clear WEL.
            SR1 0xFE afterwards = WRSR refused (WP# still low); SR1 == old value = WRSR accepted.

usage: python3 -I tools/m28u_wp_probe.py {read|same-sr} 7
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m28u_flash_slot as fs  # noqa: E402

LIVE = fs.Status(0xFC, 0x00, 0x20)


def main():
    mode, bus = sys.argv[1], int(sys.argv[2])
    if mode not in ("read", "same-sr"):
        print(__doc__)
        return 2
    log_dir = fs.ROOT / "build" / "flash-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"wp-probe-{mode}-{time.time_ns()}.log"
    with log_path.open("x", encoding="utf-8", buffering=1) as fh:
        def log(msg):
            line = f"{time.strftime('%H:%M:%S')} {msg}"
            print(line, flush=True)
            print(line, file=fh, flush=True)

        log(f"log {log_path}")
        fs.check_monitor(bus)
        with fs.open_isp(bus) as isp:
            flash = fs.Flash(isp, writable=(mode == "same-sr"))
            with fs.isp_session(flash, log):
                log(f"JEDEC {flash.identify().hex().upper()}")
                flash.require_target()
                st0 = flash.status()
                e2, e3 = isp.read(0xE2), isp.read(0xE3)
                log(f"before: {st0}  E2=0x{e2:02X} E3=0x{e3:02X} (P3.2={e3 >> 2 & 1})")
                if mode == "read":
                    return 0
                if st0 != LIVE:
                    raise RuntimeError(f"status {st0} is not the recorded live {LIVE}; not writing")
                if e3 == 0x00 or e3 & 0x04:
                    raise RuntimeError(f"E3=0x{e3:02X}: unreadable or P3.2 already high; not writing")
                isp.write(0xE3, e3 | 0x04)
                try:
                    log(f"E3 <- 0x{e3 | 0x04:02X}, read back 0x{isp.read(0xE3):02X}")
                    flash.write_status(0, st0.sr1)
                    st1 = flash.status()
                    verdict = "ACCEPTED (WP# released)" if st1 == st0 else "REFUSED" if st1.sr1 == 0xFE else "UNEXPECTED"
                    log(f"after WRSR1(0x{st0.sr1:02X}) with P3.2 high: {st1} -> {verdict}")
                finally:
                    isp.write(0xE3, e3)
                    log(f"E3 restored 0x{e3:02X}, read back 0x{isp.read(0xE3):02X}")
                    if flash.status().sr1 & fs.WEL:
                        flash.clear_wel()
                    log(f"final {flash.status()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
