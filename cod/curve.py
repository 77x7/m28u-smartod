"""Reference Smart OD curve and its integer period thresholds."""
import json
from fractions import Fraction
from pathlib import Path

CLOCK = 87_750_000
MIN_TICKS = 527_820       # ceil(CLOCK / 166.25)
MAX_TICKS = 3_694_736     # floor(CLOCK / 23.75)
HYSTERESIS = Fraction(1, 8)
NODE_CAPACITY = 8
CURVE_FILE = Path(__file__).with_name("curve.json")


def load_curve(path=CURVE_FILE):
    config = json.loads(path.read_text())
    nodes = config["nodes"]
    if config["version"] != 1 or not 2 <= len(nodes) <= NODE_CAPACITY:
        raise ValueError("version 1 requires 2–8 nodes")
    if any(type(hz) is not int or type(gain) is not int or
           not (24 <= hz <= 165 and 0 <= gain <= 0x40) for hz, gain in nodes):
        raise ValueError("nodes require whole Hz in 24–165 and gain in 0–64")
    if any(f0 >= f1 or g0 > g1 for (f0, g0), (f1, g1) in zip(nodes, nodes[1:])):
        raise ValueError("Hz must rise strictly and gain must be non-decreasing")
    return nodes


def interpolate(nodes, hz):
    if hz <= nodes[0][0]:
        return Fraction(nodes[0][1])
    for (f0, g0), (f1, g1) in zip(nodes, nodes[1:]):
        if hz <= f1:
            return g0 + Fraction((hz - f0) * (g1 - g0), f1 - f0)
    return Fraction(nodes[-1][1])


def next_gain(nodes, current, hs, vs):
    ticks = hs * vs
    if not (128 <= hs <= 8192 and 200 <= vs <= 16384 and MIN_TICKS <= ticks <= MAX_TICKS):
        return current
    low, high = nodes[0][1], nodes[-1][1]
    if current < low or current > high:
        return min(max(current, low), high)
    target = interpolate(nodes, Fraction(CLOCK, ticks))
    if current < high and target >= current + Fraction(1, 2) + HYSTERESIS:
        return current + 1
    if current > low and target < current - Fraction(1, 2) - HYSTERESIS:
        return current - 1
    return current


def threshold_rows(nodes):
    """Return the 24-bit exclusive up and inclusive down period limits."""
    for gain in range(nodes[0][1], nodes[-1][1]):
        # Integer-valued nodes cannot split the containing unit interval.
        f0, g0, f1, g1 = next(
            (f0, g0, f1, g1)
            for (f0, g0), (f1, g1) in zip(nodes, nodes[1:]) if g0 <= gain < g1
        )
        def period_at(level):
            hz = f0 + (level - g0) * Fraction(f1 - f0, g1 - g0)
            return CLOCK // hz + 1

        midpoint = gain + Fraction(1, 2)
        yield period_at(midpoint + HYSTERESIS), period_at(midpoint - HYSTERESIS)


def table_bytes(nodes):
    header = [1, len(nodes), *(value for pair in nodes for value in pair)]
    header.extend([0xff] * (2 + NODE_CAPACITY * 2 - len(header)))
    return bytes(header) + b"".join(
        up.to_bytes(3, "little") + down.to_bytes(3, "little")
        for up, down in threshold_rows(nodes)
    )


def assembly_table(nodes):
    def db(values):
        return "    .db " + ",".join(f"0x{value:02x}" for value in values)

    table = table_bytes(nodes)
    header_size = 2 + NODE_CAPACITY * 2
    return "\n".join([
        f"period_min = {MIN_TICKS}",
        f"period_max_excl = {MAX_TICKS + 1}",
        "curve:",
        db(table[:header_size]),
        "curve_rows:",
        *(db(table[i:i + 6]) for i in range(header_size, len(table), 6)),
        "",
    ])
