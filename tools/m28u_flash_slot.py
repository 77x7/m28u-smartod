#!/usr/bin/env python3
"""Guarded slot-B SPI writer for the Gigabyte M28U over DDC/ISP. Run with python3 -I.

Chip reference: GigaDevice GD25Q32C Rev. 4.1, Tables 1.0/1.1, §6, §7, §9.7.
https://download.gigadevice.com/Datasheet/DS-00088-GD25Q32C-Rev4.1.pdf
`awto` citations below are under tools/awto-ddc. The reference writer was
exercised on RTD2795. Its external ISP write/FIFO path on RTD2718QD is [H]
(RE_FLASHWP.md §4); the M28U's existing ISP read path has been exercised.
"""

import argparse
import errno
import fcntl
import hashlib
import signal
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKUP_NAME = Path("dumps/M28U_flash_backup_2026-12-04.bin")
BACKUP_SHA = "a12cb3dcf0dec6f95017eb2cfe7503bec3d81dec47e596e7da760bfc6a94fac7"
FLASH_SIZE = 0x400000
SLOT_START, SLOT_END = 0x200000, 0x3B0000
SLOT_SIZE = SLOT_END - SLOT_START
SECTOR, PAGE, READ_WINDOW, BLOCK = 4096, 256, 1024, 128
SECTORS = range(SLOT_START, SLOT_END, SECTOR)
MARKER_SECTOR, MARKER_ADDR = 0x20F000, 0x20F8FE  # RE_BOOTSLOT.md §6
MARKER_OFFSET = MARKER_ADDR - MARKER_SECTOR
MARKER = b"\xaa\x55"
ERASED_SECTOR, ERASED_PAGE = b"\xff" * SECTOR, b"\xff" * PAGE
JEDEC = bytes.fromhex("C8 40 16")
EDID_ADDR = 0x50
MODEL = b"M28U"
VERSION_RE = rb"FW :F\d\d[ \x00]+\d{8}"

WIP, WEL, BP, SRP0 = 0x01, 0x02, 0x7C, 0x80
SRP1, CMP, SUSPENDED = 0x01, 0x40, 0x84
P32 = 0x04  # bit 2 of ISP reg 0xE3 (MCU_FFE3_PORT3_PIN_REG) = WP#
STATUS_OPS = (0x05, 0x35, 0x15)  # datasheet §7.4; RE_FLASHWP.md §3.3
WRITE_STATUS_OPS = (0x01, 0x31)  # datasheet §7.5; RE_FLASHWP.md §2.3/§3.3
FAILURES = (Exception, KeyboardInterrupt)


@dataclass(frozen=True)
class Status:
    sr1: int
    sr2: int
    sr3: int

    def __str__(self):
        return f"SR1=0x{self.sr1:02X} SR2=0x{self.sr2:02X} SR3=0x{self.sr3:02X}"

    @property
    def protection(self):
        """Return the protected half-open address interval (datasheet Tables 1.0/1.1)."""
        bp = (self.sr1 & BP) >> 2
        size_code = bp & 7
        bottom = bool(bp & 8)
        if size_code in (0, 7):
            whole = (size_code == 7) != bool(self.sr2 & CMP)
            return (0, FLASH_SIZE if whole else 0)
        if bp & 16:
            size = SECTOR << min(size_code - 1, 3)
        else:
            size = 0x10000 << (size_code - 1)
        if self.sr2 & CMP:
            size = FLASH_SIZE - size
            bottom = not bottom
        return (0, size) if bottom else (FLASH_SIZE - size, FLASH_SIZE)

    @property
    def status_write(self):
        if self.sr2 & SRP1:
            lock = "one-time lock" if self.sr1 & SRP0 else "power-supply lock-down"
            return f"unavailable ({lock}, SRP1=1)"
        if self.sr1 & SRP0:
            return "conditional (SRP0=1, WP# state unknown, requires successful WRSR read-back)"
        return "available (SRP0=0, SRP1=0)"

    def description(self):
        start, end = self.protection
        area = f"0x{start:06X}-0x{end - 1:06X}" if start != end else "none"
        return (f"{self} BP4..0={(self.sr1 & BP) >> 2:05b} SRP0={int(bool(self.sr1 & SRP0))} "
                f"SRP1={self.sr2 & SRP1} CMP={int(bool(self.sr2 & CMP))}; protected range {area}; "
                f"unprotect without changing WP#: {self.status_write}")


class Flash:
    """Minimal ISP register driver. Only an identified write session enables mutation."""

    def __init__(self, isp, writable=False):
        self.isp = isp
        self.writable = writable
        self.jedec = None

    def enter(self):
        # tools/m28u_isp_dump.py:76-79; awto scripts/rtd_flash_sector.py:837-840.
        self.isp.write(0x6F, 0x80)
        if not self.isp.read(0x6F) & 0x80:
            raise RuntimeError("scaler did not enter ISP mode")

    def resume(self):
        # tools/m28u_isp_dump.py:46-51; awto scripts/rtd_flash_sector.py:865-871.
        try:
            self.isp.write(0xEE, 0x02)
        except OSError as exc:
            if exc.errno != errno.ETIMEDOUT:
                raise
            return "resume sent; transfer timed out during reset"
        return "resume acknowledged"

    def _poll(self, reg, mask, expected, action, timeout=1.5):
        # awto scripts/rtd_flash_sector.py:137-156. Includes paced I2C overhead.
        deadline = time.monotonic() + timeout
        while True:
            value = self.isp.read(reg)
            if value & mask == expected:
                return value
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{action}: register 0x{reg:02X}=0x{value:02X} timed out")

    def _engine_idle(self, action):
        self._poll(0x60, 1, 0, action)

    def _address(self, addr):
        # awto scripts/rtd_flash_sector.py:253-261, 332-337, 356-358, 500-502.
        for reg, value in zip((0x64, 0x65, 0x66), addr.to_bytes(3, "big")):
            self.isp.write(reg, value)

    def _command(self, control, opcode, tx=(), rx=0):
        # awto scripts/rtd_flash_sector.py:158-168, 287 (0x42/43 and 0x46/47).
        self.isp.write(0x60, control)
        self.isp.write(0x61, opcode)
        for reg, value in zip((0x64, 0x65, 0x66), tx):
            self.isp.write(reg, value)
        self.isp.write(0x60, control | 1)
        self._engine_idle(f"SPI opcode 0x{opcode:02X}")
        return bytes(self.isp.read(reg) for reg in range(0x67, 0x67 + rx))

    def identify(self):
        self.jedec = self._command(0x46, 0x9F, rx=3)  # datasheet §7.26 and Table 2
        return self.jedec

    def require_target(self):
        if self.jedec != JEDEC:
            found = self.jedec.hex().upper() if self.jedec is not None else "unread"
            raise RuntimeError(f"JEDEC {found}; expected {JEDEC.hex().upper()} (GD25Q32C)")

    def _require_write(self):
        if not self.writable:
            raise RuntimeError("ISP session is read-only")
        self.require_target()

    def _sr1(self):
        return self._command(0x42, STATUS_OPS[0], rx=1)[0]

    def status(self):
        self.require_target()
        return Status(*(self._command(0x42, op, rx=1)[0] for op in STATUS_OPS))

    def _wait_wip(self, action):
        # awto scripts/rtd_flash_sector.py:246-251; datasheet §6/§7.4. tSE max 500 ms.
        deadline = time.monotonic() + 1.5
        while True:
            sr1 = self._sr1()
            if not sr1 & WIP:
                return sr1
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{action}: flash WIP stayed set")

    def _configure_mutation_engine(self):
        # awto scripts/rtd_flash_sector.py:76-77, 228-231 and 509-511.
        self.isp.write(0x62, 0x06)  # WREN, datasheet §7.1
        self.isp.write(0x6E, 0x05)  # RDSR1, datasheet §7.4

    def write_status(self, index, value):
        self._require_write()
        self._configure_mutation_engine()
        # awto scripts/rtd_flash_sector.py:158-165, 228-231; RE_FLASHWP.md §2.3.
        self._command(0x68, WRITE_STATUS_OPS[index], (value,))
        self._wait_wip(f"WRSR{index + 1}")

    def _write_enable(self):
        # Bare write-after-WREN framing from awto scripts/rtd_flash_sector.py:276-278;
        # the opcode-only 06 is safe even if the engine sends its own WREN too.
        # Avoid the reference's 70/71 + 01 frame: RE_FLASHWP.md §2.3 identifies
        # it as the two-data-byte WRSR frame, an ambiguity we don't need here.
        self._configure_mutation_engine()
        self._command(0x60, 0x06)
        if self._sr1() & (WIP | WEL) != WEL:
            raise RuntimeError("WREN did not leave WIP=0 and WEL=1")

    def _mutation_done(self, action):
        if self._wait_wip(action) & WEL:
            raise RuntimeError(f"{action}: WEL stayed set; flash may have rejected the command")

    @staticmethod
    def _check_write_range(addr, size):
        if addr % size or not SLOT_START <= addr <= SLOT_END - size:
            raise ValueError(f"refusing unaligned/out-of-slot write at 0x{addr:06X} length {size}")

    def erase_sector(self, addr):
        self._check_write_range(addr, SECTOR)
        self._require_write()
        self._write_enable()
        # awto scripts/rtd_flash_sector.py:332-337; datasheet §7.17 (4 KiB, op 0x20).
        self._address(addr)
        self._command(0xB8, 0x20)
        self._mutation_done(f"erase 0x{addr:06X}")

    def program_page(self, addr, data):
        self._check_write_range(addr, PAGE)
        if len(data) != PAGE:
            raise ValueError("page program requires exactly 256 bytes")
        self._require_write()
        self._write_enable()
        # awto scripts/rtd_flash_sector.py:356-359, 477-491, 500-511.
        # GD25Q32C §7.14: 0x02, WEL, 24-bit address, 256 B with no page wrap.
        self.isp.write(0x6D, 0x02)
        self.isp.write(0x71, PAGE - 1)
        self.isp.write(0x66, 0)
        self.isp.write(0x64, addr >> 16)
        self.isp.write(0x65, (addr >> 8) & 0xFF)
        self._poll(0x6F, 0xB0, 0x90, f"page buffer at 0x{addr:06X}")
        for offset in range(0, PAGE, BLOCK):
            self.isp.write_block(0x70, data[offset:offset + BLOCK])
        ready = self.isp.read(0x6F)
        if ready & 0xA0 != 0x80:
            raise RuntimeError(f"page 0x{addr:06X}: ISP disabled or program engine busy")
        self.isp.write(0x6F, ready | 0x20)
        self._poll(0x6F, 0x20, 0, f"program 0x{addr:06X}")
        self._mutation_done(f"program 0x{addr:06X}")

    def read_sector(self, addr):
        if addr % SECTOR or not SLOT_START <= addr <= SLOT_END - SECTOR:
            raise ValueError(f"invalid slot-B sector address 0x{addr:06X}")
        self.require_target()
        # tools/m28u_isp_dump.py:30-42, 92-94; awto scripts/rtd_flash_sector.py:253-262.
        # The ISP FIFO uses 1 KiB windows and 128 B reads; GD25Q32C READ is §7.6.
        result = bytearray()
        for start in range(addr, addr + SECTOR, READ_WINDOW):
            self._command(0x46, 0x03, start.to_bytes(3, "big"))
            for _ in range(READ_WINDOW // BLOCK):
                data = self.isp.read_block(0x70, BLOCK)
                if len(data) != BLOCK:
                    raise OSError(f"short read at 0x{addr + len(result):06X}")
                result.extend(data)
        return bytes(result)

    def settle(self):
        self._engine_idle("cleanup command engine")
        self._poll(0x6F, 0xA0, 0x80, "cleanup page engine")
        self._wait_wip("cleanup")

    def clear_wel(self):
        self._require_write()
        # Same bare write-after-WREN frame as awto scripts/rtd_flash_sector.py:276-278;
        # immediately issuing WRDI (GD25Q32C §7.2) clears a stranded WEL.
        self._configure_mutation_engine()
        self._command(0x60, 0x04)
        if self._sr1() & (WEL | WIP):
            raise RuntimeError("WRDI did not clear WEL")


def sector(data, addr):
    offset = addr - SLOT_START
    return data[offset:offset + SECTOR]


def marker_bytes(data):
    return data[MARKER_OFFSET:MARKER_OFFSET + len(MARKER)]


def checked_slots(before, image):
    for name, data in (("backup slot B", before), ("IMAGE", image)):
        if len(data) != SLOT_SIZE or marker_bytes(sector(data, MARKER_SECTOR)) != MARKER:
            raise ValueError(f"{name} must be 0x{SLOT_SIZE:X} bytes and contain AA 55 at offset 0xF8FE")


def changed_sectors(before, image):
    checked_slots(before, image)
    changed = [addr for addr in SECTORS if sector(before, addr) != sector(image, addr)]
    if changed:
        return [MARKER_SECTOR] + [addr for addr in changed if addr != MARKER_SECTOR]
    return []


def without_marker(data):
    return data[:MARKER_OFFSET] + b"\xff\xff" + data[MARKER_OFFSET + len(MARKER):]


def address_ranges(addresses):
    ranges = []
    for addr in sorted(addresses):
        if ranges and addr == ranges[-1][1] + SECTOR:
            ranges[-1] = (ranges[-1][0], addr)
        else:
            ranges.append((addr, addr))
    return ", ".join(f"0x{start:06X}" if start == end else f"0x{start:06X}-0x{end:06X}"
                     for start, end in ranges)


def plan_output(before, image):
    order = changed_sectors(before, image)
    pages = 0
    for addr in order:
        data = sector(image, addr)
        if addr == MARKER_SECTOR:
            data = without_marker(data)
        pages += sum(data[i:i + PAGE] != ERASED_PAGE for i in range(0, SECTOR, PAGE))
    pages += bool(order)  # final marker-only data, in an otherwise 0xFF-filled page
    # 1.06 s/KiB measured by the existing slot reader. Each pass uses full 4 KiB
    # reads. Erase and page figures use the awto NVIDIA 41-48 ms/message range
    # (docs/flash-dp-aux.md:43-50), including WEL/WIP and engine handshakes.
    reads = len(SECTORS) + 3 * len(order) + bool(order)
    read_s = reads * (SECTOR / 1024) * 1.06
    estimate_min = (read_s + 1.65 * pages + 1.6 * len(order)) / 60
    marker_text = "forced rewrite; erased first, signature programmed last" if order else "no rewrite"
    return (f"IMAGE SHA-256 {hashlib.sha256(image).hexdigest()}\n"
            f"Slot B 0x{SLOT_START:06X}-0x{SLOT_END - 1:06X}; {len(order)} sectors to erase/rewrite; "
            f"{pages} page programs\n"
            f"Marker sector 0x{MARKER_SECTOR:06X} ({marker_text})\n"
            f"Other erase sector starts (ascending, 0x1000 stride)\n"
            f"{address_ranges(order[1:]) or 'none'}\n"
            f"Estimated write {estimate_min:.0f} min including {read_s / 60:.0f} min of reads. "
            f"Separate resume-check {SLOT_SIZE / 1024 * 1.06 / 60:.0f} min.")


def check_sector(actual, expected, addr, action):
    if actual != expected:
        offset = next(i for i, (left, right) in enumerate(zip(actual, expected)) if left != right)
        raise RuntimeError(f"{action} at 0x{addr + offset:06X}: "
                           f"read {actual[offset]:02X}, expected {expected[offset]:02X}")


@contextmanager
def isp_session(flash, log):
    # Register bit 7 is also checked by Flash.enter after the command. Check
    # existing ownership here so only a session we started is reset on exit.
    if flash.isp.read(0x6F) & 0x80:
        raise RuntimeError("scaler is already in ISP mode")
    log("enter ISP")
    try:
        flash.enter()
        yield
    finally:
        primary = sys.exception()
        try:
            log(flash.resume())
        except FAILURES as exc:
            if primary is None:
                raise
            primary.add_note(f"resume cleanup: {exc}")


def unprotect(flash, original, log):
    if original.sr2 & SRP1:
        raise RuntimeError(f"status writes {original.status_write}; cannot unprotect")
    wanted = Status(original.sr1 & ~BP, original.sr2 & ~CMP, original.sr3)
    log(f"unprotect from {original} to {wanted}")
    if original.sr2 != wanted.sr2:
        flash.write_status(1, wanted.sr2)
    if original.sr1 != wanted.sr1:
        flash.write_status(0, wanted.sr1)
    got = flash.status()
    log(f"unprotect read-back {got}")
    if got != wanted:
        wp = "; SRP0=1 with WP# low can block WRSR" if original.sr1 & SRP0 else ""
        raise RuntimeError(f"unprotect did not take effect{wp}; got {got}, expected {wanted}; no erase issued")


def restore(flash, original):
    flash.settle()
    current = flash.status()
    if current.sr1 & ~(WEL | WIP) != original.sr1:
        flash.write_status(0, original.sr1)
    if (current.sr2 ^ original.sr2) & CMP:
        # Only CMP was ours to change. Keep current OTP bits and other fields.
        flash.write_status(1, (current.sr2 & ~CMP) | (original.sr2 & CMP))
    if flash.status().sr1 & WEL:
        flash.clear_wel()
    current = flash.status()
    if current != original:
        raise RuntimeError(f"protection restore read-back {current}; expected {original}")
    return f"original protection verified {current}"


def print_states(states, emit):
    groups = {}
    for addr, status in states.items():
        groups.setdefault(status, []).append(addr)
    for status, addresses in groups.items():
        emit(f"{status} ({len(addresses)} sectors) {address_ranges(addresses)}")


def write_slot(isp, before, image, log, emit=print, full_check=True):
    order = changed_sectors(before, image)
    states = dict.fromkeys(SECTORS, "untouched, not read")
    flash = Flash(isp, writable=True)
    original = None
    mutations_possible = False
    active = None
    p3_saved = None

    def mark(addr, state):
        states[addr] = state
        log(f"0x{addr:06X} {state}")

    def compare_before(addr):
        data = flash.read_sector(addr)
        if data != sector(before, addr):
            mark(addr, "untouched, before mismatch")
            check_sector(data, sector(before, addr), addr, "before mismatch")

    def program_sector(addr, data):
        for offset in range(0, SECTOR, PAGE):
            page = data[offset:offset + PAGE]
            if page != ERASED_PAGE:
                log(f"program page 0x{addr + offset:06X}")
                flash.program_page(addr + offset, page)
        check_sector(flash.read_sector(addr), data, addr, "program read-back mismatch")

    def describe_active(addr):
        flash.settle()
        current = flash.read_sector(addr)
        if current == ERASED_SECTOR:
            return "erased, all FF"
        if current == sector(image, addr):
            return "target verified after error"
        if current == sector(before, addr):
            return "before image verified after error"
        if addr == MARKER_SECTOR:
            return f"partial, marker bytes {marker_bytes(current).hex(' ').upper()}"
        return "partial, confirmed by read-back"

    try:
        with isp_session(flash, log):
            try:
                log(f"JEDEC {flash.identify().hex().upper()}")
                flash.require_target()
                original = flash.status()
                log(original.description())
                if original.sr1 & (WIP | WEL) or original.sr2 & SUSPENDED:
                    raise RuntimeError("flash starts busy, write-enabled, or suspended")
                # full_check=False: only the sectors about to change are compared (each one again
                # right before its erase). Use only when slot B was hash-verified as BEFORE already.
                for addr in (SECTORS if full_check else order):
                    compare_before(addr)
                    mark(addr, "untouched, before verified")
                if not order:
                    return

                start, end = original.protection
                # WP# = MCU P3.2, frozen low while halted. ISP reg 0xE3 is MCU_FFE3_PORT3_PIN_REG;
                # setting bit 2 released WP# on the live unit (FINDINGS.md section 14,
                # tools/m28u_wp_probe.py same-sr, 2026-12-04 09:34).
                p3 = isp.read(0xE3)
                if p3 == 0:
                    raise RuntimeError(f"ISP reg 0xE3 = 0x{p3:02X}: unexpected P3 latch; no write issued")
                mutations_possible = True
                if not p3 & P32:
                    p3_saved = p3
                    isp.write(0xE3, p3 | P32)
                    if isp.read(0xE3) != p3 | P32:
                        raise RuntimeError("P3.2 (WP#) did not read back high; no erase issued")
                    log(f"P3.2 raised: 0xE3 0x{p3:02X} -> 0x{p3 | P32:02X}")
                if start != end:
                    unprotect(flash, original, log)

                for addr in order:
                    compare_before(addr)  # immediate per-sector guard, including the marker
                    active = addr
                    mark(addr, "erase started, result unknown")
                    flash.erase_sector(addr)
                    check_sector(flash.read_sector(addr), ERASED_SECTOR, addr, "erase blank check failed")
                    mark(addr, "erased, all FF")
                    if addr != MARKER_SECTOR:
                        mark(addr, "program started, result unknown")
                        program_sector(addr, sector(image, addr))
                        mark(addr, "target verified")
                    active = None

                active = MARKER_SECTOR
                target = sector(image, active)
                mark(active, "program started with marker withheld, result unknown")
                program_sector(active, without_marker(target))
                mark(active, "target verified with marker still FF FF")

                # Commit only the two erased marker bytes. A full aligned PP
                # keeps the reference engine framing. All other bytes on its
                # page receive FF, which clears no bits (no erase is issued).
                commit = bytearray(ERASED_PAGE)
                offset = MARKER_ADDR % PAGE
                commit[offset:offset + len(MARKER)] = MARKER
                mark(active, "marker commit started, result unknown")
                flash.program_page(MARKER_ADDR - offset, commit)
                check_sector(flash.read_sector(active), target, active, "marker commit read-back mismatch")
                mark(active, "target verified, marker AA 55")
                active = None
            except FAILURES as exc:
                if active is not None:
                    try:
                        mark(active, describe_active(active))
                    except FAILURES as diagnostic:
                        exc.add_note(f"sector 0x{active:06X} failure read-back: {diagnostic}")
                raise
            finally:
                if mutations_possible:
                    primary = sys.exception()
                    try:
                        restored = restore(flash, original)
                    except FAILURES as exc:
                        # A lost acknowledgement can land a status write before
                        # raising. Re-read before any cleanup retry. Only
                        # protection cleanup is retried, never an array write.
                        try:
                            exc.add_note(f"cleanup retry: {restore(flash, original)}")
                        except FAILURES as retry:
                            exc.add_note(f"protection cleanup retry failed: {retry}")
                        if primary is None:
                            raise
                        primary.add_note(f"protection cleanup: {exc}")
                        for note in exc.__notes__:
                            primary.add_note(note)
                    else:
                        log(restored)
                    if p3_saved is not None:
                        try:
                            isp.write(0xE3, p3_saved)
                            log(f"P3 restored 0xE3 = 0x{isp.read(0xE3):02X}")
                        except FAILURES as exc:
                            # Benign for the flash (the resume reset reloads P3), but never hide it.
                            if primary is None:
                                raise
                            primary.add_note(f"P3 restore: {exc}")
    finally:
        print_states(states, emit)


def verify_slot(flash, image, log):
    actual = hashlib.sha256()
    for addr in SECTORS:
        actual.update(flash.read_sector(addr))
        if addr % 0x10000 == 0:
            log(f"read-back through 0x{addr + SECTOR - 1:06X}")
    expected = hashlib.sha256(image).hexdigest()
    got = actual.hexdigest()
    log(f"slot B SHA-256 {got}; IMAGE SHA-256 {expected}")
    if got != expected:
        raise RuntimeError(f"slot B SHA-256 {got}; expected {expected}")
    return got


def read_backup(path=None):
    """Slot B of a full 4 MiB dump. Without PATH, the original unit's hash-pinned backup."""
    if path is None:
        path = ROOT / BACKUP_NAME
        if not path.is_file():
            raise ValueError("no backup: pass --backup DUMP (your own full 4 MiB dump) or --before SLOT")
        data = path.read_bytes()
        if len(data) != FLASH_SIZE or hashlib.sha256(data).hexdigest() != BACKUP_SHA:
            raise ValueError(f"{path}: does not match the verified 4 MiB M28U backup hash")
    else:
        data = Path(path).read_bytes()
        if len(data) != FLASH_SIZE:
            raise ValueError(f"{path}: {len(data)} bytes; a full dump is 0x{FLASH_SIZE:X} bytes")
    return data[SLOT_START:SLOT_END]


def slot_versions(dump):
    """Firmware version strings found in slot A and slot B of a full dump, plus the slot-B marker."""
    import re
    if len(dump) != FLASH_SIZE:
        raise ValueError(f"a full dump is 0x{FLASH_SIZE:X} bytes, got 0x{len(dump):X}")
    found = {}
    for name, start in (("A", 0), ("B", SLOT_START)):
        hits = {m.group().replace(b"\x00", b" ").decode("ascii") for m in re.finditer(VERSION_RE, dump[start:start + SLOT_SIZE])}
        found[name] = sorted(" ".join(h.split()) for h in hits)
    return found, dump[MARKER_ADDR:MARKER_ADDR + 2]


def inspect_output(dump):
    found, marker = slot_versions(dump)
    lines = [f"slot A 0x000000: {', '.join(found['A']) or 'no version string'}",
             f"slot B 0x{SLOT_START:06X}: {', '.join(found['B']) or 'no version string'}",
             f"slot B marker at 0x{MARKER_ADDR:06X}: {marker.hex(' ').upper()}"
             + (" (slot A boots slot B)" if marker == MARKER else " (NOT AA 55: slot B is not booted; this tool will refuse)")]
    lines.append("The OSD Information page should show the slot B version. If it shows slot A's, do not write.")
    return "\n".join(lines)


def awto_scripts():
    import os
    for candidate in (os.environ.get("AWTO_DDC"), ROOT / "awto-ddc", ROOT / "tools/awto-ddc"):
        if candidate and (Path(candidate) / "scripts/i2cbus.py").is_file():
            return Path(candidate) / "scripts"
    raise RuntimeError("awto-ddc not found: git clone https://github.com/awto-au/awto-ddc next to this tool "
                       "or set AWTO_DDC=/path/to/awto-ddc")


def check_monitor(bus):
    """Refuse any bus whose EDID (I2C 0x50) does not name an M28U, before any ISP access."""
    sys.path.insert(0, str(awto_scripts()))
    import i2cbus
    with i2cbus.Bus(bus) as b:
        edid = b.read(EDID_ADDR, 0, 128)
    if edid[:8] != bytes.fromhex("00FFFFFFFFFFFF00") or MODEL not in edid:
        raise RuntimeError(f"I2C bus {bus}: EDID does not name a {MODEL.decode()}; wrong bus?")
    return edid


@contextmanager
def open_isp(bus):
    sys.path.insert(0, str(awto_scripts()))
    import i2cbus
    from rtd_isp_probe import ISP_ADDR, Isp

    isp = Isp(bus)
    try:
        # awto scripts/i2cbus.py:85-110, 125-139, 209-214. Retain a >=20 ms
        # pause even if the adapter name is unavailable or the override is low.
        isp.bus.yield_s = max(isp.bus.yield_s, i2cbus.NVIDIA_YIELD_MS / 1000)
        fcntl.flock(isp.bus.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # awto scripts/rtd_flash_sector.py:477-491. One paced message per chunk.
        isp.write_block = lambda reg, data: isp.bus.write(ISP_ADDR, reg, data)
        yield isp
    finally:
        isp.bus.close()


def interrupted(signum, _frame):
    raise KeyboardInterrupt(f"received {signal.Signals(signum).name}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    plan_cmd = commands.add_parser("plan", help="show the offline difference and time estimate")
    plan_cmd.add_argument("image", type=Path)
    plan_cmd.add_argument("--before", type=Path, help="current slot-B image (0x1B0000 bytes)")
    plan_cmd.add_argument("--backup", type=Path, help="your full 4 MiB dump; its slot B is the current contents")
    commands.add_parser("inspect", help="show slot versions and the boot marker of a full dump").add_argument(
        "dump", type=Path)
    commands.add_parser("status", help="read JEDEC and all three status registers").add_argument("bus", type=int)
    write = commands.add_parser("write", help="replace M28U slot B with the requested image")
    write.add_argument("bus", type=int)
    write.add_argument("image", type=Path)
    write.add_argument("--before", type=Path, help="current slot-B image (0x1B0000 bytes)")
    write.add_argument("--backup", type=Path, help="your full 4 MiB dump; its slot B is the current contents")
    write.add_argument("--changed-only", action="store_true",
                       help="pre-check only the sectors to rewrite (slot B already hash-verified as --before)")
    write.add_argument("--i-understand", action="store_true", required=True)
    check = commands.add_parser("resume-check", help="read and hash slot B in a separate ISP session")
    check.add_argument("bus", type=int)
    check.add_argument("image", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            print(inspect_output(args.dump.read_bytes()))
            return 0
        image = args.image.read_bytes() if hasattr(args, "image") else None
        before = None
        if args.command in ("plan", "write"):
            if args.before is not None and args.backup is not None:
                parser.error("give --before or --backup, not both")
            before = args.before.read_bytes() if args.before is not None else read_backup(args.backup)
        if args.command in ("plan", "write"):
            plan = plan_output(before, image)
            if args.command == "plan":
                print(plan)
                return 0
        check_monitor(args.bus)
        if args.command == "resume-check":
            checked_slots(image, image)

        signal.signal(signal.SIGTERM, interrupted)
        log_dir = ROOT / "build" / "flash-logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{args.command}-{time.time_ns()}.log"
        print(f"Log {log_path}", flush=True)
        with log_path.open("x", encoding="utf-8", buffering=1) as fh:
            def log(message):
                print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}", file=fh, flush=True)

            log(f"{args.command} I2C bus {args.bus}")
            if args.command == "write":
                log(plan)
            try:
                with open_isp(args.bus) as isp:
                    if args.command == "write":
                        write_slot(isp, before, image, log, full_check=not args.changed_only)
                    else:
                        flash = Flash(isp)
                        with isp_session(flash, log):
                            jid = f"JEDEC {flash.identify().hex().upper()}"
                            print(jid, flush=True)
                            log(jid)
                            if args.command == "status":
                                description = flash.status().description()
                                print(description, flush=True)
                                log(description)
                            else:
                                got = verify_slot(flash, image, log)
                                print(f"slot B SHA-256 matches IMAGE {got}", flush=True)
            except FAILURES as exc:
                log(f"error {exc}")
                for note in getattr(exc, "__notes__", ()):
                    log(note)
                raise
    except FAILURES as exc:
        message = str(exc) or type(exc).__name__
        print(f"error {message}", file=sys.stderr, flush=True)
        for note in getattr(exc, "__notes__", ()):
            print(note, file=sys.stderr, flush=True)
        return 130 if isinstance(exc, KeyboardInterrupt) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
