#!/usr/bin/env python3
"""Exercise the assembled F11 hook and measure its stack and interrupt windows."""
import argparse
import json
import os
import pty
import re
import select
import subprocess
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import intel_hex, read_ihx
from curve import CLOCK, load_curve, next_gain, table_bytes

STABLE = {
    0x03A1: 0xc8, 0x0158: 1, 0x3000: 0x83, 0x3001: 0xc0, 0x3002: 0x21,
    0x3003: 0, 0x4007: 0x14, 0xd0f3: 0x81, 0xd509: 0, 0xd860: 1,
    0xd861: 4, 0xd862: 0, 0xd8db: 0, 0xd8e0: 3,
}
GAIN = 0x03a3
CONTROL = 0x3002
HOOK = 0xe1fa
RETURN = 0xe1fd
WITNESS = 0x0700          # simulator-only XDATA witness of the stock timer's entry bank
MAIN_SP = 0x57
STATE = re.compile(r"CPU state=.*?PC= (0x[0-9a-fA-F]+).*?"
                   r"Total time since last reset=.*?\((\d+) clks\).*?"
                   r"Most value of stack pointer= (0x[0-9a-fA-F]+)", re.S)


@dataclass
class Case:
    name: str
    hs: int = 650
    vs: int = 2250
    registers: dict = field(default_factory=dict)
    current: int | None = None
    pop: bool = True
    hold: bool = False
    after_capture: dict = field(default_factory=dict)
    after_pop: dict = field(default_factory=dict)
    ea: bool = True
    slot: int = 0
    profile: bool = False


def cases():
    yield Case("stock Speed clamps to curve maximum", current=0x94)
    for hz in (48, 60, 90, 120, 144, 120, 90, 60, 48):
        hs = 273
        nominal = round(Fraction(CLOCK, hs * hz))
        for sample in range(9):
            yield Case(f"{hz} Hz sample {sample}", hs, nominal + (sample % 3) - 1)
    yield Case("observed 4K60 nominal", 650, 2250, current=8)
    yield Case("lower-resolution 165 Hz", 470, 1131, current=15)
    yield Case("low-refresh 24 Hz", 270, 13542, current=9)
    yield Case("cross-byte input encoding", 512, 2048, current=10)
    yield Case("full-scale VS result", 128, 16384, current=10, slot=0x20)
    yield Case("multiplication high-byte overflow", 8192, 16384, current=0x94, hold=True)
    yield Case("frame too slow", 500, 8400, hold=True)
    yield Case("frame too fast", 250, 2000, hold=True)
    yield Case("HS below bound", 127, 14000, hold=True)
    yield Case("VS below bound", 8192, 199, hold=True)
    for mode in (0, 2, 3, 4, 5, 6, 7):
        yield Case(f"stock OSD mode {mode}", registers={0xd0f3: 0x80 | mode},
                   current=0x94, pop=False, hold=True)
    for name, address, value in (
        ("OD off", 0x03a1, 0x08), ("partial OD enable", 0x03a1, 0x88),
        ("gain disabled", 0x03a1, 0xc0), ("multi-region", 0xd8db, 1),
        ("mode setting", 0xd8e0, 2), ("queued state", 0xd8e0, 0x43),
        ("timing unconfirmed", 0xd860, 0),
        ("timing double check", 0xd860, 3), ("measurement in progress", 0xd860, 9),
        ("display ready", 0xd861, 3), ("pending display action", 0xd862, 1),
        ("pending reset", 0xd509, 0x10), ("clock source off", 0x0158, 0),
        ("clock divisor changed", 0x4007, 0x16), ("measure powered down", 0x3001, 1),
        ("one-shot", 0x3002, 1), ("first measurement busy", 0x3002, 0xa1),
        *((f"measurement error {bit}", 0x3003, 1 << bit) for bit in (0, 1, 4, 5, 6, 7)),
    ):
        yield Case(name, registers={address: value}, current=0x94, pop=False, hold=True)
    yield Case("interrupts disabled on entry", current=0x94, pop=False, hold=True, ea=False)
    yield Case("reserved error bits", registers={0x3003: 0x0c}, current=0x94)
    yield Case("post-pop measurement error", current=0x94, after_pop={0x3003: 0x10}, hold=True)
    for name, address, value in (
        ("mode changed during arithmetic", 0xd0f3, 4),
        ("display left active during arithmetic", 0xd861, 3),
        ("gain enable changed during arithmetic", 0x03a1, 0xc0),
        ("measurement stopped during arithmetic", 0x3002, 0),
        ("measurement error during arithmetic", 0x3003, 0x80),
        ("different mux during arithmetic", 0x3000, 0x84),
        ("new latch during arithmetic", 0x3009, 4),
        ("clock changed during arithmetic", 0x4007, 0x15),
        ("stock gain changed during arithmetic", GAIN, 0x94),
    ):
        yield Case(name, current=14, after_capture={address: value}, hold=True)
    yield Case("long gain-down path with timing and stack samples", current=14, profile=True)


def sim_rom(stock, build_dir, replacement_curve=None):
    rom = read_ihx(build_dir / "cod_f11.ihx")
    for start, stop in ((0x0d17, 0x0d2a), (0x0dfb, 0x0e02), (0x0fad, 0x0fb3),
                        (0x0c33, 0x0c46), (0x5300, 0x538a)):
        rom.update(enumerate(stock[start:stop], start))
    shim = bytes.fromhex(
        "90 ff ff e0 90 07 00 f0 "              # report the bank chosen by the stock stub
        "75 f0 5c 75 01 11 75 02 22 75 03 33 "  # simulate stock timer clobbers
        "75 04 44 75 05 55 75 06 66 75 07 77 "
        "75 d0 c4 74 a7 22"
    )
    rom.update(enumerate(shim, 0xd016))
    rom.update(enumerate(bytes.fromhex("80 fe"), RETURN))
    if replacement_curve is not None:
        rom.update(enumerate(table_bytes(replacement_curve), 0xde00))
    target = build_dir / ("sim-retuned.ihx" if replacement_curve is not None else "sim.ihx")
    target.write_text(intel_hex(rom))
    return target


def set_memory(kind, address, *values):
    return f"set memory {kind} {address:#x} " + " ".join(f"{v:#x}" for v in values)


def get_values():
    locations = [
        ("xram", GAIN), ("xram", CONTROL), ("xram", WITNESS), ("xram", 0xffff),
        ("iram", 0x2f), ("sfr", 0x81), ("sfr", 0xa8), ("sfr", 0xe0),
        ("sfr", 0xf0), ("sfr", 0xd0), ("sfr", 0x82), ("sfr", 0x83),
        *(("iram", i) for i in range(8)),
    ]
    return [f"expression /X {kind}[{address:#x}]" for kind, address in locations]


def timeline(nodes, labels, samples):
    commands = [f"break {RETURN:#x}", f"break xram w {GAIN:#x}", f"break xram w {CONTROL:#x}"]
    expectations = []
    current = 0
    for number, case in enumerate(samples):
        commands += [f"expression /d {100000 + number}", "reset"]
        configured = STABLE | case.registers
        current = current if case.current is None else case.current
        expected = (case.after_capture.get(GAIN, current) if case.hold
                    else next_gain(nodes, current, case.hs, case.vs))
        writes = expected != case.after_capture.get(GAIN, current)
        commands += [set_memory("sfr", 0x81, MAIN_SP), set_memory("iram", 0x2f, 0, case.slot),
                     set_memory("sfr", 0xa8, 0x80 if case.ea else 0),
                     set_memory("xram", 0xffff, case.slot), set_memory("xram", WITNESS, 0xff),
                     set_memory("xram", GAIN, current),
                     set_memory("xram", 0x3005, (case.hs - 1) >> 8, (case.hs - 1) & 255),
                     set_memory("xram", 0x3008, (case.vs - 1) >> 8, (case.vs - 1) & 255)]
        commands += [set_memory("xram", address, value) for address, value in configured.items()]
        if case.profile:
            watch = ("capture_locked", "validate_sample", "commit_locked")
        elif GAIN in case.after_capture:
            watch = ("commit_locked",)
        elif case.after_capture:
            watch = ("validate_sample",)
        else:
            watch = ()
        commands += [f"break {labels[label]:#x}" for label in watch]
        commands += [f"run {HOOK:#x}", "state"]
        pcs = []
        if case.profile:
            pcs.append(labels["capture_locked"])
            commands += ["run", "state"]
        if case.pop:
            pcs.append(labels["pop_write"] + 1)
            commands += [set_memory("xram", address, value) for address, value in case.after_pop.items()]
            commands += ["run", "state"]
        if "validate_sample" in watch:
            pcs.append(labels["validate_sample"])
            commands += [set_memory("xram", address, value)
                         for address, value in case.after_capture.items() if address != GAIN]
            commands += ["run", "state"]
        if "commit_locked" in watch:
            pcs.append(labels["commit_locked"])
            if GAIN in case.after_capture:
                commands.append(set_memory("xram", GAIN, case.after_capture[GAIN]))
            commands += ["run", "state"]
        if writes:
            pcs.append(labels["gain_write"] + 1)
            commands += ["run", "state"]
        pcs.append(RETURN)
        commands += [f"clear {labels[label]:#x}" for label in watch] + get_values()
        control = case.after_capture.get(CONTROL, configured[CONTROL] | (0x40 if case.pop else 0))
        final = [expected, control, case.slot + 8, case.slot, 0, MAIN_SP,
                 0x80 if case.ea else 0, 0xa7, 0x5c, 0xc5, 0xff, 0xff,
                 0xa7, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77]
        expectations.append((case, pcs, final))
        current = expected
    return commands, expectations


def run_simulator(rom, commands, trace):
    # uCsim can interleave echoed commands with results on batch stdin.
    # Its terminal NUL prompt acknowledges each command before the next one.
    master, slave = pty.openpty()
    try:
        process = subprocess.Popen(["sdcc-ucsim_51", "-t", "C52", "-b", "-P", "-c", "-", str(rom)],
                                   stdin=slave, stdout=slave, stderr=slave)
    finally:
        os.close(slave)
    chunks = []

    def wait_for_prompt(command):
        while select.select([master], [], [], 5)[0]:
            chunk = os.read(master, 4096)
            chunks.append(chunk.replace(b"\x00", b""))
            if b"\x00" in chunk:
                return
        raise RuntimeError(f"uCsim stopped responding to {command}")

    try:
        wait_for_prompt("startup")
        for command in commands:
            os.write(master, (command + "\n").encode())
            wait_for_prompt(command)
        os.write(master, b"quit\n")
        if process.wait(timeout=5):
            raise RuntimeError("uCsim exited with an error")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(master)
        output = b"".join(chunks).decode(errors="replace").replace("\r\n", "\n")
        trace.write_text(output)
    return output


def check_cases(rom, nodes, labels, samples, trace):
    commands, expected = timeline(nodes, labels, samples)
    output = run_simulator(rom, commands, trace)
    entries = re.split(r"(?m)^100\d{3}\s*$", output)[1:]
    if len(entries) != len(expected):
        raise AssertionError(f"simulator returned {len(entries)} of {len(expected)} scenarios")
    max_stack = 0
    max_clocks = 0
    for entry, (case, want_pcs, want_values) in zip(entries, expected, strict=True):
        stats = [(int(pc, 16), int(clocks), int(sp, 16)) for pc, clocks, sp in STATE.findall(entry)]
        actual_pcs = [pc for pc, _, _ in stats]
        if actual_pcs != want_pcs:
            raise AssertionError(f"{case.name}: PCs {list(map(hex, actual_pcs))} "
                                 f"!= {list(map(hex, want_pcs))}")
        values = [int(value, 16) for value in re.findall(r"(?m)^0x([0-9a-f]+)\s*$", entry)]
        if values != want_values:
            raise AssertionError(f"{case.name}: values {list(map(hex, values))} "
                                 f"!= {list(map(hex, want_values))}")
        max_stack = max(max_stack, stats[-1][2] - MAIN_SP)
        max_clocks = max(max_clocks, stats[-1][1])
        if case.profile:
            before, _, after, commit, commit_done, _ = (tick for _, tick, _ in stats)
            print(f"Capture IRQ mask through first unmasked checkpoint: {(after - before) // 12} "
                  "classic machine cycles (upper bound)")
            print(f"Commit IRQ mask: {(commit_done - commit) // 12 + 3} classic machine cycles")
    return len(entries), max_stack, max_clocks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("build_dir", type=Path)
    args = parser.parse_args()
    nodes = load_curve()
    labels = json.loads((args.build_dir / "labels.json").read_text())
    stock = args.stock.read_bytes()
    trace = args.build_dir / "sim.log"
    count, max_stack, max_clocks = check_cases(
        sim_rom(stock, args.build_dir), nodes, labels, list(cases()), trace
    )

    # Exercise offsets that require both bytes of the row index, and equal/flat nodes.
    retuned = [(24, 0), (48, 8), (72, 8), (90, 16), (124, 32), (144, 48), (154, 56), (165, 64)]
    wide_samples = [
        Case("retuned rise across table page", 240, 2250, current=55),
        Case("retuned fall across table page", 650, 2250, current=55),
        Case("retuned flat segment", 650, 2250, current=8),
        Case("retuned upper clamp", 650, 2250, current=0x94),
        Case("retuned upper endpoint", 234, 2273, current=63),
    ]
    wide_count, wide_stack, wide_clocks = check_cases(
        sim_rom(stock, args.build_dir, retuned), retuned, labels, wide_samples,
        args.build_dir / "sim-retuned.log"
    )
    max_stack = max(max_stack, wide_stack)
    max_clocks = max(max_clocks, wide_clocks)
    print(f"{count} v1 curve and {wide_count} retuned scenarios passed, including gain/pop watchpoints")
    print(f"Maximum hook stack growth {max_stack} bytes, from SP {MAIN_SP:#04x} "
          f"to {MAIN_SP + max_stack:#04x}")
    print(f"Maximum simulated hook path {max_clocks // 12} classic machine cycles (timer shim included)")
    print(f"Trace {args.build_dir / 'sim.log'}")


if __name__ == "__main__":
    main()
