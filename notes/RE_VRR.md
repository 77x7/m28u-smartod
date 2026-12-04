# RE: reading the live frame period under VRR / FreeSync / LFC

Target image: `firmware/M28U_F10_stock_from_gzf.bin`
(sha256 `cfdfd5dc…4381`, version string `FW :F10     20220518`, scaler string `GIGABYTE M28U   RTD2718QD` — `notes/FINDINGS.md:19`).
Branch `re-vrr`, base `master` @ `b98cfe4`.

Tags used below:

* **[V]** verified — register-DB row, SDK `file:line`, or image `bank:addr` + disassembly.
* **[H]** hypothesis / inference — stated as such, not proven from the image.
* **[M]** must be confirmed on hardware (or with a part not in the DB set).

Tooling: `tools/rtdxref.py xdata` (finds `MOV DPTR,#imm16; MOVX`), `tools/dis8051.py`
(bank + start + count, decimal count), plus throw-away scripts in `/tmp/opencode`.
Read-only on `firmware/*.bin`; no I2C/DP-AUX/HID devices were opened.

---

## TL;DR

1. Three things in this silicon can report a *live* input vertical period:
   the on-line measure block (page **0x16**), the off-line measure block (page **0x30**),
   and the DP main-link "MN" measure (`0xB558`, 21-bit vertical count).
2. The reference SDK reads a live frame rate two ways: `ScalerMeasureGetOnlineMeasureResult`
   (page 0x16, on-line) and `ScalerDpRx0GetVFreq` (`0xB558`, DP/FreeSync).
3. **The M28U image never touches page 0x16 at all.** It reads page 0x30 and the
   `0xB558` DP block, but only from one-shot mode/link set-up paths — not per frame.
   There is therefore **no existing per-frame frame-period read** to hook.
4. No XDATA variable was proven to hold a continuously-updated frame rate. The
   closest is the timing record at `0xC9DB` (word `+0x0E` = `0xC9E9`), which the
   Smart-OD selector reads but which is filled at mode set, not measured per frame.
5. Recommended hook: drive the page-0x16 on-line measure from a periodic task, or
   reuse the DP `0xB558` block the image already knows how to drive. Both formulas
   are below, with the clock sources named.

---

## Q1 — Which registers hold a per-frame input vertical period that updates under VRR?

### 1.1 On-line measure block, page 0x16 (base `0x16 + 0x40*path`)

Page = `0x16` for M1, `0x56` for M2, `0x96` for S1, `0xD6` for S2
**[V]** `Kernel/Scaler/ScalerFunction/Code/ScalerMeasure.c:171-195` (`ScalerMeasureGetPageOffset`
returns 0x00/0x40/0x80/0xC0) with `+ 0x16` applied in
`Kernel/Scaler/RL6410_Series_Scaler/Code/RL6410_Series_Measure.c:631`.

Control registers (RTD2797UPM DB rows, page `16`):

| addr | field | bits | meaning [V] |
|---|---|---|---|
| `0x1601` | `time_clk_sel` | [7:6] | 00:2048 / 01:4096 / 10:8192 / 11:16384 xclk (measure-time timeout clock) |
| `0x1602` | `meas_conti_start` | 5 | **1 = continuous HS/VS period measurement, runs until cleared** |
| `0x1602` | `meas_start` | 0 | one-shot start, auto-cleared when finished |
| `0x1602` | `meas_one_frame_finished` | 7 | 1 = measuring now (reads 0 when a one-frame measurement completed) |
| `0x1602` | `meas_pop_up` | 6 | 1 = latch the result so it can be read |
| `0x1603` | `MEAS_ERROR_FLG0` | 7/5/4 | error flags checked before a read |

Result registers (identical layout to page 0x30):

| addr | name | width | [V] |
|---|---|---|---|
| `0x1605`[4:0] + `0x1606` | `hs_period_a` | 13 bit | "Input HSYNC Period Measurement Result", wide_lo 8 / wide_hi 12 |
| `0x1608`[5:0] + `0x1609` | `vs_period_a` | 14 bit | "Input VSYNC Period Measurement Result", wide_lo 8 / wide_hi 13 |
| `0x160A/0B` | `hs_pulse_a` | 13 bit | HS pulse width |
| `0x160C/0D` | `vs_pulse_a` | 14 bit | VS pulse width |
| `0x160E/0F` | `hs_period_d` | 13 bit | H total (period, digital path) |
| `0x1611/12` | `vs_period_d` | 14 bit | V total / V height, "For digital measure" |
| `0x1613/14` | `hs_pulse_d` | 13 bit | H width |

The 13-bit / 14-bit split is stated in the field descriptions themselves
("High Byte[12:8]" / "High Byte[13:8]") **[V]**
`analysis/regdb/RTD2797UPM-CG.tsv` rows for `0x1605`, `0x1608`, `0x1611`.

Update behaviour: with `meas_conti_start` = 1 the block re-measures every frame;
bit 7 reads 1 while measuring, and the result becomes readable after `meas_pop_up`
(bit 6) is set — **[V]** from the field descriptions plus the SDK read sequence in §2.1.
This is the register set that tracks a changing V period under VRR.

### 1.2 Off-line measure block, page 0x30

Page `0x30` has the **same field layout** and adds `P30_00_MEAS_HS_VS_SOURCE`
(`meas_source[3:0]`, input-port select) **[V]** regdb page `30` rows:
`0x3005` `hs_period_a`, `0x3008` `vs_period_a`, `0x3011` `vs_period_d`,
`0x3013` `hs_pulse_d`; SDK symbols `P30_05_MEAS_HS_PERIOD_A_M` etc. at
`Kernel/Scaler/RL6410_Series_Scaler/Header/RL6410_Series_RegCommonInclude.h:8101-8118`.

The off-line block is normally armed once per timing change and read once
(SDK `ScalerMeasureGetOfflineMeasureResult`, `RL6410_Series_Measure.c:519-612`),
so by construction it does **not** have to follow VRR every frame.

### 1.3 DP main-link "MN" measure — `0xB558..0xB55C`

| addr | symbol | content [V] |
|---|---|---|
| `0xB558` | `PB5_58_MN_MEAS_CTRL` | bit7 start, bit6 done, bit5 pop; bits[4:0] = V count [20:16] |
| `0xB559` | `PB5_59_MN_MEAS_VLN_M` | V count [15:8] |
| `0xB55A` | `PB5_5A_MN_MEAS_VLN_L` | V count [7:0] |
| `0xB55B` | `PB5_5B_MN_MEAS_HLN_M` | H count [15:8] |
| `0xB55C` | `PB5_5C_MN_MEAS_HLN_L` | H count [7:0] |

Symbols at `RL6410_Series_RegCommonInclude.h:16830-16834`. A second identical block
exists at `0x0A58..0x0A5C` (`PA_58..PA_5C`, same header `:5708-5712`).
This is a 21-bit **vertical line count of one input frame** measured in GDI clocks —
i.e. the per-frame input V period, refreshed by starting a measurement **[V]**.

### 1.4 Which of the six register DBs have these blocks

Rows in `analysis/regdb/*.tsv` (page `16` = on-line measure, page `30` = off-line):

| chip | page 0x16 rows | page 0x16 REG | page 0x30 rows |
|---|---|---|---|
| RTD2775TM-CG | 332 | 87 | 328 |
| RTD2776B-CG | 326 | 86 | 326 |
| RTD2785TM-CG | 332 | 87 | 328 |
| RTD2795T-CG | 118 | 29 | 328 |
| RTD2797PM-VDL-CG | 332 | 87 | 328 |
| RTD2797UPM-CG | 332 | 87 | 328 |

So both blocks exist in all six DB chips, with RTD2795T carrying a reduced
page-0x16 register map (29 registers vs 87). **RTD2718QD (the M28U part) is not in
this DB set** — its page-0x16 presence is a [M] item.

Correction to an earlier note: page 0x30 **is** present in all six DBs (cf. the
previous assumption that it was absent).

---

## Q2 — How the reference SDK reads live frame rate under FreeSync/VRR

### 2.1 On-line measure path (page 0x16)

`ScalerMeasureGetOnlineMeasureResult`, `RL6410_Series_Measure.c:629-690` **[V]**:

1. `ucOffset = ScalerMeasureGetPageOffset(path) + 0x16` (line 631).
2. Poll `P16_02_MEAS_CTL1` bit7 until 0, timeout `_MEASURE_TIMEOUT`.
3. Reject if `P16_03` bits 7/5/4 are set.
4. Set `P16_02` bit6 (pop the result).
5. Read fields, each `((high & mask) << 8 | low) + 1`:
   `P16_05/06` HS period A (mask 0x1F), `P16_08/09` VS period A (mask 0x3F),
   `P16_0A/0B` HS pulse, `P16_0C/0D` VS pulse, `P16_0E/0F` H total,
   `P16_11/12` V height, `P16_13/14` H width.

Arming happens in `ScalerMeasureSetOnlineMeasure`, `ScalerMeasure.c:883-973` **[V]**:
disable (`P16_02` bits 5|0 = 0), and under FreeSync force
`P16_01[7:6] = 11` ("Measure Time Clock = 16384 Xtal"), then set
`P16_02` bits 5|0 = 1 ("Enable on-line measure") — bit 5 is the continuous mode.

Conversion to a frame rate, `RL6410_Series_Measure.c:171` **[V]**:

```c
usVFreq = (_MEASURE_CLK * 1000 * 10 * 2 / stMeasureSyncHV.usHSPeriod
           / stMeasureSyncHV.usVSPeriod + 1) / 2;          /* unit: 0.1 Hz */
```

Same expression repeated at `RL6410_Series_Measure.c:1148`, `:1153`, `:1154`.

Dimension check **[H]**: the only reading that produces a real frame rate is
`usHSPeriod` = measure-clock cycles in one H period and `usVSPeriod` = H periods in
one V period (V total lines); their product is the frame period in clocks, and
`_MEASURE_CLK / (HSP*VSP)` is the frame rate. With `_MEASURE_CLK` = 14318 kHz and
1080p60 (HSP ≈ 212, VSP ≈ 1125) this gives ≈60.0 Hz.

Note that the SDK stores the result in `g_pstRegionTimingInfo[i].stTimingInfo.usVFreq`
(0.1 Hz), which is the SDK's "current frame rate" variable
`RL6410_Series_Measure.c:163-171` (non-DP FreeSync) and `:158-160` (DP FreeSync,
see below).

### 2.2 DP / FreeSync path (`0xB558`)

`ScalerDpRx0GetVFreq`, `Kernel/Scaler/ScalerFunction/Code/ScalerDPRx0.c:4555-4563` **[V]**:

```c
ScalerSetBit(PB5_58_MN_MEAS_CTRL, ~_BIT5, _BIT5);        /* pop result  */
PDATA_DWORD(0) = ((B558 & 0x1F) << 16) | (B559 << 8) | B55A;   /* V lines */
return (DWORD)_GDI_CLK_KHZ * 1000 / (PDATA_DWORD(0) / 10);     /* 0.1 Hz */
```

`ScalerDpGetVFreq`, `Kernel/Scaler/ScalerFunction/Code/ScalerDP.c:552-575` **[V]**
just dispatches per port (`ScalerDpRx0GetVFreq` / `ScalerDpRx1GetVFreq`, returns 0
for non-DP paths). Header comment: "V freq. in 0.1 Hz".

Measurement + range check, `RL6410_Series_Scaler/Code/RL6410_Series_DPRx0.c:389-425` **[V]**:

```c
ScalerSetBit(PB5_58, ~_BIT7, 0);   ScalerSetBit(PB5_58, ~_BIT7, _BIT7);  /* start  */
poll PB5_58 bit6;                  ScalerSetBit(PB5_58, ~_BIT5, _BIT5);  /* done+pop */
ScalerSetBit(PB5_58, ~_BIT7, 0);                                          /* stop   */
ulVBs2BsCount = ((B558 & 0x1F) << 16) | (B559 << 8) | B55A;
if (ulVBs2BsCount)                                        /* FreeSync path */
    PDATA_DWORD(0) = (DWORD)_GDI_CLK_KHZ * 1000 / (ulVBs2BsCount / 10);
if (PDATA_DWORD(0) < (_PANEL_FREESYNC_MIN_FRAME_RATE - _FRAME_SYNC_MARGIN) ||
    PDATA_DWORD(0) > (_PANEL_FREESYNC_MAX_FRAME_RATE + _FRAME_SYNC_MARGIN))
        return _FALSE;
usHBs2BsCount = (B55B << 8) | B55C;
usDpVtotal = ulVBs2BsCount * (link_rate * 27 / 2) / usHBs2BsCount * 1000 / _GDI_CLK_KHZ;
```

Constants: `_PANEL_FREESYNC_MIN_FRAME_RATE 300`, `_PANEL_FREESYNC_MAX_FRAME_RATE 1440`,
`_FRAME_SYNC_MARGIN 20` — **0.1 Hz units**, i.e. 30.0–144.0 Hz ± 2.0
**[V]** `Kernel/Common/Panel_Default.h:155`, `:159`, `:293` (matches the
`DRR-30-144Hz` string in the EDID blob, §Q4).

### 2.3 Clocks — and where they come from

`_MEASURE_CLK`, `Kernel/Scaler/ScalerFunction/Header/ScalerMeasureInclude.h:26-28` **[V]**:

```c
#define _MEASURE_CLK_DIV        ScalerGetBit(P40_07_MEASURE_CLK_DIVIDER, 0x0F)
#define _MEASURE_USE_M2PLL_CLK  (ScalerGetBit(P40_07_MEASURE_CLK_DIVIDER, _BIT4) ? _TRUE : _FALSE)
#define _MEASURE_CLK            (ScalerGetBit(P1_E5_M2PLL_WD, _BIT0) ? _EXT_XTAL :
                                 (_MEASURE_USE_M2PLL_CLK ? (_M2PLL_CLK_KHZ / _MEASURE_CLK_DIV) : _EXT_XTAL))
```

`_EXT_XTAL = _XTAL14318K = 14318` (kHz) **[V]** `Kernel/Common/RL6410_Pcb_Default.h:28`
and `Kernel/Common/Pcb_List.h:333`. This is a *default*, not a measurement; the real
board value is a [M] item. `_MEASURE_CLK` is therefore either 14318 kHz or
M2PLL divided by `P40_07[3:0]`, depending on `P1_E5[0]` / `P40_07[4]`.

`_GDI_CLK_KHZ`, `Kernel/Scaler/RL6410_Series_Scaler/Header/RL6410_Series_GDIPhyInclude.h:27` **[V]**:
`P80_06[4] ? (1000*_M2PLL_CLK_MHZ)/_GDI_CLK_DIV : (_SYS_USE_ISO_CLK ? _INTERNAL_OSC_XTAL : _EXT_XTAL)`.

`_MEASURE_TIMEOUT_CLK = _MEASURE_CLK/(16384/10)` and
`_MEASURE_H_FREQ_MIN = _MEASURE_CLK*10/0x1FFF` (`ScalerMeasureInclude.h:36`, `:43`)
show that the timeout tick and the 13-bit H counter are both derived from
`_MEASURE_CLK`, consistent with the §2.1 dimension check.

---

## Q3 — What the M28U image actually reads

### 3.1 Page 0x16 — never accessed

Exhaustive `MOV DPTR,#imm16` search (`tools/rtdxref.py xdata`) returns **0 hits for
every address 0x1600 through 0x1616**, i.e. the whole page including the page base.
The single `MOV DPTR,#0x16xx` byte match in the image is `09:EA95`
`90 16 92` = `MOV DPTR,#0x1692`, which sits inside non-code data (the surrounding
bytes at `09:EA80` decode to nonsense, e.g. `JB 41.1,0xEA16 / ADD A,#0x49 …`).

Searched (all zero): `0x1600 0x1601 0x1602 0x1603 0x1604 0x1605 0x1606 0x1607
0x1608 0x1609 0x160A 0x160B 0x160C 0x160D 0x160E 0x160F 0x1610 0x1611 0x1612
0x1613 0x1614 0x1615 0x1616`, plus `MOV P2,#0x16` (0 hits).
Also zero for the other three on-line pages: `0x56xx`, `0x96xx`, `0xD6xx`
(only unrelated `0xD602/0xD609/0xD611/0xD612` thunk-table bytes).

**[V] Conclusion: this image does not use the on-line measure block at all.**

### 3.2 Page 0x30 — one complete reader, one-shot

`12:92DB..12:937E` is a field-for-field copy of the SDK off-line reader **[V]**:

```
12:92DB  MOV DPTR,#0x3005 ; MOVX A,@DPTR ; ANL A,#0x1F ; INC DPTR ; LCALL 0x61F8 (+1)
12:92F0  MOV DPTR,#0x300A ; ... 0x1F ...        ; HS pulse A
12:9300  MOV DPTR,#0x3008 ; ... 0x3F ...        ; VS period A
12:9313  MOV DPTR,#0x300C ; ... 0x3F ...        ; VS pulse A
12:932B  MOV DPTR,#0x300E ; ... 0x1F ...        ; H total
12:933E  MOV DPTR,#0x3011 ; ... 0x3F ...        ; V height
12:9351  MOV DPTR,#0x3013 ; ... 0x1F ...        ; H width
12:9364  MOV DPTR,#0x3000                        ; SYNC_SELECT
12:937E  SETB C ; RET
```

Search results (instrumental, same tool):
`0x3005 → 12:92DB`, `0x300A → 12:92F0`, `0x3008 → 12:9300 and 12:BE96`,
`0x300C → 12:9313`, `0x300E → 12:932B`, `0x3011 → 12:933E`, `0x3013 → 12:9351`,
`0x3000 → 07:C356 07:C431 07:FECF 12:9364 12:DC4D 12:EDF9`,
`0x3002 → 12:65B2 12:DCCB`, `0x3003 → 09:E44C 12:9202 12:920C`.
The low bytes (`0x3006/09/0B/0D/0F/12/14`) show 0 hits because they are read with
`INC DPTR`, not with their own `MOV DPTR`.

The reader is reached through the mode/status prologue at `12:91A7-9216` **[V]**:
it tests XDATA `0xD6DB` and `0xD6D0` status bits, then `0x3003` error flags
(`12:9202 ANL A,#0x93`, `12:920C ANL A,#0xB3`), calls `12:65B2`
(page-0x30 status/pop), reads `0x3004`, and then `LJMP 0x92DB`
(`12:923D`, `12:924A`). Enclosing function starts `12:9163`; it is called from
`12:B0AF`, `12:B606`, `12:BC1A`, and its own entry `12:B095` is called from
`12:E2FE`. This is a timing-validity/apply path, not a per-frame loop.

### 3.3 DP MN measure (`0xB558`) — present, but in the set-up path

Readers found: `0F:6385` (`(B558 & 0x1F) << 16`, then `LJMP 0x3BA7`), `0F:64AB`
(`B558 = (B558 & ~0x20) | 0x20` — sets bit 5, the SDK's "pop"),
`0F:6529` (`B558 &= 0x5F` then `B558 = (B558 & 0x5F) | 0x80` — sets bit 7, the
SDK's "start"; `0F:6529` loads DPTR and falls through into `0F:652C`),
`0F:6987` (`B558 & 0x5F` — status), `0F:6C39` `MOV DPTR,#0xB55B`
(H count high byte), and `0F:CD61` / `0F:EA9B`, which read `B55B/5C` and store the
pair to `0xC9BF` / `0xC9BB` **[V]**.

`0F:6385/64AB/6529/6987/6C39` all live in one routine that starts at `0F:6ADF`
**[V]**, one of the 113 bank-0x0F API entries exposed through a thunk in the common
area at `00:1883` (`MOV DPTR,#0x6ADF ; LJMP 0x0CB8`, the bank-0x0F dispatcher body
at `00:0CB8`). `0F:CD61` (start of a reader that copies `B55B/5C` to `0xC9BF`) and
`0F:EA9B` (inside `0F:EA8x`, pop via `0F:64AB` then read `B55B/5C` into `0xC9BB`)
are **separate** bank-0x0F routines, i.e. the MN block is read from more than one
place in the image.
`0F:6ADF` drives the block with the SDK's register sequence:
`0F:6AF0` clears/sets bits of `B557`, `0F:6AFA` calls `0F:652C` (start, bit 7),
`0F:6B03` calls `0F:64AB` (pop, bit 5), a `DJNZ 0x43` delay loop, `0F:6B09` calls
`0F:6385` (read V high), `0F:6C35-6C38` does `LCALL 0x6987 ; MOVX @DPTR,A`, i.e.
reads `B558 & 0x5F` and writes it straight back to `B558` (clears bit 7 = stop and
bit 5 = pop/done), and `0F:6C39` reads `B55B` (H count). The measurement results are
then stored to `0xCA25`, `0xCA28`, `0xCA29`/`0xCA2A` **[V]**, plus the H-count pair
to `0x0034` via `LCALL 0x66B2` (`0F:6C46-0F:6C49`).

Caller chain (each edge verified by a direct `LCALL`/`LJMP` match) **[V]**:

```
00:A636  LCALL 00:DB5B
00:DB8E  LCALL 00:9D83        (only when a selector == 4: 00:DB6B ADD A,#0xFC / JZ 0xDB83)
00:9DB9  LCALL 00:EF96
00:EFAC  LJMP  00:1883        (thunk -> bank 0x0F 0x6ADF)
```

`00:A636` sits in a step-by-step DP bring-up routine: every step is
`LCALL 0x1007 ; JNC → return R7=0x05` (error) or `LCALL 0x5D4F`, i.e. a link/timing
training state machine, not the main loop **[V]** for the code shape, **[H]** for
calling it "bring-up" (the 0x1007/0x05 error idiom is the evidence).

### 3.4 Verdict

* Page 0x16: **never read** [V].
* Page 0x30 (off-line): read in one-shot status/apply paths only [V].
* `0xB558` (DP MN): driven from at least three bank-0x0F routines
  (`0F:6ADF`, `0F:CD58…`, `0F:EA8x`). The one whose caller chain I traced
  (`0F:6ADF`) is reached only from the DP link/bring-up state machine
  (`00:A636`). The callers of the other two were **not** traced [V] for the
  reads, [H] for "set-up only" on the untraced ones.
* No periodic task in the image (main loop `00:E236-00:E26E`, SysTimerHandler
  `08:CFE6`, Timer2 ISR `00:538A`) was found to reach any of these readers.
  Caveat: the image also dispatches through jump tables and `JMP @A+DPTR`;
  the BFS over direct/`thunk` edges (script `/tmp/opencode/reach.py`) is
  therefore not a proof of absence for table-driven calls [H].

Practical consequence: under VRR nothing in this firmware re-reads the input
period per frame, so a Smart-OD-by-real-refresh feature has to add that read.

---

## Q4 — Is there an existing XDATA variable with a live frame rate/period?

**Not found [V] for "live"**, with these specifics:

* `0xC9DB` is a current-timing record. `04:6DC8` writes `0xC9DB/DC/DD` and then
  stores two lookup results at `0xC9DF/0xC9E1` via `LCALL 0x13D9` **[V]**;
  92 `MOV DPTR,#0xC9DB` sites exist across banks.
* Word at `+0x0E` = `0xC9E9/0xC9EA`. It is read by the Smart-OD selector
  `0D:EE1E-0D:EE3C` and compared with `0x04B0` (1200) and `0x02EE` (750),
  returning `0x10` / `0x94` **[V]**. But the same address is:
  * loaded from timing-table field 0x15 at mode set — `05:C9DD` reads table
    indices `0x14`/`0x15` through `0x37DE` and stores them at `0xC9E8`/`0xC9E9` [V];
  * used as a plain 16-bit delay counter — `00:7BE8-00:7C2C` clears it and
    increments it to `0x000A` as a timeout [V];
  * zeroed by DP/mode paths `0A:AC95`, `0F:909E`, `08:B592` [V].
  So `0xC9E9` is a reused word in the timing record, not a proven live VFreq.
* The OD table choice is made at `0D:FE36`: `LCALL 0x2D41` (thunk
  `00:2D41 MOV DPTR,#0xE04C ; LJMP 0x0BE7` → bank 0x04 `0xE04C`), then selects
  table base `0x5944` or `0x5941` and calls `0xE95B` **[V]**. `04:E04C` tests
  XDATA `0xD6DB` and `0xD6D0` status bits [V]; whether that is "FreeSync active"
  is [H]. (An earlier note called `0xE04C` an XDATA flag — it is a bank-4
  code address, reached through the `00:2D41` thunk. Corrected here.)
* No on-screen refresh-rate counter: the only `Hz` strings in the image are EDID
  descriptors — `05:6E42`, `05:6FC2`, `05:76C2` (`DRR-30-144Hz`) and `05:7841`
  (`DRR-30-60Hz`), each inside an EDID/DisplayID block [V]. No `Refresh`,
  `REFRESH`, `Frame Rate`, `Freesync`, `FreeSync`, `VRR` or `Adaptive` string
  exists at all (0 hits each).
* No ROM constant matching the SDK's measure conversion: `14318*1000*10*2 =
  286360000 = 0x111181C0` — 0 occurrences; also 0 for `143180000` and
  `14318000` [V]. So if the image converts a period to Hz anywhere, it must
  compute the clock at run time.

Conclusion: the image has a *stored* per-mode timing record but no proven
*measured-per-frame* rate variable. A new feature needs its own XDATA byte/word
written from the hook in Q5.

---

## Q5 — Recommended registers + read sequence for a periodic hook

### Option A (recommended if page 0x16 exists on RTD2718QD): on-line continuous measure

Sequence **[V]** (register semantics) / **[M]** (availability on this part):

1. `P16_01[7:6] = 11` (16384 xclk timeout clock; same choice the SDK forces under FreeSync).
2. `P16_02` bits 5|0 = 1 → continuous measurement starts and keeps running.
3. Per frame: poll `P16_02` bit 7 until 0 (with `_MEASURE_TIMEOUT`), check
   `P16_03` bits 7/5/4 == 0, set `P16_02` bit 6 (pop).
4. Read `VS = ((P16_08 & 0x3F) << 8 | P16_09) + 1` and
   `HS = ((P16_05 & 0x1F) << 8 | P16_06) + 1`.
5. `vFreq_0p1Hz = (_MEASURE_CLK*1000*10*2 / HS / VS + 1) / 2`
   (32-bit maths, same as `RL6410_Series_Measure.c:171`).
   Or if only V total is wanted: `VS` is already the V period in H lines.

Cost: one 8-bit status poll + 4 byte reads per frame, no measurement restart.

### Option B (uses only what this image already drives): DP MN block

Sequence **[V]**, mirroring `0F:6ADF`:

1. `B558 = (B558 & 0xDF) | 0x20` (pop any stale result).  *(image: `0F:64AB`)*
2. `B558 &= 0x5F` then `B558 = (B558 & 0x5F) | 0x80` (clear status, start).
   *(image: `0F:6529` → `0F:652C`)*
3. Poll `B558` bit 6 (done); the image waits with `DJNZ 0x43` (`0x43 = 0x41`).
4. Pop: `B558 = (B558 & 0xDF) | 0x20`.  *(image: `0F:64AB`)*
5. Read, then stop by writing `B558 & 0x5F` back to `B558` (clears bit 7 and bit 5).
   *(image: `0F:6987` + `MOVX @DPTR,A` at `0F:6C38`)*
6. `vLines = ((B558 & 0x1F) << 16) | (B559 << 8) | B55A`.
7. `vFreq_0p1Hz = _GDI_CLK_KHZ*1000 / (vLines / 10)`.
   `vLines` is itself the per-frame vertical period, so `vLines/10` is
   directly usable as a period in 0.1-line units for LUT scaling.

Caveat [H]: `0xB558` measures the DP main link; on a non-DP input the block may be
fed from a different port or be idle — confirm which port it tracks on this board.

### Option C (minimum new code, least accurate): re-arm page 0x30 each frame

Re-use the existing reader `12:92DB` but arm a measurement every frame
(`P30_02` start bit / `P30_00` source select) instead of once per timing change.
Only worth it if page 0x16 turns out not to exist; the off-line block is tied to a
selected input port and its update cadence under VRR is unproven [H].

### [M] items to confirm on hardware

1. Does RTD2718QD have the page-0x16 on-line measure block at all (it is absent
   from the 6-chip DB set, and this image never pokes it)? Read `0x1600`/`0x1602`
   and see whether writes stick.
2. Actual `_MEASURE_CLK` on this board: `P1_E5[0]` and `P40_07[4:0]`, plus the real
   crystal (`_XTAL14318K` is only the SDK default). Needed for any Hz conversion.
3. Actual `_GDI_CLK_KHZ`: `P80_06[4]`, `_M2PLL_CLK_MHZ`, `_GDI_CLK_DIV`.
4. Which input port the `0xB558` MN block follows on this board, and whether it
   updates while VRR/LFC is active (measure at 3+ refresh rates, e.g. 48/60/144).
5. Whether `P16_02` bit 5 really self-sustains across V-blank changes (the field
   description says it runs until cleared; verify across a VRR transition).
6. Whether `0xD6DB`/`0xD6D0` (used by `04:E04C` for the OD table pick) is the
   FreeSync-active status — read those two bytes with VRR on and off.

---

## Appendix — commands the conclusions depend on

All run from `~/Projects/m28u-smartod`, exit code 0 unless noted.

```
python3 -I tools/rtdxref.py firmware/M28U_F10_stock_from_gzf.bin xdata 1602      # 0 lines
for a in 1600..1616; do python3 -I tools/rtdxref.py … xdata $a; done             # 0 lines each
python3 -I tools/rtdxref.py … xdata 3005    # 12:92DB
python3 -I tools/rtdxref.py … xdata 3008    # 12:9300  12:BE96
python3 -I tools/rtdxref.py … xdata b558    # 0F:6385 0F:64AB 0F:6529 0F:6987
python3 -I tools/rtdxref.py … xdata b55b    # 0F:6C39 0F:CD61 0F:EA9B (+ thunk bytes 00:2F99…)
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x12 0x92DB 62
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0F 0x6ADF 120
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0F 0x64AB 12
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0F 0x6529 20
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0F 0x6987 8
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0F 0x6C30 30
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0F 0xEA90 18
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x04 0xE04C 45
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x0D 0xEDEC 90
python3 -I tools/dis8051.py firmware/M28U_F10_stock_from_gzf.bin 0x00 0xE236 80
grep -abo "Hz" firmware/M28U_F10_stock_from_gzf.bin      # 355906 356290 358082 358465 575263
grep -abo "Refresh\|Freesync\|VRR\|Adaptive" …           # 0 hits each
awk -F'\t' '$1=="16"' analysis/regdb/RTD2797UPM-CG.tsv   # 332 rows / 87 REG
sed -n '150,180p' Kernel/Scaler/RL6410_Series_Scaler/Code/RL6410_Series_Measure.c
sed -n '855,980p' Kernel/Scaler/ScalerFunction/Code/ScalerMeasure.c
sed -n '300,440p' Kernel/Scaler/RL6410_Series_Scaler/Code/RL6410_Series_DPRx0.c
```

Scripts written for this note (not committed, outside the repo):
`/tmp/opencode/reach.py` (call BFS from main-loop tasks),
`/tmp/opencode/banked_into.py`, `/tmp/opencode/calltree.py`.
