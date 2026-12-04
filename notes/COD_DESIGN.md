# F11 continuous Smart OD

`cod-f11` targets the 1,769,472-byte F11 image with SHA-256
`1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0`.
The resulting image SHA-256 is
`b2c9ec7c7d189cc63c1f70931930344adcc4c79e439aa74ff61355b2dd1f2459`.
[V] denotes firmware bytes, register DB evidence, or an observed simulator result.
[H] denotes hardware behavior that still needs confirmation on the RTD2718QD.

## Hook and storage

| Location | Length | Evidence and use |
|---|---:|---|
| `00:E1FA` | 3 | [V] Stock `12 0F AD` is one call in the main loop at `00:E1E6–E21F`. The replacement `12 FE 38` returns to the next handler at `00:E1FD`. |
| `00:FE38` | 36 | [V] FF padding after the `00:FE33` thunk. The trampoline calls `0FAD` first. It reads OSD mode and dispatches COD only for mode 1. |
| `14:BFDE` | 552 | [V] FF padding. The worker guards the measurement, samples and checks the period, and changes only the gain register when needed. |
| `14:DE00` | 66 | [V] FF padding. Version, curve nodes, and the integer decision thresholds. The patch builder bounds this area at `14:E000`. |
| `00:0FAD`, `00:0C33`, `08:D016` | | [V] `90 D0 16 02 0C 33` loads the timer handler address and jumps to the bank-8 stub. The callee enumerates 21 timer slots at `08:D016–D08D`. |
| `00:0D17`, `00:5350`, `00:5300`, `00:537E`, `00:0DFB` | | [V] The bank-14 stub pushes the bank-0 return selector and the target. Selectors write XDATA `FFFF` and the IRAM `2F` shadow. `0DFB` adds the existing slot base in IRAM `30`. |

[V] The only stock entry invoked explicitly is the original timer call. The trampoline
runs it with the arguments and register state present at the original call site.
The following instruction at `00:E1FD` is an argument-less handler call
(`00:0FB3` loads `08:D1F1`). The main-loop power test consumes carry at
`00:E1EC`, before the hook. The patch still preserves the timer's post-return
ACC, B, DPTR, PSW and R0–R7. The trampoline saves ACC, DPTR and R0 around banking.
`00:537E` preserves ACC through the switch by exchanging it with R0, and
`00:0DFB` saves and restores PSW around its addition. The worker saves B, PSW,
and R1–R7. Stock mainline uses register bank 0. The interrupt wrappers select
banks 1–3 or preserve bank-0 registers, and restore the interrupted PSW.

[V] **State location is the existing gain register and the hardware stack.**
`03A3` already retains the last programmed gain. The RTD2797UPM register DB
row `DELTA_GAIN` calls the field RW4, with immediate readback and application on
DVS falling. Each call reads this pending value and uses it as the hysteresis
and step-limit history. A stock gain write automatically becomes the history
for the next eligible pass. [H] The F11 scaler is expected to expose the same
pending-value readback as the reference DB. Confirm on hardware.

[V] The worker has no XDATA/IDATA array, overlay, initialization, or fixed RAM
allocation. It writes only its saved registers and five sample bytes to
positions owned by the current 8051 stack frame. Reset `00:50DC–5104` clears
IDATA, clears XDATA `C500–FAFF` and sets SP to `55`. The initialization
interpreter starts from `00:5142` with DPTR `40F3` and exits via
`00:5107 → 00:3689 → 00:E1E6`. The banked main entry leaves a two-byte
return selector, producing SP `57` before the call at `E1FA`. Stack
slots exist only after startup and are released before main resumes. No part of
the boot clears, initialization data table, or runtime memset address space is
repurposed. The old community mod declares scratch at fixed IDATA `31`, `43`,
`44` and `46` in `uv/code.c`. This worker allocates no such fixed scratch.

## Guards and timing inputs

| XDATA | Required condition | Stock or register evidence |
|---|---|---|
| `03A1`, `03A3`, `D0F3` | `03A1 & C8 == C8`, `D0F3 & 7 == 1` | [V] `13:F9E2` tests enable bits 7:6. `13:D84D–D852` sets bit 3. `13:FC45–FC4A` writes gain. `0D:EE04` selects Smart OD and the mode setter at `14:BB5B–BB62` updates the low three bits. |
| `D8DB`, `D8E0` | One region (`D8DB & 3 == 0`), stock display-check state with no queued transition (`D8E0 == 03`) | [V] `08:C7FE–C805` computes `(D8DB & 3)+1` as the number of regions. `08:C7D4` extracts the low nibble of `D8E0`. The judge's state-2 branch at `08:9561` completes display setting via `08:95ED–95FC`: switch to state 3, queue action 5. `08:95A2–95A4` also returns to state 3 when setting fails. `08:BB7F–BB8B` takes the queued state from the high nibble, and `08:BBD6–BBDB` queues state 4 for retry. |
| `D860–D862`, `D509` | Region 0 events `D860 & 0B == 01`, state `D861 == 04`, no queued action `D862 == 00`, `D509 & F0 == 00` | [V] Region records use a four-byte stride. `08:C791/C7A5/C7DB` calculate event/state/action pointers. `08:B677–B69E` maps action 5 to active state 4 and clears the action. `08:85C9–85DE` sets confirmed bit 0, `08:DDB4–DDB6` sets double-check bit 1, `08:A3AD–A3AF` clears it on success, `08:DDC6–DDC8` sets bit 3 during measurement setup, and `08:B18C–B191` clears it. `08:BB33–BB67` uses `D509[7:4]` to handle a pending mode reset. |
| `0158`, `4007`, `3000–3003` | M2PLL on, clock profile `4007 & 1F == 14`, measurement powered, continuous and complete, error `3003 & F3 == 0` | [V] `12:632E` tests `0158[0]`. `12:633E` tests `4007[4]`. `12:61C6–61D8` divides firmware constant `0x055B18 = 351000` by the low nibble of `4007`. State/mask fields in the Realtek DB's page-30 rows; stock checks `3003` at `12:921A/9224`. The worker compares mux and half-clock selector bits in `3000` across capture and commit. [H] Effective clock is 87.75 MHz. The supplied 4K60 reading agrees at `650×2250`, but independent modes/inputs still need measurement. |
| `3005/3006`, `3008/3009` | HS 128…8192 ticks, VS 200…16384 lines, product 527,820…3,694,736 ticks | [V] Stock reads the results at `12:92F3` and `12:9318` with high-byte masks 1F and 3F, and adds one at `12:6210`. Unsigned 16×16 multiplication keeps all four bytes until overflow rejection. [H] The window covers 24–165 Hz with margin (about 23.75–166.25 Hz). The broad component limits admit common lower-resolution signals and stretched VRR vertical blanking. |

## Shared measurement and check windows

[V] F11 configures page 30 synchronously in `12:DC65–DCEC`: select the input
via `00:1EB9 → 07:C34F`, clear start/continuous, configure, then set bits 5 and 0
at `12:DCE3–DCEB`. `12:917B` performs another setup/poll pass before
`12:921A–922E` checks errors and calls the stock pop helper at `12:65CA`.
It then consumes the latched values in one call through `12:9397`. Calls to
`12:917B` are at `12:B0C7/B61E/BC32`. A separate stock path at
`12:BEAB–BEB6` also pops before reading VS and repeats inside its own loop.
The direct page-30 result sites in both paths consume their own snapshot.
The apparent `09:E464` immediate for `3003` cuts across adjacent data bytes.

[V] The hook runs synchronously after the judge (`00:E1F4 → 08:9496`) and
timer and before source/mode handlers. The known readers do not yield between
their own pop and read. The SysTimerHandler returns before the patched worker
runs. Region 0 active, zero queued action/reset, mode-display-check and the
confirmed/measurement flags exclude setup spread across main-loop passes. The
one-region gate avoids taking a snapshot for a background region. The worker
does not hold or clear any scheduler flag.

[V] Stock IRQ entries at `0003/000B/0013/001B/002B/0043` use the common
wrappers at `53FE/5542/54E6/555F/538A/5187`. Timer0 and Timer1 only touch
`FFF4`. Timer2 increments IRAM `2D:2E`, accesses MCU registers and invokes
`0B37` for GPIO/timer service. The DP/AUX, DDC and extra IRQ branches dispatch
to separate paths through the common thunks. The known pop/read functions use the
foreground path and stock bank-0 register convention. This is a bounded static
audit of known page-30 consumers. Computed register paths elsewhere in the
image are not ruled out by a literal-address scan. The worker masks all 8051
interrupts inside each short transaction, so an interrupt cannot interleave a
CPU write even if an indirect access to the same registers exists.

| Window | Closure |
|---|---|
| OSD skip or unlocked preflight → capture | Treat the first checks as read-only hints. `JBC EA` atomically acquires the capture window and its complete guard repeats before strobing. Preserve an already-disabled caller. |
| Stock setup or prior pop → COD pop | Foreground execution is serialized and only active, settled single-region state is eligible. The next stock reader in either observed path issues its own pop. |
| Page status read → strobe → split high/low reads | EA remains masked. The strobe changes bit 6 using the exact stock RMW transform at `12:65CA`. It preserves the other writable control bits. Check continuous, ready and error status again after the strobe. The chip's latch provides the snapshot. |
| Captured result → arithmetic → gain decision | Keep all inputs in the frame. Reacquire EA protection for commit and require identical mux and four latched result bytes, plus valid state, clock and measurement status. An equal sample is sufficient for the computed gain. |
| Prior gain read → comparison → write | Compare the pending `03A3` byte again inside the commit window. If another path changed it, discard the candidate. Write at most once, with a value different from the last read, before restoring EA. |

[H] Peripheral status can change asynchronously inside an 8051 instruction
sequence. There is no multi-register hardware transaction. The final status
read is adjacent to the gain comparison/write, and a rejected read leaves the
last pending value alone. Physical tests must confirm that the stock pop with
continuous mode set does not restart one-shot measurement, that all result
bytes belong to one latch, and that AUX/DDC latency stays acceptable with the
measured IRQ mask lengths. Result-based rejection happens after the pop
because the new result is needed for the bounds check.

## Gain curve and retuning

The ideal curve clamps below 48 Hz to `08`, rises linearly to `10` at 144 Hz,
and clamps above 144 Hz. For a current integer gain `g`, advance one count
when the interpolated gain is at least `g + 5/8`. Decrease one count when it
is less than `g - 5/8`. The gap around each half-step is 1/4 gain count
(3 Hz on the initial curve). Values outside the curve's output range,
including stock `94`, are clamped immediately to the nearest endpoint before
normal stepping. All emitted gains are ≤ `40` and have bit 7 clear. No
timebase is reserved. Slew rate is one count per successful main-loop pass and
the stock hardware latches the pending value on a display-VSync edge.

The ROM implements that linear interpolation exactly at its quantized
hysteresis boundaries, without a run-time divide. The builder inverts the
segment containing each half-step to obtain both threshold frequencies.
It converts each to `floor(clock / threshold_freq) + 1`. The worker compares
integer period with those stored limits, using `ticks < up` and
`ticks >= down`. The host reference independently interpolates in frequency
with rational arithmetic before applying the same step rule.

At `14:DE00`, byte 0 is format version 1, byte 1 is node count, then eight
two-byte node slots hold `(whole Hz, gain byte)` with unused slots set to FF.
The first threshold row is at `14:DE12`. Each row is two little-endian 24-bit
period limits (up then down), indexed by the lower gain of the adjacent pair
minus the first node gain. Nodes must have strictly increasing frequencies
from 24 to 165 and non-decreasing gains from `00` to `40`. The worker reads
the node count and endpoint gains directly from ROM.

1. Edit `cod/curve.json` with the calibrated nodes.
2. Run the build command in `COD_VALIDATION.md` to regenerate the version-1 patch spec.
3. Check that the hook, trampoline, and worker entries stayed byte-identical. The fourth entry contains the complete calibration and fits in at most 402 bytes. Apply that entry to a stock-based spec to retain base and expected-byte verification.

## Simulator and timing budget

[V] 140 uCsim cases watch writes to both `3002` and `03A3`. The ascending and
descending sweeps cover 48/60/90/120/144 Hz with ±1 line jitter, bounds and
multiply carries, every non-Smart mode, an unstable display, both stock slot
base values, and changes to mode, gain, mux, latch and status during the
interruptible phase. Five retuned cases exercise the full 0–64 gain range and per-row addresses beyond one page. The harness reads back gain, return bank, EA, SP and
saved CPU registers. It uses the original common banking instructions
and a simulator-only timer fixture to check call order and clobbers.
uCsim uses flat CODE and plain XDATA. The fixture observes writes to the bank
selector register and IRAM shadow, with banking code real and scaler register
side effects supplied by test inputs.

[V] Maximum stack growth was 28 bytes (`57→73`) with no nested ISR in the
test. In the stock timer part the added trampoline call costs two stack bytes.
During the worker the maximum is the 2-byte hook call, 4 saved trampoline
bytes, 4 bank-call/return bytes, 9 saved worker bytes, 5 sample bytes and
two nested 2-byte local calls. Stock interrupt frames add on top when EA is
enabled. The hardware stack extends into upper IDATA and boot clears it
through FF.

[V] Maximum modeled hook path including the timer fixture was 896 classic
8051 machine cycles. On the profiled gain-down path, capture and commit held
EA clear for at most 158 and 173 classic cycles respectively. Multiply,
threshold lookups and most state traffic run with EA enabled. [H] At a
27 MHz clock with a classic 12-clock cycle those numbers correspond to about
400 µs total and 71/77 µs masked. Realtek's clock and MOVX timing must be
measured for a physical latency claim.

## Hardware checklist

1. On the stock comparison and F11 patch, check HDMI 4K60 and a second stable rate. Record `D8E0`, `D860–D862`, `D509`, `0158`, and page 30 to confirm eligibility and the 87.75 MHz conversion.
2. On HDMI 2.1 and DP, sweep real VRR through 48/60/90/120/144 Hz and LFC while recording VS and pending gain. Check response time, overshoot, and gain stability near the Schmitt boundaries.
3. Switch inputs, refresh, HDR, VRR, sleep/wake, and power states. Confirm stock gain is left alone during setup and the patch resumes once the region is stable.
4. Verify every non-Smart OD preset and SDR sRGB behavior. Exercise HDCP protected playback, OSD controls and DDC traffic with Smart OD operating.
5. Check DP AUX/link errors and HDMI dropout indicators while OD is active. Compare worst-case timing with stock and confirm continuous pop and immediate gain readback on RTD2718QD.

The patched disassembly and command outcomes are in [COD_VALIDATION.md](COD_VALIDATION.md).

## Review notes (2026-12-04, parent)
- Terra: samples outside ~23.75-166.25 Hz keep the previous gain. Accepted by design: the panel tops out at 144 Hz and LFC keeps the delivered rate above the VRR floor, so out-of-range reads mean a glitch or a mode change, where holding the last gain is the safe choice.
- Terra: stack growth 0x57-0x73 not proven against live IRAM data. Accepted: F11 sets SP=0x55 at boot (Keil places ?STACK after all IDATA), so everything above SP belongs to the stack; stock code at this main-loop level already nests deeper (TCON simulation of the stock init path peaks at SP 0x9E).
