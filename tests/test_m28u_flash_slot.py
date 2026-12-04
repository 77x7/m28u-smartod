"""Offline tests at the ISP register boundary. No awto or I2C device is opened."""

import contextlib
import hashlib
import io
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import m28u_flash_slot as writer


class GD25Q32C:
    def __init__(self, contents, status, wp_low):
        self.contents = bytearray(contents)
        self.sr = list(status)
        self.wp_low = wp_low
        self.wel = False
        self.busy = 0
        self.events = []

    def read_status(self, index):
        value = self.sr[index]
        if index == 0:
            value |= (2 if self.wel else 0) | bool(self.busy)
            self.busy = max(0, self.busy - 1)
        return value

    def wren(self):
        if not self.busy:
            self.wel = True

    def write_status(self, index, value):
        if not self.wel or self.busy:
            return
        if self.sr[1] & 1 or (self.sr[0] & 0x80 and self.wp_low):
            self.events.append(("status-blocked", index, value))
            return
        masks = (0xFC, 0x7B, 0x60)
        mask = masks[index]
        if index == 1:
            value |= self.sr[1] & 0x38  # OTP lock bits can only be set
        self.sr[index] = (self.sr[index] & ~mask) | (value & mask)
        self.events.append(("status", index, self.sr[index]))
        self.wel, self.busy = False, 1

    def protected(self, address):
        # Independent implementation of datasheet Tables 1.0 and 1.1.
        bp = (self.sr[0] >> 2) & 31
        code = bp % 8
        sizes_kib = (0, 64, 128, 256, 512, 1024, 2048, 4096)
        if bp >= 16:
            sizes_kib = (0, 4, 8, 16, 32, 32, 32, 4096)
        size = sizes_kib[code] * 1024
        inside = address < size if bp & 8 else address >= 0x400000 - size
        return inside != bool(self.sr[1] & 0x40)

    def erase(self, address):
        self.events.append(("erase", address))
        if self.wel and not self.busy and not self.protected(address):
            base = address & ~0xFFF
            self.contents[base:base + 4096] = b"\xff" * 4096
            self.wel, self.busy = False, 2

    def program(self, address, data):
        self.events.append(("program", address))
        if self.wel and not self.busy and not self.protected(address):
            base = address & ~0xFF
            for i, byte in enumerate(data):
                self.contents[base + ((address + i) & 0xFF)] &= byte
            self.wel, self.busy = False, 1


class FakeIsp:
    """RTD command engine, data FIFO and page SRAM around a GD25Q32C."""

    def __init__(self, contents, status=(0x1C, 0x28, 0x20), wp_low=True, jedec=b"\xc8\x40\x16",
                 wp_on_p32=True):
        self.chip = GD25Q32C(contents, status, wp_low)
        self.jedec = jedec
        self.enabled = False
        self.resumed = False
        self.wp_on_p32 = wp_on_p32  # live unit: ISP reg 0xE3 bit 2 drives WP#
        self.regs = {0xE3: 0xA8 if wp_low else 0xAC}
        self.command_busy = False
        self.program_busy = False
        self.read_pointer = None
        self.window_left = 0
        self.page_buffer = bytearray()
        self.steps = 0
        self.after_io = None
        self.cut_after = None

    def _step(self):
        self.steps += 1
        if self.after_io:
            self.after_io(self)
        if self.steps == self.cut_after:
            raise KeyboardInterrupt(f"cut after I2C step {self.steps}")

    @property
    def address(self):
        return int.from_bytes(bytes(self.regs.get(r, 0) for r in (0x64, 0x65, 0x66)), "big")

    def do_command(self, control, op):
        assert self.regs[0x60] == control & ~1
        flash = self.chip
        if control == 0x43 and op in (0x05, 0x35, 0x15):
            self.regs[0x67] = flash.read_status((0x05, 0x35, 0x15).index(op))
        elif control == 0x47 and op == 0x9F:
            self.regs.update(zip((0x67, 0x68, 0x69), self.jedec))
        elif control == 0x47 and op == 0x03:
            assert not flash.busy
            self.read_pointer = self.address
            self.window_left = 1024
        elif control == 0x61 and op in (0x06, 0x04):
            assert self.regs[0x62] == 0x06
            flash.wren()
            if op == 0x04:
                flash.wel = False
        elif control == 0x69 and op in (0x01, 0x31, 0x11):
            assert self.regs[0x62] == 0x06
            flash.wren()
            flash.write_status((0x01, 0x31, 0x11).index(op), self.regs[0x64])
        elif control == 0xB9 and op == 0x20:
            assert self.regs[0x6E] == 0x05
            flash.erase(self.address)
        else:
            raise AssertionError(f"unexpected SPI frame {control:02x}/{op:02x}")
        self.command_busy = True

    def write(self, reg, value):
        if reg == 0xEE:
            assert value == 0x02
            self.enabled, self.resumed = False, True
        elif reg == 0x6F:
            if value == 0x80:
                self.enabled = True
            else:
                assert self.enabled and value & 0xA0 == 0xA0
                assert not self.program_busy
                assert self.regs[0x6D] == 0x02 and self.regs[0x6E] == 0x05
                assert self.regs[0x62] == 0x06 and self.chip.wel
                assert len(self.page_buffer) == self.regs[0x71] + 1
                self.chip.wren()  # the page engine also issues WREN
                self.chip.program(self.address, self.page_buffer)
                self.program_busy = True
        else:
            assert self.enabled
            assert reg in (0x60, 0x61, 0x62, 0x64, 0x65, 0x66, 0x6D, 0x6E, 0x71, 0xE3)
            if reg == 0xE3 and self.wp_on_p32:
                self.chip.wp_low = not value & 0x04
            if reg == 0x60 and value & 1:
                self.do_command(value, self.regs[0x61])
            if reg == 0x65:
                self.page_buffer.clear()
            self.regs[reg] = value
        self._step()

    def read(self, reg):
        if reg == 0x60:
            value = self.regs[0x60] & 0xFE | self.command_busy
            self.command_busy = False
        elif reg == 0x6F:
            value = 0x80 if self.enabled else 0
            if self.program_busy:
                value |= 0x20
                self.program_busy = False
            elif len(self.page_buffer) < 256:
                value |= 0x10
        else:
            assert reg in (0x67, 0x68, 0x69, 0xE3)
            value = self.regs[reg]
        self._step()
        return value

    def write_block(self, reg, data):
        assert self.enabled and reg == 0x70 and 0 < len(data) <= 128
        self.page_buffer.extend(data)
        assert len(self.page_buffer) <= 256
        self._step()

    def read_block(self, reg, length):
        assert self.enabled and reg == 0x70 and length == 128 and self.window_left >= length
        start = self.read_pointer
        self.read_pointer += length
        self.window_left -= length
        data = bytes(self.chip.contents[start:self.read_pointer])
        self._step()
        return data


def silent(*_args):
    pass


class SlotWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        start, end = writer.SLOT_START, writer.SLOT_END
        cls.start, cls.end = start, end
        full = bytearray(b"\x12" * start + b"\xff" * (end - start) + b"\x34" * (0x400000 - end))
        full[start:start + 5] = b"OLD!!"
        full[writer.MARKER_ADDR:writer.MARKER_ADDR + 2] = b"\xaa\x55"
        full[writer.MARKER_ADDR - 4:writer.MARKER_ADDR] = b"M28U"
        full[end - writer.SECTOR:end - writer.SECTOR + 5] = b"ERASE"
        cls.full = bytes(full)
        cls.before = cls.full[start:end]
        image = bytearray(cls.before)
        image[:5] = b"NEW!!"
        image[-writer.SECTOR:] = writer.ERASED_SECTOR
        cls.image = bytes(image)

    def assert_valid_boot(self, contents):
        if contents[writer.MARKER_ADDR:writer.MARKER_ADDR + 2] == b"\xaa\x55":
            slot = contents[self.start:self.end]
            self.assertTrue(slot == self.before or slot == self.image,
                            "AA 55 present on a mixed/partially programmed slot")

    def assert_full_write(self, full, image, status):
        fake = FakeIsp(full, status=status, wp_low=False)
        writer.write_slot(fake, full[self.start:self.end], image, silent, silent)
        self.assertEqual(fake.chip.contents[:self.start], full[:self.start])
        self.assertEqual(fake.chip.contents[self.start:self.end], image)
        self.assertEqual(fake.chip.contents[self.end:], full[self.end:])
        self.assertEqual(fake.chip.sr, list(status))
        self.assertFalse(fake.chip.wel)
        self.assertTrue(fake.resumed)
        return fake

    def test_full_write_restore_original_and_actuate_marker_last(self):
        fake = self.assert_full_write(self.full, self.image, (0x80, 0x6A, 0x20))
        array_events = [(op, address) for op, address, *_ in fake.chip.events if op in ("erase", "program")]
        self.assertEqual(array_events, [
            ("erase", writer.MARKER_SECTOR), ("erase", self.start), ("program", self.start),
            ("erase", self.end - writer.SECTOR), ("program", writer.MARKER_ADDR & ~0xFF),
            ("program", writer.MARKER_ADDR & ~0xFF),
        ])

    def test_requested_image_against_verified_backup_if_present(self):
        image_path = writer.ROOT / "build/M28U_F11_custom_v2.bin"
        backup_path = writer.ROOT / writer.BACKUP_NAME
        if not image_path.is_file() or not backup_path.is_file():
            self.skipTest("local offline firmware inputs unavailable")
        full, image = backup_path.read_bytes(), image_path.read_bytes()
        self.assertEqual(hashlib.sha256(image).hexdigest(),
                         "227130b8dc5f339c844af3c0c659b298a53ba59c326af4481f8642f73c5dabf7")
        self.assertEqual(writer.read_backup(), full[self.start:self.end])
        fake = self.assert_full_write(full, image, (0xFC, 0x28, 0x20))
        self.assertEqual(hashlib.sha256(fake.chip.contents[self.start:self.end]).digest(),
                         hashlib.sha256(image).digest())

    def test_out_of_slot_alignment_and_length_are_rejected_before_bus(self):
        isp = FakeIsp(self.full)
        flash = writer.Flash(isp, writable=True)
        flash.jedec = writer.JEDEC
        invalid = (-writer.SECTOR, 0, 0x1B0000, self.start - writer.SECTOR,
                   self.start + 1, self.end - 1, self.end, 0x1000000)
        for address in invalid:
            with self.subTest(address=address):
                with self.assertRaises(ValueError):
                    flash.erase_sector(address)
                with self.assertRaises(ValueError):
                    flash.program_page(address, writer.ERASED_PAGE)
        for size in (0, 1, 255, 257):
            with self.assertRaises(ValueError):
                flash.program_page(self.start, b"\xff" * size)
        self.assertEqual(isp.steps, 0)

    def test_late_before_mismatch_aborts_before_status_writes_or_erase(self):
        fake = FakeIsp(self.full)
        fake.chip.contents[self.end - 1] = 0
        mismatch = bytes(fake.chip.contents)
        emitted = []
        with self.assertRaisesRegex(RuntimeError, "before mismatch at 0x3AFFFF"):
            writer.write_slot(fake, self.before, self.image, silent, emitted.append)
        self.assertEqual(fake.chip.contents, mismatch)
        self.assertEqual(fake.chip.events, [])
        self.assertTrue(any("before mismatch (1 sectors) 0x3AF000" in line for line in emitted))
        self.assertTrue(fake.resumed)

    def test_rechecks_before_erase_even_after_successful_preflight(self):
        fake = FakeIsp(self.full)

        def log(message):
            if message == "0x3AF000 untouched, before verified":
                fake.chip.contents[self.end - 1] = 0

        with self.assertRaisesRegex(RuntimeError, "before mismatch at 0x3AFFFF"):
            writer.write_slot(fake, self.before, self.image, log, silent)
        self.assertNotIn(("erase", self.end - writer.SECTOR), fake.chip.events)
        self.assertEqual(fake.chip.contents[writer.MARKER_ADDR:writer.MARKER_ADDR + 2], b"\xff\xff")
        self.assertEqual(fake.chip.sr, [0x1C, 0x28, 0x20])
        self.assertTrue(fake.resumed)

    def test_locked_srp0_and_srp1_abort_before_any_erase(self):
        for status, error in [((0xFC, 0x28, 0x20), "WP# low can block WRSR"),
                              ((0x1C, 0x29, 0x20), "power-supply lock-down"),
                              ((0xFC, 0x29, 0x20), "one-time lock")]:
            with self.subTest(status=status):
                fake = FakeIsp(self.full, status=status, wp_on_p32=False)
                with self.assertRaisesRegex(RuntimeError, error):
                    writer.write_slot(fake, self.before, self.image, silent, silent)
                self.assertEqual(fake.chip.contents, self.full)
                self.assertFalse(any(op == "erase" for op, *_ in fake.chip.events))
                self.assertEqual(fake.chip.sr, list(status))
                self.assertFalse(fake.chip.wel)
                self.assertTrue(fake.resumed)

    def test_p32_releases_wp_and_is_restored(self):
        status = (0xFC, 0x00, 0x20)
        fake = FakeIsp(self.full, status=status)
        writer.write_slot(fake, self.before, self.image, silent, silent)
        image_start = writer.SLOT_START
        self.assertEqual(bytes(fake.chip.contents[image_start:writer.SLOT_END]), self.image)
        self.assertEqual(fake.chip.sr, list(status))
        self.assertEqual(fake.regs[0xE3], 0xA8)
        self.assertTrue(fake.chip.wp_low)
        self.assertTrue(fake.resumed)

    def test_unreadable_p3_aborts_before_any_write(self):
        fake = FakeIsp(self.full, status=(0xFC, 0x00, 0x20))
        fake.regs[0xE3] = 0x00
        with self.assertRaisesRegex(RuntimeError, "unexpected P3 latch"):
            writer.write_slot(fake, self.before, self.image, silent, silent)
        self.assertEqual(fake.chip.contents, self.full)
        self.assertFalse(any(op in ("erase", "program", "status") for op, *_ in fake.chip.events))
        self.assertTrue(fake.resumed)

    def test_wrong_part_is_refused(self):
        fake = FakeIsp(self.full, jedec=b"\xc2\x20\x14")
        with self.assertRaisesRegex(RuntimeError, "JEDEC C22014; expected C84016"):
            writer.write_slot(fake, self.before, self.image, silent, silent)
        self.assertEqual(fake.chip.events, [])
        self.assertTrue(fake.resumed)

    def test_every_isp_transfer_is_an_interruption_boundary(self):
        # Shrink only preflight enumeration to three representative sectors.
        # The full-span and real-image tests above retain all 432 sectors.
        sectors = (self.start, writer.MARKER_SECTOR, self.end - writer.SECTOR)
        status = (0x24, 0x6A, 0x20)  # complementary protection exercises both status writes
        with patch.object(writer, "SECTORS", sectors):
            base = FakeIsp(self.full, status=status)
            # Independently observe each persistent-state transition even when
            # no exception is injected, as if power were lost at that point.
            seen = 0

            def observe(fake):
                nonlocal seen
                if seen != len(fake.chip.events):
                    self.assert_valid_boot(fake.chip.contents)
                    seen = len(fake.chip.events)

            base.after_io = observe
            writer.write_slot(base, self.before, self.image, silent, silent)
            for step in range(1, base.steps + 1):
                with self.subTest(step=step):
                    fake = FakeIsp(self.full, status=status)
                    fake.cut_after = step  # includes acknowledged-but-raised mutations and restore
                    with self.assertRaisesRegex(KeyboardInterrupt, "cut after I2C step"):
                        writer.write_slot(fake, self.before, self.image, silent, silent)
                    self.assert_valid_boot(fake.chip.contents)
                    self.assertEqual(fake.chip.sr, list(status))
                    self.assertFalse(fake.chip.wel)
                    self.assertFalse(fake.enabled)
                    if step != 1:  # first transfer only checked for an existing ISP session
                        self.assertTrue(fake.resumed)

    def test_torn_final_program_cannot_activate_a_partial_image(self):
        marker_page = writer.MARKER_ADDR & ~0xFF
        for mask in (0xFF, 0xEF, 0x00):
            fake = FakeIsp(self.full)
            normal = fake.chip.program

            def tear_at_commit(address, data):
                if address == marker_page and data[-2:] == b"\xaa\x55":
                    # A torn NOR program clears only a subset of requested bits.
                    torn = bytes(byte | mask for byte in data)
                    normal(address, torn)
                    raise OSError("injected torn marker program")
                normal(address, data)

            fake.chip.program = tear_at_commit
            with self.assertRaisesRegex(OSError, "torn marker program"):
                writer.write_slot(fake, self.before, self.image, silent, silent)
            self.assert_valid_boot(fake.chip.contents)
            self.assertEqual(fake.chip.sr, [0x1C, 0x28, 0x20])
            self.assertTrue(fake.resumed)

    def test_verify_failure_restores_protection_and_reports_sectors(self):
        fake = FakeIsp(self.full)
        normal = fake.chip.program

        def corrupt(address, data):
            normal(address, data)
            if address == self.start:
                fake.chip.contents[address] &= 0x0F

        fake.chip.program = corrupt
        output = []
        with self.assertRaisesRegex(RuntimeError, "program read-back mismatch at 0x200000"):
            writer.write_slot(fake, self.before, self.image, silent, output.append)
        self.assertIn("partial, confirmed by read-back (1 sectors) 0x200000", output)
        self.assertIn("erased, all FF (1 sectors) 0x20F000", output)
        self.assertEqual(fake.chip.sr, [0x1C, 0x28, 0x20])
        self.assertTrue(fake.resumed)
        self.assert_valid_boot(fake.chip.contents)

    def test_nor_page_wrap_wel_and_one_way_program(self):
        flash = GD25Q32C(b"\xff" * 0x400000, (0, 0, 0), False)
        flash.program(0x1FF, b"\xaa\x55")
        self.assertEqual(flash.contents[0x1FF], 0xFF)
        flash.wren()
        flash.program(0x1FF, b"\xaa\x55")
        self.assertEqual((flash.contents[0x1FF], flash.contents[0x100]), (0xAA, 0x55))
        self.assertEqual(flash.contents[0x200], 0xFF)
        self.assertEqual(flash.read_status(0), 1)
        flash.wren()
        flash.program(0x1FF, b"\xff\xf0")
        self.assertEqual((flash.contents[0x1FF], flash.contents[0x100]), (0xAA, 0x50))

    def test_status_ranges_match_fake_chip_boundaries(self):
        flash = GD25Q32C(b"\xff" * 0x400000, (0, 0, 0), True)
        for bp in range(32):
            for cmp in (0, 0x40):
                flash.sr[:2] = [bp * 4, cmp]
                start, end = writer.Status(*flash.sr).protection
                for address in range(0, 0x400000, 4096):
                    self.assertEqual(start <= address < end, flash.protected(address))

    def test_status_and_resume_check_use_read_only_sessions(self):
        for command in ("status", "resume-check"):
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
                root = Path(tmp)
                full = self.full[:self.start] + self.image + self.full[self.end:]
                fake = FakeIsp(full)
                args = [command, "7"]
                if command == "resume-check":
                    image_path = root / "image.bin"
                    image_path.write_bytes(self.image)
                    args.append(str(image_path))
                with patch.object(writer, "open_isp", return_value=contextlib.nullcontext(fake)), \
                        patch.object(writer, "ROOT", root), patch.object(writer.signal, "signal"), patch.object(writer, "check_monitor"):
                    self.assertEqual(writer.main(args), 0)
                expected = "matches IMAGE" if command == "resume-check" else "SRP0=0 SRP1=0 CMP=0"
                self.assertIn(expected, out.getvalue())
                self.assertEqual(fake.chip.events, [])
                self.assertTrue(fake.resumed)

    def test_write_cli_requires_acknowledgement_and_logs_the_result(self):
        fake = FakeIsp(self.full)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            image_path = root / "image.bin"
            image_path.write_bytes(self.image)
            args = ["write", "7", str(image_path)]
            with patch.object(writer, "open_isp", return_value=contextlib.nullcontext(fake)) as connect, \
                    patch.object(writer, "ROOT", root), patch.object(writer.signal, "signal"), patch.object(writer, "check_monitor"), \
                    patch.object(writer, "read_backup", return_value=self.before):
                with self.assertRaises(SystemExit):
                    writer.main(args)
                connect.assert_not_called()
                self.assertEqual(writer.main(args + ["--i-understand"]), 0)
                connect.assert_called_once_with(7)
            journal, = (root / "build/flash-logs").glob("write-*.log")
            output = journal.read_text()
            self.assertIn("target verified, marker AA 55", output)
            self.assertIn("original protection verified SR1=0x1C SR2=0x28 SR3=0x20", output)
            self.assertIn("resume acknowledged", output)

    def test_write_cli_before_option_rewrites_from_a_non_backup_slot(self):
        fake = FakeIsp(self.full, status=(0xFC, 0x00, 0x20))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            (root / "image.bin").write_bytes(self.image)
            (root / "before.bin").write_bytes(self.before)
            with patch.object(writer, "open_isp", return_value=contextlib.nullcontext(fake)), \
                    patch.object(writer, "ROOT", root), patch.object(writer.signal, "signal"), patch.object(writer, "check_monitor"), \
                    patch.object(writer, "read_backup", side_effect=AssertionError("backup used")):
                self.assertEqual(writer.main(["write", "7", str(root / "image.bin"), "--before",
                                              str(root / "before.bin"), "--i-understand"]), 0)
                # slot B now holds IMAGE; a --before of the old contents must now be refused
                fake.resumed = False
                self.assertEqual(writer.main(["write", "7", str(root / "before.bin"), "--before",
                                              str(root / "before.bin"), "--i-understand"]), 1)
                self.assertEqual(bytes(fake.chip.contents[writer.SLOT_START:writer.SLOT_END]), self.image)
                # the correct --before reverts it
                self.assertEqual(writer.main(["write", "7", str(root / "before.bin"), "--before",
                                              str(root / "image.bin"), "--i-understand"]), 0)
            self.assertEqual(bytes(fake.chip.contents[writer.SLOT_START:writer.SLOT_END]), self.before)
            self.assertEqual(fake.chip.sr, [0xFC, 0x00, 0x20])

    def test_backup_option_uses_slot_b_of_a_full_dump_and_rejects_partial_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "dump.bin"
            dump.write_bytes(self.full)
            self.assertEqual(writer.read_backup(dump), self.before)
            dump.write_bytes(self.full[:-1])
            with self.assertRaises(ValueError):
                writer.read_backup(dump)

    def test_before_and_backup_together_are_refused_before_bus(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            for name, data in (("image.bin", self.image), ("before.bin", self.before), ("dump.bin", self.full)):
                (root / name).write_bytes(data)
            with patch.object(writer, "open_isp") as connect, patch.object(writer, "check_monitor") as edid:
                with self.assertRaises(SystemExit):
                    writer.main(["write", "3", str(root / "image.bin"), "--before", str(root / "before.bin"),
                                 "--backup", str(root / "dump.bin"), "--i-understand"])
                connect.assert_not_called()
                edid.assert_not_called()

    def test_non_m28u_edid_stops_before_isp(self):
        edid = bytes.fromhex("00FFFFFFFFFFFF00") + b"OTHER MONITOR".ljust(120, b"\0")
        bus = unittest.mock.MagicMock()
        bus.__enter__.return_value.read.return_value = edid
        fake_i2cbus = unittest.mock.MagicMock(Bus=unittest.mock.MagicMock(return_value=bus))
        with patch.dict(sys.modules, {"i2cbus": fake_i2cbus}), patch.object(writer, "awto_scripts", return_value=Path(".")):
            with self.assertRaises(RuntimeError):
                writer.check_monitor(5)
            bus.__enter__.return_value.read.return_value = edid.replace(b"OTHER MONITOR", b"M28U         ")
            self.assertEqual(writer.check_monitor(5)[:8], edid[:8])

    def test_inspect_reports_versions_and_marker(self):
        full = bytearray(self.full)
        full[0x1000:0x1000 + 17] = b"FW :F08     20220301"[:17]
        full[writer.SLOT_START + 0x1000:writer.SLOT_START + 0x1014] = b"FW :F11     20221027"
        out = writer.inspect_output(bytes(full))
        self.assertIn("slot B 0x200000: FW :F11 20221027", out)
        self.assertIn("AA 55 (slot A boots slot B)", out)
        full[writer.MARKER_ADDR:writer.MARKER_ADDR + 2] = b"\xff\xff"
        self.assertIn("NOT AA 55", writer.inspect_output(bytes(full)))


if __name__ == "__main__":
    unittest.main()
