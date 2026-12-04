"""Run the patched F11 hook in uCsim with a fake two-port AUX register model."""

import argparse
from collections import deque
from pathlib import Path
import re
import subprocess
import tempfile

BASES = (0x6800, 0x6A00, 0x6C00)
PAGE_REGS = (0x9D00, 0x9F00)
SLAVES = (0x62, 0x60)
OUI = bytes.fromhex("38 ec 11")
CALLER = 0x5800


def write_hex(path, segments):
    with path.open("w") as out:
        for addr, code in segments:
            for offset in range(0, len(code), 32):
                chunk = code[offset:offset + 32]
                dest = addr + offset
                record = bytes([len(chunk), dest >> 8, dest & 255, 0]) + chunk
                out.write(":" + (record + bytes([-sum(record) & 255])).hex() + "\n")
        out.write(":00000001ff\n")


class Sim:
    def __init__(self, image):
        self.job = subprocess.Popen(
            ["sdcc-ucsim_51", "-b", "-P", "-c", "-", str(image)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.command("set console interactive on")

    def close(self):
        self.job.terminate()
        self.job.communicate(timeout=5)

    def command(self, cmd):
        self.job.stdin.write((cmd + "\n").encode())
        self.job.stdin.flush()
        out = bytearray()
        while True:
            char = self.job.stdout.read(1)
            if not char:
                raise RuntimeError(f"uCsim console closed after {cmd}: {out!r}")
            if char == b"\0":
                return out.decode()
            out.extend(char)

    def set(self, space, address, *values):
        raw = " ".join(f"0x{value:02x}" for value in values)
        self.command(f"set memory {space} 0x{address:x} {raw}")

    def get(self, space, address):
        result = self.command(f"expression /x {space}[0x{address:x}]")
        return int(result.strip().splitlines()[-1], 16)


class AuxPort:
    def __init__(self, sim, port, ram, mismatch, retry_write):
        self.sim = sim
        self.reg = PAGE_REGS[port]
        self.slave = SLAVES[port]
        self.ram = bytearray(ram)
        self.oui = bytes(3) if mismatch else OUI
        self.retry_write = retry_write
        self.nacks = 0
        self.ctrl = 0
        self.tx = bytearray()
        self.rx = deque()
        self.pointer = 0
        self.mot = False
        self.unlocked = False
        self.trace = []
        self.writes = []

    def update(self, op, reg):
        reg -= self.reg
        if op == "read":
            assert reg == 0xAA and self.rx, (reg, self.rx)
            self.rx.popleft()
            if self.rx:
                self.sim.set("xram", self.reg + 0xAA, self.rx[0])
            return
        value = self.sim.get("xram", self.reg + reg)
        if reg == 0xA8:
            self.tx.append(value)
        elif reg == 0xAB:
            assert value & 3 == 3, value
            self.tx.clear()
            self.rx.clear()
            self.sim.set("xram", self.reg + 0xAE, 0)
        elif reg == 0xB1:
            assert value == 0x3F, value
            self.sim.set("xram", self.reg + 0xB1, 0)
        elif reg == 0xA3:
            rising = (value & 1) and not (self.ctrl & 1)
            self.ctrl = value
            if rising:
                self.start()

    def start(self):
        command = self.sim.get("xram", self.reg + 0xA4)
        middle = self.sim.get("xram", self.reg + 0xA5)
        low = self.sim.get("xram", self.reg + 0xA6)
        length = self.sim.get("xram", self.reg + 0xA7) + 1
        data = bytes(self.tx)
        ack = True
        if command == 0x90:
            assert (middle, low, length, data) == (4, 0, 3, b"")
            self.rx.extend(self.oui)
        elif command == 0x80:
            assert (middle, low, length, data) == (1, 2, 1, b"\xc0"), (middle, low, length, data)
            self.unlocked = True
        elif command in (0x00, 0x40, 0x10, 0x50):
            assert self.unlocked and (middle, low) == (0, self.slave)
            if command & 0x10:
                assert not data
                self.rx.extend(self.ram[self.pointer:self.pointer + length])
                self.pointer += length
            else:
                assert len(data) == length, (data, length)
                if not self.mot:
                    assert len(data) >= 2
                    self.pointer = int.from_bytes(data[:2], "big")
                    data_to_write = data[2:]
                else:
                    data_to_write = data
                if self.retry_write and self.pointer == 0x6811 and not self.nacks:
                    self.nacks += 1
                    ack = False
                else:
                    for byte in data_to_write:
                        self.ram[self.pointer] = byte
                        self.writes.append((self.pointer, byte))
                        self.pointer += 1
            self.mot = bool(command & 0x40)
        else:
            raise AssertionError((command, middle, low, length, data))
        self.trace.append((command, middle, low, length, data, ack))
        self.sim.set("xram", self.reg + 0xA9, 0 if ack else 0x10)
        if self.rx:
            self.sim.set("xram", self.reg + 0xAA, self.rx[0])
        self.sim.set("xram", self.reg + 0xAE, len(self.rx))
        self.sim.set("xram", self.reg + 0xB1, 0x20)

def expected(port, retry_write):
    slave = SLAVES[port]
    trace = [(0x90, 4, 0, 3, b"", True), (0x80, 1, 2, 1, b"\xC0", True)]
    writes = []

    def i2c(command, body, ack=True):
        trace.append((command, 0, slave, body if isinstance(body, int) else len(body),
                      b"" if isinstance(body, int) else body, ack))

    for base in BASES:
        i2c(0x10, 1)
        i2c(0x40, (base + 0x112).to_bytes(2, "big"))
        i2c(0x50, 3)
        i2c(0x10, 3)
        rows = [(base + target, bytes([target]) * 16) for target in range(16, 256, 16)]
        column = (base + 0x110, bytes(range(0, 256, 16)) + b"\xff")
        for start, data in (*rows, column):
            header = start.to_bytes(2, "big") + data[:1]
            i2c(0x10, 1)
            i2c(0x40, header)
            if retry_write and start == 0x6810:
                i2c(0x40, data[1:4], ack=False)
                writes.append((start, data[0]))
                i2c(0x10, 1)
                i2c(0x40, header)
            for index in range(1, len(data), 3):
                i2c(0x00 if index + 3 >= len(data) else 0x40, data[index:index + 3])
            writes.extend(enumerate(data, start))
    i2c(0x10, 1)
    return trace, writes


def interleave(port_traces, retry):
    # Check ordering across ports as well as the complete per-port traces.
    traces = [deque(trace) for trace in port_traces]
    result = []

    def take(port, count):
        result.extend((port, traces[port].popleft()) for _ in range(count))

    for _ in range(2):
        take(0, 1)
        take(1, 1)
    for base in BASES:
        take(0, 4)
        take(1, 4)
        for row in range(15):
            take(0, 10 if retry and base == BASES[0] and row == 0 else 7)
            take(1, 7)
        take(0, 8)
        take(1, 8)
    take(0, 1)
    take(1, 1)
    assert not any(traces)
    return result


def run(image, stock_ram, mismatch=None, retry=False, hook_sp=0x57):
    sim = Sim(image)
    seeded_iram = bytearray((i ^ 0x10) for i in range(0x56))
    seeded_iram[0x2F] = 5
    seeded_iram[0x30] = 0
    seeded_iram[0x44] = 4
    ports = [AuxPort(sim, i, stock_ram, mismatch == i, retry and i == 0) for i in range(2)]
    observed_order = []
    try:
        sim.set("sfr", 0x81, hook_sp - 2)
        sim.set("sfr", 0xD0, 0x80)
        sim.set("sfr", 0xF0, 0x74)
        sim.set("iram", 0, *seeded_iram)
        sim.set("xram", 0xD8F4, 0xA4)
        for reg in PAGE_REGS:
            sim.set("xram", reg + 0xA3, *([0] * 15))
            for offset in (0xA3, 0xA8, 0xAB, 0xB1):
                sim.command(f"break xram w 0x{reg + offset:x}")
            sim.command(f"break xram r 0x{reg + 0xAA:x}")
        sim.command(f"break 0x{CALLER + 3:x}")
        result = sim.command(f"run 0x{CALLER:x}")
        for _ in range(20000):
            if f"Stop at 0x00{CALLER + 3:04x}: (104)" in result:
                break
            if "(112) Event break" not in result:
                raise AssertionError(result)
            address = int(re.search(r"DPTR= 0x([0-9a-f]+)", result)[1], 16)
            assert address & 0xFF00 in PAGE_REGS, result
            port = ports[PAGE_REGS.index(address & 0xFF00)]
            prior = len(port.trace)
            port.update("read" if address & 255 == 0xAA else "write", address)
            if len(port.trace) > prior:
                observed_order.append((ports.index(port), port.trace[-1]))
            result = sim.command("run")
        else:
            raise AssertionError("hook did not return within 20000 AUX events")
        assert sim.get("sfr", 0x81) == hook_sp - 2
        assert sim.get("sfr", 0x82) == 0xF4 and sim.get("sfr", 0x83) == 0xD8
        assert sim.get("sfr", 0xE0) == 0xA3 and sim.get("sfr", 0xF0) == 0x74
        assert sim.get("sfr", 0xD0) == 0x80
        assert bytes(sim.get("iram", i) for i in range(len(seeded_iram))) == seeded_iram
        if hook_sp <= 0x7F:
            assert sim.get("xram", 0xFFFF) == 5
        assert sim.get("xram", 0xD8F4) == 0xA3
        state = sim.command("state")
        peak = int(re.search(r"Most value of stack pointer= 0x([0-9a-f]+)", state)[1], 16)
    finally:
        sim.close()

    if hook_sp > 0x7F:
        assert not observed_order and peak == hook_sp + 2
        print(f"Hook SP 0x{hook_sp:02X}: stock write replayed, no AUX requests, peak SP 0x{peak:02X}")
        return peak

    if mismatch is not None:
        assert observed_order == [(i, (0x90, 4, 0, 3, b"", True)) for i in range(mismatch + 1)]
        assert all(not p.unlocked and not p.writes for p in ports)
        print(f"OUI mismatch on TCON{mismatch + 1}: no DPCD or TCON writes, peak SP 0x{peak:02X}")
        return peak

    expected_traces = []
    row_bytes = b"".join(bytes([value]) * 16 for value in (*range(0, 256, 16), 255))
    expected_lut = row_bytes + bytes(range(0, 256, 16)) + b"\xff"
    for i, port in enumerate(ports):
        trace, writes = expected(i, retry and i == 0)
        assert len(port.trace) == len(trace), (i, len(port.trace), len(trace))
        for index, (got, want) in enumerate(zip(port.trace, trace, strict=True)):
            assert got == want, (i, index, got, want)
        assert port.writes == writes, (i, len(port.writes), len(writes))
        assert port.nacks == int(retry and i == 0)
        for base in BASES:
            assert port.ram[base:base + 0x121] == expected_lut, (i, base)
        expected_traces.append(trace)
    assert observed_order == interleave(expected_traces, retry)
    print(f"{'One injected NACK' if retry else 'Both OUIs match'}: "
          f"{len(observed_order)} AUX requests, {sum(len(p.writes) for p in ports)} "
          f"TCON byte writes, six complete neutral LUTs, peak SP 0x{peak:02X}")
    return peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("tcon_ram_dump", type=Path)
    args = parser.parse_args()
    image = args.image.read_bytes()
    ram = args.tcon_ram_dump.read_bytes()
    assert len(image) == 27 * 65536 and len(ram) == 65536
    for base in BASES:
        assert ram[base:base + 16] == bytes(16)
        assert ram[base + 0x100:base + 0x110] == b"\xff" * 16
        assert ram[base + 0x110:base + 0x121] == bytes.fromhex("00101c2235425363748496a2b5c8daeeff")
    with tempfile.TemporaryDirectory(prefix="m28u-ucsim-") as tmp:
        hex_file = Path(tmp) / "patched-hook.ihx"
        write_hex(hex_file, [
            (0, image[:0x5717]),
            (CALLER, bytes.fromhex("12 c5 1e 80 fe")),
            (0xC51E, image[0x5C51E:0x5C528]),
            (0xFF00, image[0x5FF00:0x60000]),
            (0xE000, image[0x14E000:0x14FF00]),
        ])
        peaks = [run(hex_file, ram), run(hex_file, ram, retry=True),
                 run(hex_file, ram, mismatch=0), run(hex_file, ram, mismatch=1)]
        run(hex_file, ram, hook_sp=0x80)
    print(f"Patched hook returns through stock bank stub in all cases. Max observed growth above hook SP: {max(peaks) - 0x57} bytes.")


if __name__ == "__main__":
    main()
