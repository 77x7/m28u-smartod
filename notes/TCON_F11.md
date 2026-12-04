# M28U F11 Novatek TCON neutral overdrive

[V] means verified from supplied bytes, source, disassembly, or the named offline test.
[H] means inferred protocol semantics or behavior awaiting a physical check.

## Port and LUT coverage

- [V] The base is F11 SHA-256 `1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0`.
  The port changes three regions. `05:C524` redirects to `05:FF00` (3 bytes).
  The trampoline replays `44 03 F0`, calls `14:E000` through the stock bank gate,
  restores the caller's registers, and jumps to the stock `RET` at `05:C527`
  (74 bytes). The payload occupies `14:E000–E7DD` (2,014 bytes). It fits the
  assigned space above `14:E000`.
- [V] The F10 input diff has precisely the three regions recorded in
  [FINDINGS.md](FINDINGS.md#2-the-existing-f10-mod-diff-stockmod-v). The Keil map
  places the four AUX routines in the injected region. Its entry directly
  calls the C main at `14:E000` and bypasses the Keil startup at `14:E665`.
  The rebuild follows the community `uv/code.c` hardware handshake and
  uses SDCC to produce a reviewable implementation with stack-local scratch.
- [V] Both native AUX reads must successfully identify OUI `38 EC 11` at
  DPCD `0x00400` before either port receives the native write `C0` to
  `0x00102`. Each table requires the I²C marker sequence from the F10
  code for both ports. Rows are written in ascending order, TCON1 first
  for each row. The strided column is stored contiguously and is written
  after row 15 of each table.
- [V] The supplied RAM dump has three identical 289-byte tables at
  `0x6800`, `0x6A00`, and `0x6C00`. The untouched 16-byte row at
  `base+0x000` is already all `00`. The untouched 16-byte row at
  `base+0x100` is already all `FF`. The final 17 bytes at
  `base+0x110` are now transmitted as `00 10 20 30 40 50 60 70 80 90 A0 B0 C0 D0 E0 F0 FF`,
  including the already-correct black and white endpoints. [H] Interpreting
  the final 17 values as the previous-white column follows the absolute-code
  diagonal and their relationship to the previous-240 column.
- [V] The port keeps the pre-write one-byte terminating read, address prefix,
  three-byte maximum payload groups, middle-of-transaction writes, terminating
  write, ten marker attempts, ten attempts per row/column block, timeout retry
  enable, and status polling. Each early AUX failure goes through FIFO and IRQ
  cleanup. The port caps read retries at seven and bounds the reply count by
  the caller's buffer. A failed unlock stops the payload. A failed row resumes
  at its original start on the next attempt. The column uses five three-byte
  middle groups after the address/first value and a one-byte terminating group.

## F11 address evidence

[V] [Stock and patched disassembly](TCON_F11_disasm.txt) records the instructions
from the hashed inputs and patched output. The payload calls only functions
inside its linked code region. The trampoline uses the single stock bank-call
entry `00:0D17`, identical in the participating common regions. The F11
hook writes XDATA `0xD8F4` at `05:C526` before patching. The stock bank
helper `00:537E` writes bank shadow IRAM `0x2F` and XDATA `0xFFFF`,
using the stock bank offset from IRAM `0x30` at `00:0DFD`.

| External operand | F11 AUX1 site and use | F11 AUX2 site and use |
|---|---|---|
| A3 | `0F:B363`, mode, and `0F:C3AF`, transaction | `0F:AE86`, mode, and `0F:BE3E`, transaction |
| A4–A6 | `0F:B37B/B383/B391`, request header | `0F:AEA1/AEA9/AEB7`, request header |
| A7 | `0F:B3B3/C3D1`, request length minus one | `0F:AED9/BE60`, request length minus one |
| A8 | `0F:C3E4`, TX FIFO write | `0F:BE73`, TX FIFO write |
| A9 | `0F:B3DD/C41A`, reply masks | `0F:AF06/BEAC`, reply masks |
| AA | `0F:B405`, RX FIFO byte | `0F:AF34`, RX FIFO byte |
| AB | `0F:5B19`, FIFO reset bits | `0F:BE32`, calls the same FIFO reset body |
| AE | `0F:B3F1`, RX count | `0F:AF20`, RX count |
| B0 | `0F:C39E`, retry control, low-bit mask and OR `A0` | `0F:BE29`, same sequence |
| B1 | `0F:C3A9/B3CE`, flag clear and done/error poll | `0F:BE38/AEF7`, same sequence |

[V] These are pages `0x9D` and `0x9F`. The F11 sequences match the stock
F10 request, data, reply and retry register roles. `0F:B3BD` and
`0F:AEE6` both read the same calibrated delay count at IRAM `0x44`
as the original F10 payload. The F11 payload keeps that timing loop in
SFRs and avoids the original scratch counters at IRAM `0x43` and `0x46`.
The outer loop still runs 100 calibrated periods and the inner poll delay
one calibrated period.

[V] The I²C `0x62` and `0x60` address bytes, DPCD addresses and data,
and panel RAM addresses come from the F10 community source and dump.
They are remote protocol operands. [H] Their behavior on a particular
F11 monitor depends on the attached panel and link state.

## RAM and register safety

- [V] F11 startup sets `SP=0x55` at `00:5101`. The SDCC build uses
  `--stack-auto --fomit-frame-pointer`, regular DPTR XDATA operations
  for AUX registers, and stack-local IDATA buffers. It has zero added
  fixed RAM or bit state. The audit follows calls and branches in the
  linked bytes, checks instruction operands and balanced returns, and
  identifies only read-only IRAM `0x44` and bank-0 working registers
  below `0x80`. The trampoline saves and restores those registers,
  ACC, B, DPTR, and PSW.
- [V] The static bound is 54 bytes above payload entry and 71 above the
  hook SP, including the trampoline's saved registers and pending bank
  return addresses. The trampoline bypasses AUX above hook SP `0x7F`
  after replaying the stock write, leaving at least 57 bytes above the
  highest possible regular payload stack position for interrupts. The
  simulator saved all stock globals through IRAM `0x55` and compared
  their canaries after return. The largest observed growth at the hook
  was 67 bytes.
- [V] The observed stock IRQ entry at `00:538A` saves bank-0 registers
  and the other nontrivial stock entry prologues switch banks or save
  the registers they use. The port leaves interrupt enable untouched.
  [H] Full worst-case nested ISR depth and contention for AUX hardware
  at the hook have not been measured. The 57-byte allowance is a static
  budget for stock IRQs, not an observed IRQ peak.

## Offline test and limits

[V] uCsim 0.9.9 executes the actual F11 hook tail, trampoline, stock bank
stub and payload copied from the verified patched image. The simulator uses
a flat ROM projection of the participating addresses plus a synthetic caller.
XDATA breakpoints implement both fake AUX controllers. The assertions check
cross-port transaction order and per-address byte order against the supplied
RAM dump, the final value of every byte of each of the six tables, saved IRAM
and registers, and stock return.

| Scenario | Result |
|---|---|
| Both OUIs match | 708 AUX requests, 1,542 TCON byte writes, six neutral tables |
| One NACK during the first TCON1 row | 711 requests, address replay, 1,543 TCON byte writes, six neutral tables |
| OUI mismatch on TCON1 | One OUI read, zero DPCD/TCON writes |
| OUI mismatch on TCON2 | Two OUI reads, zero DPCD/TCON writes |
| Hook SP `0x80` | Stock write replayed, zero AUX requests |

[V] The patched image is
`18c130ea5b268198286f9204a4d1ecf11ea73ee4e70bc68c77142413174770af`.
`verify-patch` compares the complete image against the stock image with
only the three specified replacements. Build, static audit, simulation,
patch verification and repository test commands are in [the command evidence](TCON_F11_verification.txt).

[H] The fake AUX device models protocol ordering and values. It does not
measure link timing, firmware flashing behavior, interrupt nesting, or the
monitor's visual response. The marker bytes at offsets `0x112` and
`0x117` are part of the rewritten column, so reentry with already-modified
volatile RAM can fail the stock marker gate. A panel reload from its own
stock flash should restore the gate's expected values.

## Future hardware check

1. On a separately authorized F11 test unit with an independently verified
   recovery image, check initial link acquisition and a full panel power cycle.
2. Using the established TCON readback workflow, check both OUIs and read all
   six LUT copies after the patched init path. Compare all 289 bytes per copy.
3. Measure transitions from full white to mid-gray on both halves across
   refresh modes. Check AUX errors, timeouts and any observable init delay.
4. Verify another cold power cycle reloads stock TCON RAM before the hook runs.

## Review fix (2026-12-04, parent)
- Terra finding: a short I2C-over-AUX read was continued with `ADDR_L = low + offset`, which changes the I2C slave address. Now a short reply on an I2C command (`command & 0x80 == 0`) fails the transfer and the caller's retry loop repeats the whole read. Native AUX reads still continue at `low + offset`.
- Rebuilt: payload 2054 bytes, patched image sha256 `43c305d1a2fb5d793eae7719453825b290596a6f24a55af8246dded240ff5db1`; simulator: six neutral LUTs, NACK recovery, OUI-mismatch zero writes, all pass.
- Not changed (accepted): SP guard after two pushes (hook SP is ~0x55-0x80 in practice); a block that fails 10 times is skipped and later rows still written (each LUT row is independent; the next panel power-up retries).
