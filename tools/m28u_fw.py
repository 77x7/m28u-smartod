#!/usr/bin/env python3
"""Inspect and patch banked Realtek RTD2718QD (Gigabyte M28U) firmware images.

Image layout: N consecutive 64 KiB banks, file offset = bank*0x10000 + addr.
The Keil/common area 0x0000..0x56FE is duplicated in every used bank.

Subcommands:
  info IMAGE
  od IMAGE [--json]
  diff A B
  patch IN OUT SPEC.json
  verify-patch IN OUT SPEC.json

Stdlib only.  Input images are never modified.
"""
import argparse
import hashlib
import json
import os
import re
import sys

BANK_SIZE = 0x10000
COMMON_END = 0x5700          # bytes below this are the duplicated common area
LUT_LEN = 17 * 17            # Realtek scaler OD LUT: 289 bytes
MERGE_GAP = 8                # diff: coalesce changed runs separated by <= this

# Bank-call stubs in the common area:
#   E5 2F 54 1F 23 23 C0 E0 74 53 C0 E0 C0 82 C0 83 02 53 XX
# XX = 4*bank (LJMP 0x5300 + 4*bank).  Stubs are at 0x0B9B + 0x13*n.
STUB_RE = re.compile(
    rb"\xe5\x2f\x54\x1f\x23\x23\xc0\xe0\x74\x53\xc0\xe0\xc0\x82\xc0\x83\x02\x53(.)",
    re.S,
)

# Smart OD gain function: thresholds as SUBB immediates and gains as MOV R7,#imm.
OD_FUNC_RE = re.compile(
    rb"\xc3\x94(.)\xec\x94(.)\x40\x03\x7f(.)\x22"
    rb"\xc3\xed\x94(.)\xec\x94(.)\x40\x03\x7f(.)\x22"
    rb"\x7f(.)\x22",
    re.S,
)
# Copy of the 5-byte mode gain table into XDATA: MOV R2,#hi ; MOV R1,#lo.
OD_TABLE_COPY_RE = re.compile(
    rb"\x78\xd6\x7c\xc9\x7d\x01\x7b\xff\x7a(.)\x79(.)\x7e\x00\x7f\x05\x12..",
    re.S,
)


def die(msg):
    print("error: %s" % msg, file=sys.stderr)
    raise SystemExit(1)


def load(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        die("cannot read %s: %s" % (path, exc))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def bank_count(data):
    return len(data) // BANK_SIZE


def used_banks(data):
    return [b for b in range(bank_count(data))
            if data[b * BANK_SIZE:(b + 1) * BANK_SIZE] != b"\xff" * BANK_SIZE]


def offset(bank, addr):
    return bank * BANK_SIZE + addr


def bank_addr(off):
    return off // BANK_SIZE, off % BANK_SIZE


def hexbytes(raw, limit=24):
    text = raw[:limit].hex(" ")
    if len(raw) > limit:
        text += " ..."
    return text


# --------------------------------------------------------------------------
# info

def find_version_strings(data):
    fw = []
    scaler = []
    for m in re.finditer(rb"FW :[ -~]{0,64}", data):
        text = m.group().decode("ascii", "replace").rstrip()
        fw.append({"offset": m.start(), "text": text})
    for m in re.finditer(rb"GIGABYTE[ -~]{0,64}", data):
        text = m.group().decode("ascii", "replace").rstrip()
        if "RTD" in text or not scaler:
            scaler.append({"offset": m.start(), "text": text})
    return fw, scaler


def find_ff_runs(data, min_len=128):
    per_bank = {}
    for bank in range(bank_count(data)):
        block = data[bank * BANK_SIZE:(bank + 1) * BANK_SIZE]
        runs = [(m.start(), m.end() - m.start())
                for m in re.finditer(rb"\xff{%d,}" % min_len, block)]
        per_bank[bank] = runs
    return per_bank


def stub_table(data):
    stubs = {}
    for m in STUB_RE.finditer(data[:COMMON_END]):
        stubs[m.start()] = m.group(1)[0] // 4
    problems = []
    if stubs:
        first = min(stubs)
        # Verify each bank's stub sits at first + 0x13*bank.
        for off, bank in sorted(stubs.items()):
            if off != first + 0x13 * bank:
                problems.append("stub for bank 0x%02X at 0x%04X, expected 0x%04X"
                                % (bank, off, first + 0x13 * bank))
    else:
        problems.append("no bank-call stubs found")
    used = used_banks(data)
    missing = [b for b in used if b not in stubs.values()]
    if missing:
        problems.append("missing stubs for used banks: %s"
                        % ", ".join("0x%02X" % b for b in missing))
    return {
        "first": min(stubs) if stubs else None,
        "count": len(stubs),
        "banks": sorted(stubs.values()),
        "problems": problems,
        "ok": not problems,
    }


def info_data(data):
    fw, scaler = find_version_strings(data)
    used = used_banks(data)
    empty = [b for b in range(bank_count(data)) if b not in used]
    return {
        "path_size": len(data),
        "sha256": sha256(data),
        "bank_count": bank_count(data),
        "remainder": len(data) % BANK_SIZE,
        "used_banks": used,
        "empty_banks": empty,
        "version_strings": fw,
        "scaler_strings": scaler,
        "stub_table": stub_table(data),
        "ff_runs": find_ff_runs(data),
    }


def cmd_info(args):
    data = load(args.image)
    info = info_data(data)
    print("file:     %s" % args.image)
    print("size:     %d bytes (%d banks%s)" % (
        info["path_size"], info["bank_count"],
        ", %d trailing bytes" % info["remainder"] if info["remainder"] else ""))
    print("sha256:   %s" % info["sha256"])
    print("used:     %s" % (", ".join("0x%02X" % b for b in info["used_banks"]) or "-"))
    print("empty:    %s" % (", ".join("0x%02X" % b for b in info["empty_banks"]) or "-"))
    print("version:")
    for item in info["version_strings"]:
        bank, addr = bank_addr(item["offset"])
        print("  %02X:%04X  %s" % (bank, addr, item["text"]))
    if not info["version_strings"]:
        print("  (none found)")
    print("scaler:")
    for item in info["scaler_strings"]:
        bank, addr = bank_addr(item["offset"])
        print("  %02X:%04X  %s" % (bank, addr, item["text"]))
    if not info["scaler_strings"]:
        print("  (none found)")
    st = info["stub_table"]
    if st["ok"]:
        print("stub table: OK (%d stubs from 0x%04X, step 0x13, banks 0x%02X-0x%02X)"
              % (st["count"], st["first"], st["banks"][0], st["banks"][-1]))
    else:
        print("stub table: FAIL")
        for p in st["problems"]:
            print("  - %s" % p)
    print("free 0xFF runs >= 128 bytes:")
    for bank in range(bank_count(data)):
        runs = info["ff_runs"][bank]
        if not runs:
            continue
        print("  bank 0x%02X: %s" % (
            bank, ", ".join("%04X+%d" % (s, n) for s, n in runs)))
    return info


# --------------------------------------------------------------------------
# od

def _lut_candidates(data):
    """Find Realtek 17x17 delta LUTs.

    Signature: zero diagonal (start + 18*i == 0), not 0xFF-filled, and
    mostly non-zero off-diagonal entries.  Overlapping hits inside one table
    are suppressed.
    """
    n = len(data)
    if n < LUT_LEN:
        return []
    hits = []
    limit = n - LUT_LEN + 1
    for start in range(limit):
        if data[start] != 0:
            continue
        if any(data[start + i * 18] != 0 for i in range(1, 17)):
            continue
        window = data[start:start + LUT_LEN]
        if window.count(0xff) > 100:
            continue
        zeros = window.count(0)
        if zeros > 96:                 # 16-bit tables have ~155 zeros
            continue
        off = (window[i * 17 + j] for i in range(17) for j in range(17) if i != j)
        if sum(1 for v in off if v) < 0.75 * 272:
            continue
        hits.append(start)
    # Suppress overlapping windows: keep the first of each cluster.
    kept = []
    for start in hits:
        if not kept or start >= kept[-1] + LUT_LEN:
            kept.append(start)
    return kept


def lut_grid(raw):
    return [[raw[row * 17 + col] for col in range(17)] for row in range(17)]


def od_data(data):
    luts = []
    for off in _lut_candidates(data):
        bank, addr = bank_addr(off)
        raw = data[off:off + LUT_LEN]
        luts.append({"bank": bank, "addr": addr, "offset": off,
                     "grid": lut_grid(raw)})

    funcs = []
    for m in OD_FUNC_RE.finditer(data):
        bank, addr = bank_addr(m.start())
        funcs.append({
            "bank": bank, "addr": addr,
            "thresholds": [(m.group(2)[0] << 8) | m.group(1)[0],
                           (m.group(5)[0] << 8) | m.group(4)[0]],
            "gains": [m.group(3)[0], m.group(6)[0], m.group(7)[0]],
        })

    tables = []
    for m in OD_TABLE_COPY_RE.finditer(data):
        bank, addr = bank_addr(m.start())
        table_addr = (m.group(1)[0] << 8) | m.group(2)[0]
        # The copy loads from the code bank; table address is bank-local.
        raw = data[offset(bank, table_addr):offset(bank, table_addr) + 5]
        tables.append({
            "bank": bank, "addr": addr,
            "copy_bank": bank, "copy_addr": addr,
            "table_bank": bank, "table_addr": table_addr,
            "table": list(raw),
        })
    return {"luts": luts, "smart_od_functions": funcs, "gain_tables": tables}


def cmd_od(args):
    data = load(args.image)
    od = od_data(data)
    if args.json:
        print(json.dumps(od, indent=2))
        return od

    print("LUTs found: %d" % len(od["luts"]))
    for lut in od["luts"]:
        print("\nLUT @ %02X:%04X (17x17, row=current, col=previous, diagonal=0)"
              % (lut["bank"], lut["addr"]))
        print("      " + " ".join("%02X" % c for c in range(17)))
        for row, values in enumerate(lut["grid"]):
            print("  %02X: " % row + " ".join("%02X" % v for v in values))

    print("\nSMART OD")
    if not od["smart_od_functions"]:
        print("  function signature: not found")
    for fn in od["smart_od_functions"]:
        print("  function @ %02X:%04X  thresholds=%d,%d  gains=%s"
              % (fn["bank"], fn["addr"], fn["thresholds"][0], fn["thresholds"][1],
                 ", ".join("0x%02X" % g for g in fn["gains"])))
    if not od["gain_tables"]:
        print("  gain-table copy: not found")
    for tab in od["gain_tables"]:
        print("  gain-table copy @ %02X:%04X  table @ %02X:%04X = %s"
              % (tab["copy_bank"], tab["copy_addr"], tab["table_bank"],
                 tab["table_addr"], " ".join("%02X" % b for b in tab["table"])))
    return od


# --------------------------------------------------------------------------
# diff

def changed_runs(a, b):
    """Exact maximal runs of differing bytes."""
    if len(a) != len(b):
        die("images differ in size: %d vs %d" % (len(a), len(b)))
    runs = []
    i = 0
    n = len(a)
    while i < n:
        if a[i] != b[i]:
            start = i
            while i < n and a[i] != b[i]:
                i += 1
            runs.append((start, i))
        else:
            i += 1
    return runs


def merged_runs(a, b, gap=MERGE_GAP):
    """Changed runs coalesced across short unchanged gaps (display only)."""
    runs = changed_runs(a, b)
    out = []
    for start, end in runs:
        if out and start - out[-1][1] <= gap:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out


def cmd_diff(args):
    a = load(args.a)
    b = load(args.b)
    runs = merged_runs(a, b)
    print("A: %s" % args.a)
    print("B: %s" % args.b)
    print("changed regions: %d" % len(runs))
    for start, end in runs:
        bank, addr = bank_addr(start)
        last = addr + (end - start) - 1
        print("\n%02X:%04X-%04X  (%d bytes)" % (bank, addr, last, end - start))
        print("  old: %s" % hexbytes(a[start:end]))
        print("  new: %s" % hexbytes(b[start:end]))
    total = sum(end - start for start, end in runs)
    print("\nsummary: %d regions, %d bytes covered" % (len(runs), total))
    return runs


# --------------------------------------------------------------------------
# patch spec handling

def parse_hex(value, where):
    if not isinstance(value, str):
        die("%s: expected a hex string" % where)
    text = re.sub(r"\s+", "", value)
    if len(text) % 2 or not re.fullmatch(r"[0-9a-fA-F]*", text):
        die("%s: invalid hex string %r" % (where, value))
    if not text:
        die("%s: empty hex string" % where)
    return bytes.fromhex(text)


def load_spec(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            spec = json.load(fh)
    except OSError as exc:
        die("cannot read spec %s: %s" % (path, exc))
    except ValueError as exc:
        die("invalid JSON in %s: %s" % (path, exc))
    if not isinstance(spec, dict) or not isinstance(spec.get("patches"), list):
        die("spec must be an object with a 'patches' list")
    return spec


def expand_patches(spec, data):
    """Validate a spec and expand it to absolute file ranges.

    Returns a list of (offset, expect, new, why, label).
    """
    if not isinstance(spec.get("base_sha256"), str):
        die("spec: missing base_sha256")
    actual = sha256(data)
    if spec["base_sha256"].lower() != actual:
        die("base sha256 mismatch: spec says %s, input is %s"
            % (spec["base_sha256"], actual))

    used = used_banks(data)
    if not used:
        die("input has no used banks")
    expanded = []
    for index, item in enumerate(spec["patches"]):
        where = "patch[%d]" % index
        if not isinstance(item, dict):
            die("%s: expected an object" % where)
        for key in ("bank", "addr", "expect", "new"):
            if key not in item:
                die("%s: missing %s" % (where, key))
        bank = item["bank"]
        addr = item["addr"]
        if not isinstance(bank, int) or not isinstance(addr, int):
            die("%s: bank and addr must be integers" % where)
        if bank < 0 or bank >= bank_count(data):
            die("%s: bank 0x%X out of range" % (where, bank))
        expect = parse_hex(item["expect"], where + ".expect")
        new = parse_hex(item["new"], where + ".new")
        if len(expect) != len(new):
            die("%s: expect (%d bytes) and new (%d bytes) lengths differ"
                % (where, len(expect), len(new)))
        if addr < 0 or addr + len(new) > BANK_SIZE:
            die("%s: patch crosses bank 0x%02X boundary" % (where, bank))
        why = item.get("why", "")
        common = item.get("common", False)
        if not isinstance(common, bool):
            die("%s: 'common' must be JSON true or false" % where)
        if common:
            if addr + len(new) > COMMON_END:
                die("%s: 'common' set but 0x%04X+%d extends outside the common area"
                    % (where, addr, len(new)))
            targets = used
        else:
            if addr < COMMON_END:  # patch starts in common area
                die("%s: write at 0x%04X is in the common area; set \"common\": true"
                    % (where, addr))
            targets = [bank]
        for target in targets:
            off = offset(target, addr)
            actual_expect = data[off:off + len(expect)]
            if actual_expect != expect:
                die("%s: expect mismatch in bank 0x%02X at 0x%04X: "
                    "image has %s" % (where, target, addr,
                                      hexbytes(actual_expect, 32)))
            expanded.append((off, expect, new, why, where))
    # Overlap check across every expanded copy.
    spans = sorted((off, off + len(new), where)
                   for off, _expect, new, _why, where in expanded)
    for (s1, e1, l1), (s2, e2, l2) in zip(spans, spans[1:]):
        if s2 < e1:
            die("patches overlap: %s and %s" % (l1, l2))
    return expanded


def apply_expanded(data, expanded):
    out = bytearray(data)
    for off, _expect, new, _why, _where in expanded:
        out[off:off + len(new)] = new
    return bytes(out)


def only_spec_ranges_changed(before, after, expanded):
    """Return changed runs in before->after that fall outside every spec range."""
    allowed = set()
    for off, _e, new, _w, _x in expanded:
        allowed.update(range(off, off + len(new)))
    bad = []
    for start, end in changed_runs(before, after):
        if any(i not in allowed for i in range(start, end)):
            bad.append((start, end))
    return bad


def _report_expanded(data, expanded, out):
    print("patches applied: %d copies (%d spec items)"
          % (len(expanded), len({e[4] for e in expanded})))
    for off, _expect, new, why, where in expanded:
        bank, addr = bank_addr(off)
        print("  %s  %02X:%04X  %d bytes  %s"
              % (where, bank, addr, len(new), why))
    print("sha256: %s" % sha256(out))


def cmd_patch(args):
    data = load(args.inp)
    spec = load_spec(args.spec)
    expanded = expand_patches(spec, data)
    out = apply_expanded(data, expanded)
    if os.path.exists(args.out) and os.path.samefile(args.inp, args.out):
        die("refusing to overwrite the input image (OUT is the same file as IN)")
    tmp = args.out + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(out)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, args.out)
    if load(args.out) != out:
        die("re-verify failed: file on disk differs from the computed output")
    if load(args.inp) != data:
        die("input image changed while patching")
    _report_expanded(data, expanded, out)
    bad = only_spec_ranges_changed(data, out, expanded)
    if bad:
        die("re-verify failed: bytes changed outside spec ranges: %s"
            % ", ".join("%02X:%04X" % bank_addr(s) for s, _e in bad))
    print("re-verify: only spec ranges changed")
    return out


def cmd_verify_patch(args):
    data = load(args.inp)
    out = load(args.out)
    spec = load_spec(args.spec)
    expanded = expand_patches(spec, data)
    expected = apply_expanded(data, expanded)
    if len(out) != len(expected):
        die("output size %d != expected %d" % (len(out), len(expected)))
    if out != expected:
        bad = changed_runs(expected, out)
        die("output does not match the applied spec (%d differing regions, "
            "first at %02X:%04X)" % (len(bad), *bank_addr(bad[0][0])))
    bad = only_spec_ranges_changed(data, out, expanded)
    if bad:
        die("bytes changed outside spec ranges: %s"
            % ", ".join("%02X:%04X" % bank_addr(s) for s, _e in bad))
    _report_expanded(data, expanded, out)
    print("verify-patch: OK (output matches spec result exactly)")
    return out


# --------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="m28u_fw.py",
        description="Inspect/patch banked Gigabyte M28U (RTD2718QD) firmware images.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="image summary")
    p.add_argument("image")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("od", help="locate OD LUTs and Smart OD data")
    p.add_argument("image")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_od)

    p = sub.add_parser("diff", help="list changed byte runs")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("patch", help="apply a JSON patch spec")
    p.add_argument("inp")
    p.add_argument("out")
    p.add_argument("spec")
    p.set_defaults(func=cmd_patch)

    p = sub.add_parser("verify-patch", help="re-check a patched image without writing")
    p.add_argument("inp")
    p.add_argument("out")
    p.add_argument("spec")
    p.set_defaults(func=cmd_verify_patch)

    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
