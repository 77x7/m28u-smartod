#!/usr/bin/env python3
"""Read-only: JEDEC + GD25Q32C status registers SR1/SR2/SR3 over DDC ISP, then resume.

Engine sequence from tools/awto-ddc/scripts/rtd_flash_sector.py:158-165 (common(), T_READ=2):
0x60 <- (2<<5)|(nr<<1), 0x61 <- opcode, 0x60 <- that|1, poll 0x60 bit0, read 0x67..
Only opcodes 0x9F, 0x05, 0x35, 0x15 (all reads) are allowed.

usage: m28u_flash_status.py BUS
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "awto-ddc" / "scripts"))
import rtd_proto  # noqa: E402
import rtd_isp_probe as probe  # noqa: E402

READ_OPS = {0x9F: 3, 0x05: 1, 0x35: 1, 0x15: 1}


def spi_read(isp, op):
    nr = READ_OPS[op]
    v = (2 << 5) | (nr << 1)
    isp.write(0x60, v)
    isp.write(0x61, op)
    isp.write(0x60, v | 1)
    for _ in range(20):
        if not isp.read(0x60) & 1:
            return bytes(isp.read(r) for r in (0x67, 0x68, 0x69)[:nr])
    raise TimeoutError("SPI busy, op 0x%02X" % op)


def main():
    bus = int(sys.argv[1])
    probe.LOG = rtd_proto.setup_logs("m28u_flash_status").main
    isp = probe.Isp(bus)
    isp.write(0x6F, 0x80)
    try:
        if not isp.read(0x6F) & 0x80:
            print("ISP not enabled")
            return 3
        jid = spi_read(isp, 0x9F)
        sr1, sr2, sr3 = (spi_read(isp, op)[0] for op in (0x05, 0x35, 0x15))
        print("JEDEC %s  SR1 0x%02X  SR2 0x%02X  SR3 0x%02X" % (jid.hex(), sr1, sr2, sr3))
        print("SR1: WIP=%d WEL=%d BP0-4=0x%02X SRP0=%d" % (sr1 & 1, sr1 >> 1 & 1, sr1 >> 2 & 0x1F, sr1 >> 7))
        print("SR2: SRP1=%d QE=%d LB=0x%X CMP=%d SUS=%d" % (sr2 & 1, sr2 >> 1 & 1, sr2 >> 2 & 0xF, sr2 >> 6 & 1, sr2 >> 7))
    finally:
        try:
            isp.write(0xEE, 0x02)
        except OSError:
            pass
        print("resumed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
