# RE_STROBE — Aim Stabilizer Sync vs AMD FreeSync Premium (F11 stock)

Target: Gigabyte M28U, `firmware/M28U_F11_stock.bin`,
sha256 `1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0`.

Question being answered: *why does "Aim Stabilizer Sync" (BFI) show strong double
images when the OSD "AMD FreeSync Premium" row is ON, at the same fixed 144 Hz,
and clean when that row is OFF?*

Every claim below is tagged:

* **[V]** verified from the image bytes, with `bank:addr` (bank = hex, file
  offset = bank*0x10000 + addr).
* **[H]** hypothesis; consistent with the bytes but not proven by them.

Reproduce all of it with:

```
python3 -I tools/ev_strobe.py > analysis/strobe_evidence.txt
```

The evidence file is committed alongside this note; every `[V]` line quotes a
window that appears in it.

---

## 0. What this note does and does not settle

Settled:

1. The two OSD rows, their item ids, the text ids they draw, and the *single*
   predicate the whole firmware uses to mean "FreeSync is active".
2. That no scaler register write is gated per-frame by that predicate: the
   FreeSync predicate appears at exactly 12 code sites and none of them touches
   the PWM / display-path registers.
3. That the MCU PWM block — the only backlight-capable block the scaler owns —
   is never put into VS-reset mode anywhere in the image, so it cannot be
   generating a VS-locked strobe pulse as written.
4. The one numeric value the firmware derives from the FreeSync predicate
   (`0` vs `100`) and the two places it is consumed.

Not settled (see §4):

1. Which *hardware* register actually drives the backlight strobe on this PCB.
2. Which single bit inside the FreeSync predicate is the OSD toggle state.
3. Whether the `0/100` value reaches the strobe at all.

Because (1) is unsettled, **no byte-level patch is recommended.** §4 gives the
reason and two one-byte experiments, each labelled as an experiment.

---

## 1. Q1 — OSD items and XDATA state

### 1.1 The Picture-page (page 0x19) row table  [V]

`03:571F` is the row table for OSD page 0x19:

```
03:571F = 07 10 08 0b 0c 0d 14 16
```

The row builder at `03:91E0` does `MOVC A,@A+DPTR` on that base and dispatches
by subtract-and-test:

| row byte | handler | what it draws |
|---|---|---|
| `0x07` | `03:9207` | Aim Stabilizer / Aim Stabilizer Sync label |
| `0x08` | `03:925F` | Black Equalizer |
| `0x0B` | `03:927B` | Display Mode (text 0x43) |
| `0x0C` | `03:9296` | Overdrive (text 0x44) |
| `0x0D` | `03:92B5` | AMD FreeSync (text 0x46) |
| `0x10` | `03:9243` | text 0x0C |
| `0x14`,`0x16` | — | fall through to the loop end at `03:92D8` |

Both rows therefore exist and are reachable. (An earlier note assumed 0x06
first and 0x0D unreachable; the table above replaces that.)

### 1.2 Aim Stabilizer Sync — item `0x07`  [V]

`03:9207`:

```
03:9207  90d11e   MOV DPTR,#0xD11E
03:920A  e0       MOVX A,@DPTR
03:920B  30e01b   JNB ACC.0,0x9229     ; bit0 clear -> 0x41
03:920E  12942b   LCALL 0x942B         ; predicate for item 7
03:9211  700b     JNZ 0x921E
03:9213  1266af   LCALL 0x66AF
03:9216  7442     MOV A,#0x42          ; "Aim Stabilizer Sync"
...
03:9231  7441     MOV A,#0x41          ; "Aim Stabilizer"
```

* `D11E.0 = 1` → text id `0x42` ("Aim Stabilizer Sync").
* `D11E.0 = 0` → text id `0x41` ("Aim Stabilizer").
* The two call targets `0x67D2` / `0x676D` are the same text-queue code entered
  at two offsets and differ only in the attribute bytes they queue
  (`03:67D2` writes `0x40`; `03:676D` is entered from `03:676B` with
  `MOV A,#0xCF`). They are the highlighted vs normal rendering of the same
  label, and neither reads an Aim on/off value.

**`D11E.0` has no writer in the image.** Exhaustive search for
`MOV DPTR,#0xD11E` finds 58 sites; the only read-modify-writes are
bit 1 (`00:5AFA`, ANL 0xFD), bits 5–7 (`03:8665`, ANL 0xDF + ORL R7 from a
nibble), bit 6 (`14:BBE7`, ORL 0x40), bit 7 (`14:B9FB`, ORL 0x80).
Bit 0 is only ever *read*: `03:9207` (this label) and `03:9F17` (item `0x39`
is greyed when the bit is set).

The Aim row's *enable* predicate is `03:9D86` (item `0x07` in the table of
§1.3), and it is rate-gated [V]:

```
03:9D86  DPTR=D143 ; @DPTR != 0            -> greyed   (only on the Picture page)
03:9D8F  DPTR=C9F0 ; LCALL 0x6881
03:9D96  R7:R6  -  0x0063 ; JC greyed      -> C9F0 must be >= 0x0063 (99)
03:9DA1  LCALL 0x2BC1 ; JC greyed          -> second gate
03:9DA9  LCALL 0x2D2F ; JC greyed          -> third gate
03:9DB1  LCALL 0x6D51 ; JNZ -> enabled (0x9F64)
```

So "Aim Stabilizer" is only selectable when `C9F0 >= 99`. What `C9F0` measures
is not established here [H]; it is a heavily used 16-bit quantity
(`00:6CEA` is one of its setters).

Back to `D11E.0`: since no writer exists, either it is set by a block copy from
a settings image, or it is a board/model capability that is never changed at
runtime. Treat it as a **capability flag that selects the "Sync" naming**, not
as the Aim on/off state [H] — and note that no per-item "Aim = on" byte was
located anywhere in the image.

### 1.3 AMD FreeSync — item `0x0D`  [V]

`03:92B5` → `03:9469` → `LCALL 0x9CDA` with `R7 = 0x0D`, then draws text `0x46`.
`0x9CDA` is the shared predicate dispatcher: it stores the item id in `C9E1`
and calls `0x3DAC` with the inline table at `03:9CF6`. `0x3DAC` is a
jump-table thunk, so the bytes at `03:9CF6` are `[addr_hi addr_lo key]`
triples. Decoded:

```
key 0x07 -> 03:9D86   key 0x0B -> 03:9E86   key 0x2C -> 03:9E13
key 0x08 -> 03:9E70   key 0x0C -> 03:9DBC   key 0x2E -> 03:9EE5
key 0x09 -> 03:9E70   key 0x0D -> 03:9EAF   key 0x7A -> 03:9F54
...  (full list in analysis/strobe_evidence.txt, section B)
terminator 00 00 -> 03:9F64 (= MOV R7,#0x00; RET, i.e. "enabled")
```

Return convention: `R7 = 0` → row enabled, `R7 = 1` → row greyed.

`03:9EAF` (the FreeSync row):

```
03:9EAF  122d05   LCALL 0x2D05
03:9EB2  ef       MOV A,R7
03:9EB3  7003     JNZ 0x9EB8        ; nonzero -> greyed
03:9EB5  029f64   LJMP 0x9F64       ; enabled
```

`0x2D05` resolves through the veneer at `00:2D05` (`MOV DPTR,#0xFD35;
LJMP 0x0C92`) to `0D:FD35`, which is purely page-dependent:

```
0D:FD35  MOV DPTR,#0xD143 ; MOVX A
         DEC A ; JZ -> R7=0x10     (D143==1, Display page)
         DEC A ; JZ -> R7=0x20     (D143==2, PIP/PBP page)
         otherwise R7=0
```

So **the FreeSync row is greyed only on OSD pages 1 and 2, and always enabled
on the Picture page.** Its state is not part of its own predicate.

### 1.4 The state variable the rest of the firmware uses  [V]

Everything else in the image asks the question through the veneer `0x2D41`
(`00:2D41 = MOV DPTR,#0xE019; LJMP 0x0BE7` → bank `04:E019`). `04:E019`
returns carry = OR of:

| term | how it is tested | address |
|---|---|---|
| `D6DB.0` | `JB ACC.0` | `04:E01E` |
| `D6DB.1` | `CLR C`, `RRC A`, `JB ACC.0` | `04:E023` |
| `D6DB.2` | `RRC A` ×2, `ANL A,#0x3F`, `JNB ACC.0` | `04:E027` |
| `D6D0.0` | `JB ACC.0` | `04:E039` |
| `D6D0.1` | `RRC A`, `JB ACC.0` | `04:E03D` |
| `D6D0.2` | `RRC` ×2, `ANL #0x3F` | `04:E041` |
| `D6D0.3` | `RRC` ×3, `ANL #0x1F` | `04:E049` |
| `D6D0.4` | `SWAP A`, `ANL #0x0F` | `04:E052` |
| `D6D0.5` | `MOV A,R7`, `SWAP A`, `RRC A`, `ANL #0x07` | `04:E058` |
| callee of `0x117B` | `LCALL 0x117B`, `JNC` | `04:E06C` |

`04:117B` is itself a veneer (`MOV DPTR,#0xF413; LJMP 0x0C7F`); its target bank
was not resolved here [H]. Routine end: `04:E075 RET`.

So `carry` is true if **any** of nine `D6DB`/`D6D0` bits is set, or if the
`0x117B` callee returns carry. **Which one is the OSD "AMD FreeSync Premium"
toggle is not proven [H].** The strongest external evidence for `D6DB` is that
the Display Mode row's grey predicate (`03:9E86`, owner-verified as "grey iff
OSD FreeSync is on") tests exactly this `carry`. The strongest internal
evidence for `D6DB` is that `04:E956` (R7 = 2/3) sets/clears `D6DB` bit 4 and
bit 5 from `R5.0`, and `04:F579` / `04:F588` ORL/ANL `D6DB` bit 0 / bit 1
behind the `32.2` flag — i.e. `D6DB` is the byte the mode-change code writes.

Practical consequence for any patch work: **you cannot cleanly "turn FreeSync
off in software" by clearing one bit**, because the predicate is a 9-bit OR
plus a subroutine call, fed from three different subsystems.

---

## 2. Q2 — the strobe programming path

### 2.1 The MCU PWM block (register names from `tools/awto-ddc/re/regmap/regs.tsv`)  [V]

| addr | name | fields |
|---|---|---|
| `FF3A` | `PWM_CK_SEL` | per-channel clock select |
| `FF48` | `PWM_EN` | `pwm_w_db_en[7]`, `pwm_width_sel[6]`, `pwm5..0_en` |
| `FF49` | `PWM_CK` | per-channel clock enable |
| `FF4A` | `PWM0H_DUT` | PWM0 duty high |
| `FF4B` | `PWM1H_DUT` | PWM1 duty high |
| `FF4C` | `PWM01L_DUT` | PWM0/PWM1 duty low (packed) |
| `FF4D` | `PWM2H_DUT` | |
| `FF4E` | `PWM3H_DUT` | |
| `FF4F` | `PWM23L_DUT` | PWM2/PWM3 duty low (packed) |
| `FF50` | `PWM4H_DUT` | |
| `FF51` | `PWM5H_DUT` | |
| `FF52` | `PWM45L_DUT` | PWM4/PWM5 duty low (packed) |
| `FF53` | `PWM_DUT_TYPE` | per-channel duty-type bit |
| `FF54` | `PWM_CNT_MODE` | per-channel counter mode |
| `FF47` | `PWM_VS_CTRL` | `pwm_dvs_select[6]`, `pwm5..0_vs_rst_en` |
| `FF90/91` | `PWM01_TOTALCNT` | PWM0 total count (MSB / LSB) |
| `FF92` | `PWM1_TOTALCNT_LSB` | |
| `FF93/94` | `PWM23_TOTALCNT` | |
| `FF95` | `PWM3_TOTALCNT_LSB` | |
| `FF96/97` | `PWM45_TOTALCNT` | |

`FF47` bit *n* = "reset channel *n* on VS", bit 6 = DVS select. That is the
only VS-synchronous strobe primitive the scaler has.

### 2.2 The code  [V]

`00:8A9B` is the per-channel apply routine. It takes a channel *mask* in `R7`
and dispatches by repeated `ADD A,#0xFE - 2 - 4 - 8 - 0x10`:

```
R7 = 0x01 -> 0x8AC3   PWM0
R7 = 0x02 -> 0x8AF6   PWM1
R7 = 0x04 -> 0x8B2F   PWM2
R7 = 0x08 -> 0x8B6F   PWM3
R7 = 0x10 -> 0x8BA8   PWM4
R7 = 0x20 -> 0x8BF1   PWM5
else      -> 0x8C42   RET
```

Each branch has the same shape (quoted for PWM0, `00:8AC3`):

```
00:8AC3  DPTR=FF3A ; A|=0x01 ; @DPTR=A     ; clock select
00:8ACA  DPTR=FF53 ; A|=0x01 ; @DPTR=A     ; duty type
00:8AD1  DPTR=FF4C ; LCALL 0x8014
                    LCALL 0x7F3B
                    DPTR=FF4A ; @DPTR=A    ; duty high byte
00:8ADE  DPTR=FF49 ; A&=~0x01 ; @DPTR=A    ; clock enable
00:8AE5  DPTR=FF54 ; A|=0x01 ; @DPTR=A     ; counter mode
00:8AEC  A=R4&0x0F ; R7=A
00:8AF0  DPTR=FF90 ; LJMP 0x8B66           ; total count MSB (+LSB)
```

So per channel: duty is written as a high byte plus a packed low byte, and the
period is a 16-bit total count. The exact arithmetic inside `0x7F3B` and
`0x8014` was not decoded here [H]; the *register roles* above are [V] from
`regs.tsv` and the code.

This routine is reached only through the veneer `00:29C3` (`90 8a 9b 02 0b 9b`),
i.e. from `LJMP 0x29C3`; the only such site is `05:FEEA`. `05:FEEA` is called
from bank `0x12` (timing/measurement code) at `12:5F1D`, `12:6C01`, `12:6C1B`,
`12:9118`, `12:AF03`, `12:F489`, `12:FC5F` — so PWM is (re)programmed when
timings change, not once per frame.

### 2.3 The decisive negative result: `FF47` is never armed  [V]

Exhaustive xref of `MOV DPTR,#0xFF47` finds exactly two sites:

```
00:BF90  MOV DPTR,#0xFF47 ; CLR A ; MOVX @DPTR,A        ; init: write 0
00:8C3D  MOV DPTR,#0xFF47 ; MOVX A,@DPTR ; MOVX @DPTR,A ; read + write back
```

The init site writes 0 (`regs.tsv` default is 0x00). The other site writes back
the value it just read. **No code path ever sets `pwmN_vs_rst_en` or
`pwm_dvs_select`.** A computed-address write cannot be excluded in principle
[H], but there is no direct one.

Therefore the writable PWM block runs free-running, not locked to VS. If the
backlight really is on one of these channels, the "sync" can only be
*period*-locked (period set to the measured frame period), which is exactly
what would produce a phase error that varies with the frame timing.

### 2.4 The only value the firmware derives from FreeSync  [V]

`14:BBC9` (bank 0x14 = Gigabyte custom bank) is:

```
14:BBC9  122d41   LCALL 0x2D41        ; carry = FreeSync active
14:BBCC  5003     JNC 0xBBD1          ; not active -> measure path
14:BBce  7f00     MOV R7,#0x00        ; active     -> return 0
14:BBD0  22       RET
14:BBD1  90d11e   MOV DPTR,#0xD11E
14:BBD4  e0       MOVX A,@DPTR
14:BBD5  c3       CLR C
14:BBD6  13       RRC A               ; ACC.0 = original D11E.1
14:BBD7  20e003   JB ACC.0,0xBBDD
14:BBDA  7f64     MOV R7,#0x64        ; 100
14:BBDC  22       RET
14:BBDD  7f00     MOV R7,#0x00        ; 0
14:BBDF  22       RET
```

The only caller is `04:8C5B`:

```
04:8C5B  1210a9   LCALL 0x10A9        ; veneer -> 14:BBC9
04:8C5E  90d6fb   MOV DPTR,#0xD6FB
04:8C61  ef       MOV A,R7
04:8C62  f0       MOVX @DPTR,A        ; D6FB = 0 or 100
```

**`D6FB` = 0 while FreeSync is active, else 100** (or 0 if `D11E.1` is set,
which `00:5AFA` clears — so in practice 100).

This is the *only* numeric quantity in the whole image whose value is chosen by
the FreeSync predicate.

### 2.5 Where that value goes  [V]

Only two consumers:

**(a) `0A:B088` — a percentage addend into a 16-bit accumulator**

```
0A:B088  DPTR=D6FB ; A=@DPTR ; R7=A ; R6=0
0A:B08F  LCALL 0x3A42              ; 16-bit normalise
0A:B092  MOV R3,#0x64              ; 100
0A:B094  LCALL 0xA20D              ; divide/multiply by 100
0A:B097  MOV 0x33,R6 ; MOV 0x34,R7
0A:B09B  DPTR=C9B3 ; A+=0x34 ; @DPTR=A   ; 16-bit add into C9B2/C9B3
```

**(b) `0C:CA76` — the whole block is skipped when the value is 0**

```
0C:CA76  DPTR=D6FB ; A=@DPTR ; JZ 0xCAD9     ; skip everything
0C:CA7C  DPTR=C9A5 ; A=@DPTR ; JNZ 0xCAD9    ; skip if C9A5 != 0
0C:CA82  ...16-bit subtract / clamp / LCALL 0x8D57, write D18D...
0C:CAD5  DPTR=D6FB ; @DPTR = 0               ; one-shot: clear after use
```

Both are integrator/ramp style code (`C9B2/C9B3`, `D18D` are 16-bit
accumulators used in dozens of places). `0C:CAD5` writing `D6FB = 0` after the
block means this is a **one-shot correction that is disabled in FreeSync
mode**, not a steady-state strobe parameter.

[H] That reads like the frame-period/timing servo being turned off under VRR.
It is *not* proven to reach the backlight.

### 2.6 So where is the strobe?

The evidence says the scaler firmware, as written:

* has exactly one backlight-capable block (MCU PWM) and never arms its VS-reset;
* has no register in `regs.tsv` for BFI/strobe/black-frame;
* has no code path from the FreeSync predicate to any display-path register;
* has exactly one FreeSync-gated number (`0/100`) and it feeds a disabled
  timing servo.

That leaves three explanations, all [H]:

1. **Period-locked strobe.** The PWM period is set from the measured frame
   period; under FreeSync the measured period wobbles/quantises, the strobe
   phase walks, and the eye sees two edges per frame. With FreeSync off the
   period is exact and the phase is stable.
2. **Panel/TCON-side BFI.** The "Aim Stabilizer" pulse is generated downstream
   of the scaler (TCON or LED driver), triggered by a VS/DE edge whose
   `DPF_CTRL_0.vs_bs_or_be` (B530 bit 3) / `MSA_VTTE_0` (B610) setting differs
   in FreeSync mode. Nothing in bank 0x14 gates those writes on the FreeSync
   predicate, so this would have to be indirect.
3. **Frame pacing, not strobing.** Under FreeSync the scaler holds/repeats
   frames, so the strobe lands on two different parts of the same frame. The
   visual result is identical to a mistimed strobe but the fix is in the frame
   path, not the backlight path.

Explanation 1 or 2 is required to make a backlight patch meaningful; 3 would
mean no backlight patch can help.

---

## 3. Q3 — every branch where FreeSync state changes behaviour

The predicate `carry(04:E019)` appears at exactly these 12 sites
(`LCALL 0x2D41`; there are no `LJMP` forms):

| # | site | test | FreeSync active | FreeSync inactive |
|---|---|---|---|---|
| 1 | `03:5AED` | `D143 != 0` → take the same branch as "active" | write `0x07` via `0x6BD7`'s pointer is **skipped** → instead `INC A` on the existing byte (`03:5AFD`) | `MOV A,#0x07` stored (`03:5AF5`) |
| 2 | `03:8262` | `CLR A; RLC A` | `C9E9 = 1` | `C9E9 = 0` (scratch byte, rewritten by 100+ other sites — do not rely on it) |
| 3 | `03:9E86` | Display Mode row predicate | row **greyed** | row enabled (unless `D0E9.0` set) |
| 4 | `0D:FE25` | `JNC` | `DPTR = 0x595C`, 3-byte constant `FF 58 38` (`0D:E973` MOVC) | `DPTR = 0x5959`, `FF 57 17` |
| 5 | `14:65A1` | `JC` + `D120 >= 1` | `D120 = 0` (`14:65AE`), skip the rest | normal path |
| 6 | `14:717E` | `JC` + `D143==0` + `D0E9.0` | `D0E9 |= 0x02` (`14:7193`) | `D0E9 |= 0x01` (`14:719B`) |
| 7 | `14:860F` | `JC` → falls through only when carry **clear** | returns `R7 = 0` (blocked) | continues into the Super-Resolution path |
| 8 | `14:A125` | same shape as #6 | `D0E9 |= 0x02` (`14:A13A`) | `D0E9 |= 0x01` (`14:A142`) |
| 9 | `14:ADA1` | `JC` + `D132 & 3 == 2` + `0x2D6B` carry | returns `R7 = 2` | returns `R7 = 0` |
| 10 | `14:BBC9` | `JC` | returns `0` → `D6FB = 0` | returns `100` (or 0 if `D11E.1`) |
| 11 | `14:BDE1` | `JC` | returns `0x23` | returns `D133 & 0x7F` |
| 12 | `14:BDF1` | `JC` | returns `0x1E` | returns `D134 & 0x7F` |

Side-by-side, the *only* two that write a hardware-adjacent quantity are #4
(a 3-byte constant) and #10 (the 0/100 value). Everything else is OSD
enable/grey logic or stored menu state (`D0E9`, `D120`, `D132`).

Two nearby branches that look strobe-relevant but are **not** gated on
FreeSync:

* `0F:8EF4` — on OSD item change: `B530 &= 0x7F` (`disp_en = 0`) and
  `B51E &= 0x7F`. This runs for every item change, not per frame.
* `0F:8280` — reads `B60E/B610/B611/B612/B613/B614/B615/B618` and formats them
  as OSD text (`0x000B`, `0x0012`, `0x0014`, `0x0018`, `0x001A`): this is the
  Information page displaying the timing registers, not programming them.

---

## 4. Q4 — patch

### 4.1 Why no patch is recommended

1. **The strobe register was not identified.** The MCU PWM block is the only
   backlight-capable block and its VS-reset is never armed (§2.3). `regs.tsv`
   has no BFI/strobe register. Changing a PWM duty or total count would change
   *brightness and flicker frequency*, not the phase relationship that causes
   the doubling.
2. **The one FreeSync-gated value is a one-shot integrator correction, not a
   strobe parameter** (§2.5). Forcing it to `100` in FreeSync mode changes
   `C9B2/C9B3` and `D18D` accumulation with unknown follow-on effects.
3. **The predicate itself cannot be patched safely.** `carry(04:E019)` is a
   10-bit OR fed from three subsystems and consumed by 12 sites including the
   Display Mode interlock and a Super-Resolution blocker. "Patching FreeSync
   off" is not a one-byte change, and every one of the 12 consumers would flip.
4. **The remaining explanations (§2.6, 2 and 3) are outside the bytes
   analysed.** If the pulse is generated by the TCON or if the cause is frame
   pacing, no scaler byte patch can fix it.

### 4.2 Two one-byte experiments (each needs flash + revert)

These exist so the hypothesis can be tested, **not** as recommended changes.
Both are single bytes, both are in bank 0x14, both are reversible by
re-flashing.

**P1 — make the FreeSync-active path yield 100 instead of 0**

| field | value |
|---|---|
| bank:addr | `14:BBCC` |
| file offset | `0x14BBCC` |
| expect | `0x50` (`JNC 0xBBD1`) |
| new | `0x80` (`SJMP 0xBBD1`) |

Effect [H]: `D6FB` becomes 100 while FreeSync is active, so `0C:CA76`'s
integrator block runs and `0A:B088` adds its full percentage. If the doubling
is caused by that servo being disabled, this removes one contributor to it.

Risk: it also flips whatever else consumes the same accumulator; nothing in the
image proves `D6FB` reaches the backlight.

**P2 — force the FreeSync-inactive 3-byte constant**

| field | value |
|---|---|
| bank:addr | `0D:FE28` |
| file offset | `0x0DFE28` |
| expect | `0x50` (`JNC 0xFE2F`) |
| new | `0x80` (`SJMP 0xFE2F`) |

Effect [H]: `0D:E973` would always fetch `FF 57 17` instead of `FF 58 38`.

Caveat: **no caller of `0D:FE25` was found** — not by `LCALL`, `LJMP`, or an
argument to the `0x0B9B` veneer table. It may be dead, or reached by a computed
jump. Treat P2 as a probe for whether it *does* anything, not as a fix.

### 4.3 What would actually settle this

1. Read `FF47` (and `FF4A..FF52`, `FF90..FF97`) over I2C **at runtime** in the
   two OSD states at fixed 144 Hz. If they differ, the strobe is the PWM block
   and the patch belongs there. (Read-only; requires the DDC/I2C path this
   note deliberately did not touch.)
2. Scope `B530` bit 3 (`vs_bs_or_be`) and `B610` (`MSA_VTTE_0`) in the same two
   states. If they differ, the cause is blanking placement, not the backlight.
3. Only then choose a patch; anything earlier is a guess with a flash cost.

---

## 5. Evidence index

`analysis/strobe_evidence.txt` (generated by `tools/ev_strobe.py`):

| section | contents |
|---|---|
| A | row table `03:571F`, row builder `03:91E0` |
| B | raw + decoded `03:9CF6` dispatch triples |
| C | `03:9207` Aim label branch |
| D | `03:9D86` item 7 predicate |
| E | `03:9EAF` item 0x0D predicate, `03:9F64` |
| F | full `04:E019` carry routine |
| G | all 12 `LCALL 0x2D41` sites |
| H | `14:BBC9` and caller `04:8C5B` |
| I | `D6FB` consumer windows |
| J | `0D:FE25`, MOVC fetcher, `0D:5959/595C` data |
| K | `14:BE01` / `14:BE21` immediate triples |
| L | PWM dispatcher + `FF47/48/53/54` xrefs |
| M | `regs.tsv` rows for the PWM block |
| N | `0F:8EE4` item-change handler |
| O | `D11E` xref census |
| P | the FreeSync-gated call sites, side by side |
