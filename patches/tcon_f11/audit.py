"""Audit the linked payload's control flow, stack bound and direct RAM operands."""

import argparse
import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("dis8051", REPO / "tools/dis8051.py")
decoder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(decoder)


def decode(body, origin):
    instructions = {}
    address = origin
    image = bytes(origin) + body
    while address < origin + len(body):
        instruction = decoder.dis(image, 0, address, 1)[0]
        _, raw, mnemonic = instruction.split(maxsplit=2)
        bytecode = bytes.fromhex(raw)
        if len(bytecode) != decoder.OPS[bytecode[0]][1]:
            raise ValueError(f"truncated instruction at {address:04X}")
        instructions[address] = (bytecode, mnemonic)
        address += len(bytecode)
    return instructions


def audit(instructions, entry):
    function_max = {}

    def check(function, active):
        if function in active:
            raise ValueError("recursive payload call")
        if function in function_max:
            return function_max[function]
        pending = [(function, 0)]
        depths = {}
        peak = 0
        while pending:
            address, depth = pending.pop()
            if address in depths:
                if depths[address] != depth:
                    raise ValueError(f"inconsistent stack at {address:04X}")
                continue
            depths[address] = depth
            raw, mnemonic = instructions[address]
            op = raw[0]
            following = address + len(raw)
            fmt = decoder.OPS[op][2]
            for idx, operand in enumerate(fmt.split(","), 1):
                if operand in ("a8", "a8src", "a8dst"):
                    direct = raw[idx]
                    if 0x07 < direct < 0x80:
                        if (address, raw) != (0xE003, b"\xe5\x44"):
                            raise ValueError(f"fixed IRAM at {address:04X}: {mnemonic}")
                    if direct >= 0x80 and direct not in (0x81, 0x82, 0x83, 0xD0, 0xE0, 0xF0):
                        raise ValueError(f"unexpected SFR at {address:04X}: {mnemonic}")
                if operand == "b" and raw[idx] & 0xF8 not in (0xD0, 0xE0, 0xF0):
                    raise ValueError(f"unexpected bit operand at {address:04X}: {mnemonic}")
            if mnemonic.startswith("PUSH") or raw == b"\x05\x81":
                depth += 1
            elif mnemonic.startswith("POP") or raw == b"\x15\x81":
                depth -= 1
            elif raw == b"\xf5\x81":
                assert instructions[address - 4][0] == b"\xe5\x81"
                adjust = instructions[address - 2][0]
                assert adjust[0] == 0x24
                depth += adjust[1] if adjust[1] < 128 else adjust[1] - 256
            if depth < 0:
                raise ValueError(f"stack underflow at {address:04X}")
            peak = max(peak, depth)

            if mnemonic.startswith(("LCALL", "ACALL")):
                dest = int(mnemonic.split()[-1], 16)
                peak = max(peak, depth + 2 + check(dest, (*active, function)))
            elif mnemonic == "RET":
                if depth != 0:
                    raise ValueError(f"unbalanced return at {address:04X}")
                continue
            elif fmt.endswith("r8") or mnemonic.startswith(("LJMP", "AJMP")):
                dest = int(mnemonic.replace(",", " ").split()[-1], 16)
                pending.append((dest, depth))
                if mnemonic.startswith(("LJMP", "AJMP", "SJMP")):
                    continue
            elif mnemonic.startswith(("JMP", "RETI", "DB")):
                raise ValueError(f"unhandled control flow at {address:04X}: {mnemonic}")
            pending.append((following, depth))
        function_max[function] = peak
        return peak

    peak = check(entry, ())
    for entry, depth in sorted(function_max.items()):
        print(f"14:{entry:04X} stack maximum above entry SP: {depth} bytes")
    return peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patch", type=Path)
    args = parser.parse_args()
    patch = json.loads(args.patch.read_text())["patches"][-1]
    assert (patch["bank"], patch["addr"]) == (0x14, 0xE000)
    peak = audit(decode(bytes.fromhex(patch["new"]), patch["addr"]), patch["addr"])
    wrapper = 13 + 2 + 2  # saved registers and the two pending banked-call returns
    print(f"No fixed IRAM operand except read-only IRAM 0x44 and saved R0–R7.")
    print(f"Payload and wrapper stack bound: {peak + wrapper} bytes above hook SP.")
    print(f"At guarded hook SP <= 0x7F, at least {255 - 0x7F - peak - wrapper} bytes remain for interrupts.")


if __name__ == "__main__":
    main()
