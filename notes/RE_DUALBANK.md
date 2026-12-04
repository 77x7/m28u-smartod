# Dual-image / dual-bank analysis of the Gigabyte M28U 4 MiB SPI dump

Status: 2026-12-04, read-only analysis. Branch `re-dualbank`.

**Partial.** Q1 is answered for everything that exists *inside* the 4 MiB dump (bank switch
primitive + boot stub + bank-call table + base-offset register), but **no code, flag or data
byte in this dump chooses between slot A and slot B at power-on** — that decision is taken
outside the 8051 image (chip boot path / vendor tool), so Q1's "who selects a slot on a cold
boot" and Q2 ("which slot is live") remain **[H]**, not **[V]**. Q3 is answered structurally
(the write engine and the update-activation routine exist and take the target address from a
caller-supplied 24-bit value); the *policy* (which slot the vendor tool writes) is **[H]**.
Q4 is identified by content and structure, not by name.

> **Correction (2026-12-04, branch `re-d7ec`):** the "no code in this dump chooses between
> slot A and slot B" statement above is wrong, and `14:AF94` maps `3→0x34, 2→0x20` (not
> `4→0x20`). The selection routine is `00:DB0E → 00:FE30 → 14:A98D → 14:9D10` (validates the
> `AA 55` marker at `0x20F8FE`, stores `2`/`1` in `XDATA[0xD7EC]`), then `00:E929 → 14:AF94 →
> 00:6000`, which writes bank `0x20` to `XDATA[0xFFFF]` and restarts into slot B. See
> `notes/RE_BOOTSLOT.md` for the full evidence and the dead-branch analysis.

Legend: **[V]** = verified against the dump bytes or against SDK source at `file:line`;
**[H]** = hypothesis / inference. "[not found]" = searched and absent, the search is listed in
§7.

Artifact: `dumps/M28U_live_F08_full_1.bin`, 4 194 304 bytes,
sha256 `a12cb3dcf0dec6f95017eb2cfe7503bec3d81dec47e596e7da760bfc6a94fac7`.

Address model used throughout: 8051 code space is 64 KiB banks; file offset = `bank*0x10000 + addr`.
`XDATA 0xFFFF` = `MCU_FFFF_PBANK_SWITCH` (code bank), `XDATA 0xFFFD` = `XDATA_BANK_START`,
`XDATA 0xFFFE` = `XDATA_BANK_SEL`, `XDATA 0xFFF8..0xFF7C` = memory-mapped flash access engine.

---

## 1. Q1 — how does the scaler decide which of the two 64 KiB-banked images boots?

### 1.1 Bank map of the dump [V]

Per-bank non-0xFF byte count (`§7 cmd 2`):

| banks | content |
|---|---|
| 0x00–0x14 | slot A code (nonFF 44 832–64 412 per bank), entry `02 50 F1` |
| 0x15–0x1A | empty (nonFF = 0) |
| 0x1B–0x1E | two pairs of data blobs (see §4) |
| 0x1F | EDID sets + per-unit data (see §4) |
| 0x20–0x34 | slot B code (entry `02 50 D6`), byte-identical to `firmware/M28U_F10_mod.bin` padded to 0x1B0000 |
| 0x35–0x3F | empty (nonFF = 0) |

So one image slot is **32 banks = 2 MiB**: 27 code banks (0x00–0x1A / 0x20–0x3A, of which only
0x00–0x14 and 0x20–0x34 are used) plus 5 trailing data banks (0x1B–0x1F / 0x3B–0x3F). Slot A =
0x000000–0x1FFFFF, slot B = 0x200000–0x3FFFFF.

### 1.2 The base-offset register and the bank-call table [V]

- `IRAM 0x2F` = BL51 current-bank shadow `?B_CURRENTBANK`; `IRAM 0x30` = partition base offset
  (`g_ucBankOffset`, SDK `ScalerMcu.c:132`).
- `?C_BANKOFFSET` at **0x0DFB** = `C0 D0 25 30 D0 D0 22` = `PUSH PSW; ADD A,0x30; POP PSW; RET`
  — byte-identical to SDK `Kernel/Common/L51_bank.a51:412-418`.
- Immediately **below** it, at **0x0B9B**, is a table of **32 identical 19-byte bank-call thunks**
  (0x0B9B + 0x13·n, n = 0…0x1F); `0x0B9B + 0x13*32 = 0x0DFB`, i.e. the table exactly fills the
  space up to `?C_BANKOFFSET`. Thunk n (`§7 cmd 6`):

  ```
  MOV A,0x2F ; ANL A,#0x1F ; RL A ; RL A   ; = current_bank*4  (restore index)
  PUSH ACC
  MOV A,#0x53 ; PUSH ACC                    ; restore page
  PUSH DPL ; PUSH DPH                       ; callee entry address
  LJMP 0x5300+4*n                           ; handler for target bank n
  ```
  Handler `0x5300+4n` = `MOV R0,#n; SJMP 0x537E`; `0x537E` =
  `XCH A,R0; MOV DPTR,#0xFFFF; MOV 0x2F,A; LCALL 0x0DFB; MOVX @DPTR,A; MOV A,R0; RET`
  i.e. `?B_CURRENTBANK = n`, `PBANK_SWITCH = n + IRAM[0x30]`, then `RET` to the callee address.
  The pushed pair (0x53, current_bank*4) is consumed by the callee's own `RET`, which lands on
  `0x5300+4*current_bank` — the same handler for the *old* bank, restoring `PBANK` before the
  final `RET` to the caller. [V] byte sequences; [H] the restore-path reading (it is the only
  way the stack leftovers make sense).

- Consequence: **32 banks per image is a hard architectural limit** (`ANL A,#0x1F`, table size),
  which fixes the 2 MiB slot size independently of the flash size.

### 1.3 The boot stub is identical in both images [V]

Slot A entry `0x50F1`, slot B entry `0x2050D6`, byte-identical 0x17 bytes (`§7 cmd 4`):

```
MOV R0,#0xFF                       ; 78 FF
loop: MOV A,R0 ; XRL A,#0x30 ; JNZ +1 ; DEC R0
      CLR A ; MOV @R0,A ; DJNZ R0,loop
MOV DPTR,#0xFFFF ; MOVX A,@DPTR    ; read PBANK_SWITCH
JNZ +4
CLR A ; MOV R0,#0x30 ; MOV @R0,A   ; only when PBANK==0: base offset := 0
NOP
```

The IDATA clear skips `0x30` (the `XRL A,#0x30` / `DEC R0` pair) — that is the SDK
`STARTUP.a51:100-121` relocatable branch verbatim — so `IRAM 0x30` survives a warm restart and
is only forced to 0 when `PBANK_SWITCH` reads back 0.

`?C_INITSEG` at 0x411D = `01 2F 00` ("IDATA 0x2F := 0") resets the *current-bank* shadow, not
the base.

### 1.4 The only variable write of PBANK_SWITCH in the whole dump [V]

`XDATA 0xFFFF` is written in exactly two kinds of place:

1. the 64 copies of the common-area handler at `bank*0x10000 + 0x537F` (one per bank; part of the
   table described in §1.2), always with `n + IRAM[0x30]`;
2. the primitive at **0x6000** and its byte-identical copy at **0x206000** (`§7 cmd 3`):

```
8F 30        MOV 0x30,R7         ; base offset := argument
C2 AF        CLR IE.7
90 FF FF     MOV DPTR,#0xFFFF
EF F0        MOVX @DPTR,A        ; PBANK_SWITCH := argument
00 00 00 00  NOP ×4
E0 60 03     MOVX A,@DPTR ; JZ +3
12 00 00     LCALL 0x0000       ; warm restart (not a reset)
22           RET
```

**`MOV IRAM 0x30, Rn` occurs only at 0x6000 and 0x206000.** 50 further `88..8F 30` byte pairs in
populated banks were checked: they are 16-bit tables (`.. 30` pairs), `LCALL 0x8Fxx`
(`12 8F 30`), or misaligned matches inside other instructions (`§7 cmd 5`). Same for
`75 30 xx`: the 7 hits are three misaligned `12 82 75 | 30 E2 04` sequences, two data tables,
and a table at 0x065C69/0x245766. There is **no** `MOV 0x30,#imm` in real code.

### 1.5 The only two callers of 0x6000 — the update-activation routine [V]

`LCALL 0x6000` occurs exactly twice: **0xE953** (slot A) and **0x20E956** (slot B) (`§7 cmd 3`).
Both sit in the same function (`0xE929` / `0x20E92C`):

```
E929  MOV R0,#0x9B / R4=0xC9 R5=0x01 / R3=0xFF / R2=0x57 / R1=0x99 / R6=0x00 R7=0x01
E939  LCALL 0x3789            ; 32-bit arithmetic helper (contains DIV AB)
E93C  MOV DPTR,#0xD7EC ; MOVX A,@DPTR ; MOV R7,A
E941  XRL A,#0x01 ; JZ 0xE956        ; flag==1 -> return, do nothing
E945  R3=0x01 R2=0xC9 R1=0x9B        ; pointer 0x01:0xC99B (xdata)
E94B  LCALL 0x36AD                   ; = MOV DPTR,#0xAF94 ; LJMP 0x0D17
                                     ;   0x0D17 is table entry 0x14 -> call bank 0x14:0xAF94
E94E  MOV DPTR,#0xC99B ; MOVX A,@DPTR ; MOV R7,A
E953  LCALL 0x6000                   ; base offset := XDATA[0xC99B], PBANK := same, restart
E956  RET
```

`0x36AD` is the common-area stub for table entry 0x14 (`MOV DPTR,#0xAF94; LJMP 0x0D17`), so the
call goes to `bank 0x14, address 0xAF94`, which is real code (`MOV A,R7; ADD A,#0xFD; JZ …;
LCALL 0x383B; RET`) — it maps the flag value 3→0x34, 4→0x20, else 0 before calling 0x383B.

`0xC99B` is the first byte of an update-request block in xdata RAM:

```
0xC99B        target base bank (consumed by 0x6000 as IRAM 0x30 / PBANK)
0xC99C-0xC99D (used by 0x14:99E8's caller, not resolved)
0xC99E-0xC99F 16-bit flash address
0xC9A0-0xC9A1 write length
```

`0xC500–0xFFFF` is cleared by the boot stub every start (`MOV DPTR,#0xC500; R7=0; R6=0x36`
loop = 0x3B00 bytes), so these are **RAM variables, not NVRAM** [V].

### 1.6 What is *not* in the dump [V, not found]

| searched | result |
|---|---|
| `MOV DPTR,#0xF8FE` (the SDK boot-table address) | **0 hits** |
| `MOV DPTR,#0xF8FF` | 0 hits |
| `MOV DPTR,#0xFFFF` that write PBANK with a variable | only 0x6000 / 0x206000 |
| `MOV 0x30,#imm` in real code | 0 |
| writes to `XDATA 0xFFFD` (XDATA_BANK_START) | 0 — 11 read sites only |
| writes to `XDATA 0xFFFE` (XDATA_BANK_SEL) | 0 — the single hit at 0x3358BD is table data (`… 8D FF F3 9C FF FE 90 FF FE A5 FF D5 8C FF F9 01 FF FE 93 FF …`, looks like a 16-bit vector table, not code) |
| `AA 55` / `55 AA` pairs | 17 `AA 55`, 0 `55 AA`; see §1.7 |
| flate/checksum over a slot | no `MOVC` accumulate loop over 0x200000 bytes (§7 cmd 7) |

### 1.7 The `AA 55` marker: present, but dead in this image [V + H]

`AA 55` sits at `0x00F8FE` and `0x20F8FE` — i.e. **code/xdata offset 0xF8FE of the first bank of
each slot** — and nowhere else of interest (the other 15 `AA 55` pairs are inside code/data at
0x96189, 0x108536, 0x1171d4, …). At 0x00F8FE it is preceded by `22` (RET) at 0xF8FD, so it is a
data word appended after a function.

This is exactly the SDK's dual-image marker:

```c
// source/User/RTD Series/RTD2014Function/Code/RTD2014UserBoot.c:26-36
#define _FLASH_PARTITION_BOOTTABLE_BANK     (0x10)
#define _FLASH_PARTITION_BOOTTABLE_ADDRESS  ((volatile BYTE xdata *)0xF8FE)
#define _FLASH_PARTITION_BOOTTABLE_DATA     0xAA, 0x55
...
// :82-108  UserInterfaceGetUserCodeLocation()
MCU_FFFD_XDATA_BANK_START = 0x00;
MCU_FFFE_XDATA_BANK_SEL   = _FLASH_PARTITION_BOOTTABLE_BANK;
if(memcmp(0xF8FE, tFLASH_PARTITION_BOOTTABLE, 2) == 0)
    { SET_BANK_SWITCH_OFFSET(_FLASH_PARTITION_BOOTTABLE_BANK); return 0x10; }
return _FLASH_PARTITION_INIT_BANK;
```

But that reader is compiled only for `_FLASH_PARTITION_TYPE == _FLASH_PARTITION_BOOT`, and this
dump is a **USER + relocatable** image, proven by the presence of `?C_BANKOFFSET` (emitted only
for `USER && _FLASH_PARTITION_RELOCATABLE_SUPPORT`, `L51_bank.a51:412`), plus
`SysMainStartUserCode(0)` under `#if(_FLASH_PARTITION_TYPE == _FLASH_PARTITION_USER)`
(`UserCommonInterface.c:279`) and `SysMainStartUserCode(UserInterfaceGetUserCodeLocation())`
under `#if(_FLASH_PARTITION_TYPE == _FLASH_PARTITION_BOOT)` (`SysMain.c:155-158`). Accordingly
there is no `MOV DPTR,#0xF8FE` anywhere (§1.6).

**[H]** The marker is therefore written into each 2 MiB image by the build/pack step (the address
0xF8FE falls two bytes past a `RET`, a natural place for a linked-in constant) and is read by
something *outside* this image — the RTD2718 boot path or the vendor tool. Its presence at
0xF8FE of bank 0x00 and bank 0x20, and its **absence** at 0x10F8FE (a test of the SDK's default
`_FLASH_PARTITION_BOOTTABLE_BANK 0x10`), says the OEM build uses boot-table bank **0x00** and
that the marker identifies a *slot*, not a *user code bank inside slot A*.

### 1.8 Q1 answer

**[V]** Inside the firmware the selection state is one byte of MCU state, not flash:
`PBANK_SWITCH` (`XDATA 0xFFFF`) read back at boot, mirrored into `IRAM 0x30`, added to every
bank number for the rest of the power cycle. `0x6000(bank)` is the only code that changes it; it
does so from `XDATA[0xC99B]` and then warm-restarts (`LCALL 0x0000`).
**[V]** A cold start with `PBANK == 0` forces base 0 → **bank 0 / slot A**. A warm restart after
`0x6000` keeps the new base, so slot B (base 0x20) can only be running *until the next cold
start*, unless the hardware latches `PBANK` across power-off — which cannot be decided from this
dump.
**[H]** What produces the initial "write slot B, then activate it" request, and whether the
vendor tool writes both slots so that slot A also holds the new version, is not in the 8051
image. `0x1B–0x1F`/`0x3B–0x3F` being data banks (§4) means slot B never carries calibration data,
which is consistent with "slot B only ever runs temporarily".

---

## 2. Q2 — which image is the live unit running?

| evidence | tag |
|---|---|
| Version record in slot A: `0x0A9E84` = `FW :F08     20211027`, panel `INNOLUX M280DCA-E7B`, `GIGABYTE`; the record starts `.UserCode`/`.UserBoot` section names at 0x0A9E60 | [V] |
| Version record in slot B (`0x2A9E71`) = `FW :F10     20220518`, `GIGABYTE M28U` | [V] |
| Slot B is byte-identical to `firmware/M28U_F10_mod.bin` (1 769 472 bytes, 0 differing bytes), and that mod patches bank 0x25 at 0x25C50C (`02 FE EE 22 …`) vs slot A's `12 2A EF D2 …` at 0x05C50C | [V] |
| The unit's observable behaviour is F08, and the F10 mod at 0x200000 never took effect (prior work) | [V, prior notes] |
| Boot stub forces base 0 when `PBANK == 0` (§1.3) | [V] |

**[H]** The unit runs slot A / F08 with `IRAM 0x30 = 0`, i.e. `PBANK_SWITCH = 0x00`.
The single state byte that would settle it is `XDATA 0xFFFF` (equivalently `IRAM 0x30`), but
**neither is reachable over the DDC ISP slave 0x4A** — that path exposes only the SPI flash
engine and the scaler register file, not MCU xdata. The practical live check remains the OSD
"Information" FW version (F08 vs F10), or a behavioural probe of a byte that differs between the
two slots.

---

## 3. Q3 — which region does a vendor update write, and where do the flags live?

### 3.1 There is a memory-mapped flash engine in the MCU [V]

`source/Kernel/Scaler/RL6410_Series_Scaler/Header/RL6410_Series_McuCommonInclude.h:391-395`:

```c
extern volatile BYTE xdata MCU_FF78_ACCESS_FLASH_ADDR_0;   // 0xFF78
extern volatile BYTE xdata MCU_FF79_ACCESS_FLASH_ADDR_1;   // 0xFF79
extern volatile BYTE xdata MCU_FF7A_ACCESS_FLASH_ADDR_2;   // 0xFF7A
extern volatile BYTE xdata MCU_FF7B_ACCESS_FLASH_DATA_PORT;// 0xFF7B
extern volatile BYTE xdata MCU_FF7C_ACCESS_FLASH_DATA_CTRL;// 0xFF7C
```

Address = `ADDR_0:ADDR_1:ADDR_2` (24-bit, so a 4 MiB part fits exactly). The dump contains the
driver: `0x14:99F6` (mirrored at `0x34:9B47`, `0x07:A8FE`, `0x27:A8EB`) —

```
A = XDATA[0xFFFD] ; if (R7 < A) abort with carry      ; XDATA_BANK_START used only as a lower bound
XDATA[0xFF7C] |= 0x03                                 ; flash access enable
XDATA[0xFF78]  = R7                                    ; address bits 23-16
XDATA[0xFF79..7A] = XDATA[0xC99E..C99F]                ; address bits 15-0
loop: XDATA[0xFF7B] = MOVC(addr) ; addr++ ; until addr == XDATA[0xC9A0..C9A1]
XDATA[0xFF7C] &= ~0x01
```

Only three distinct routines touch `0xFF78/79/7A` (0x07:A994, 0x07:E7D1, 0x14:9A09 and their
slot-B/other-bank mirrors), and **none of them loads a constant in 0x1B–0x1F** into the address
byte (§7 cmd 8), so the range is never hardcoded — it always comes from the caller.

### 3.2 The activation path reuses `XDATA[0xC99B]` [V, §1.5]

Write path and activation path share one request block: `0xC99B` = target base bank,
`0xC99E/0xC99F` = 16-bit offset, `0xC9A0/0xC9A1` = length, and `0x6000` consumes `0xC99B`.
So an update is "write N bytes at `bank<<16 | offset` through `0xFF78..0xFF7C`, then set the base
bank and restart".

### 3.3 Where the images actually are [V]

Both vendor files (`M28U_F10_stock_from_gzf.bin`, `M28U_F11_stock.bin`, `M28U_F10_mod.bin`) are
exactly **0x1B0000 bytes = 27 banks** — one slot minus its 5 data banks. The dump's slot B is
`0x200000–0x3AFFFF`, populated only up to bank 0x34 and 0xFF-padded to 0x3AFFFF, with
`0x3B0000–0x3FFFFF` all 0xFF.

### 3.4 Q3 answer

**[V]** An update writes a 27-bank (0x1B0000-byte) image, i.e. `0x200000–0x3AFFFF` for slot B,
through the `0xFF78..0xFF7C` engine at a 24-bit address supplied by the command; the target base
bank is tracked in `XDATA[0xC99B]`.
**[V]** The only flash-resident "flag" is the `AA 55` slot marker at offset 0xF8FE of each slot's
first bank; the only *runtime* flags are `XDATA[0xD7EC]` (gates the activation routine) and the
request block at 0xC99B–0xC9A1, both in RAM that the boot stub clears.
**[H]** Therefore the *persistent* selection between slots is not a flash byte: either the vendor
tool rewrites both slots, or the chip latches `PBANK`/a boot-select strap outside the 8051's
reach. Nothing in the 4 MiB dump persists "boot slot B" across a power cycle (§1.6, §1.8).

---

## 4. Q4 — what are `0x1B0000–0x1FFFFF`?

| sector | non-FF | last non-FF | structure |
|---|---|---|---|
| 0x1B0000 | 6 977 | +0x1E9D | header `8C 01 9F D3`, 12×`FF`, then a 16-bit ramp from 0 at +0x10 (`00 00 00 1D 00 2A 00 34 00 3D 00 59 00 70 00 84 …`), first non-monotonic step at +0xA2 |
| 0x1C0000 | 6 977 | +0x1E9D | **byte-identical to 0x1B0000** (0 differing bytes) |
| 0x1D0000 | 48 584 | +0xC2B3 | `FC 26 2D 8C FF 7A 33 FF 01 01 FF 51 01 48 2B AF F0 …`; FF-runs ≥10 at +0x19(55), +0xE6(226), +0x1DA(30), +0x21A(566), +0xC2B4(15 692) |
| 0x1E0000 | 48 601 | +0xC2B3 | different content (36 410 differing bytes vs 0x1D0000) but near-identical layout: same runs except +0x20A(582); header `07 32 B3 2E FF 02 6B FF …` |
| 0x1F0000–0x1F5FFF | — | — | 6 × 256-byte EDID 1.3 base blocks at 0x1F0000/1000/2000/3000/4000/5000 |
| 0x1F6000, 0x1F7000 | 0 | — | empty |
| 0x1F8000–0x1FFFFF | 34 195 | +0xFFFF | high-entropy (254 distinct byte values in the first 4 KiB), contains the EDID serial string `<unit serial>` twice; its first 32 bytes occur nowhere else in the dump |
| 0x1FA000, 0x1FB000, 0x1FC000 | — | — | 3 × EDID **1.4** base blocks |

EDID details (`§7 cmd 9`): all 9 blocks are manufacturer `GBT` (0x1C54), product 0x2800,
serial string `<unit serial>`, week 13 / year 2022, **valid checksum**, extension count 1 or 2
(so the 1.3 sets at 0x1F0xxx occupy 0x300 and the 1.4 sets 0x200 of each 4 KiB page).

The 0x1B0010 ramp table also appears inside 0x1D0000 at a constant delta
(`0x1B0010 → 0x1D1402`, delta 0x213F2), i.e. 0x1D0000 is the same kind of structure with a
different prologue.

**[H]** Interpretation: 0x1B/0x1C and 0x1D/0x1E are **two A/B copies of per-panel calibration
data** (gamma / overdrive-style LUT ramps — monotonically increasing 16-bit tables, tens of KB).
0x1B = 0x1C (both copies intact), 0x1D ≠ 0x1E (36 410 bytes differ — one copy written later than
the other, or one is stale). 0x1F0000–0x1FDFFF is the **EDID set** (6 × 1.3 + 3 × 1.4 variants of
the same identity), and **0x1F8000–0x1FFFFF is per-unit data** (unique in the dump, absent from
every vendor image, contains the unit's serial number) — consistent with HDCP keys plus
unit-specific tables.

**[V]** No constant reference to these sectors exists in the 8051 image: `MOV DPTR,#0x1B00/0x1C00/
0x1D00/0x1F00/0x1F80/0x1FC0` = 0 hits each (`0x1E00`'s 12 hits are reads of the *code-space*
table at 0x1E00, not the flash data sector), and no `MOV A,#0x1B..0x1F` is ever loaded into the
flash address byte. So either the scaler hardware consumes them directly, or the OEM tool does.
Note the negative result for the SDK: `_EDID_ADDRESS_FLASH` defaults to 0 in
`RL6410_Project_Default.h:701-702`, so the address is a project setting that does not appear in
the code we can read.

---

## 5. Two corrections to earlier working notes

1. `MOV 0x30,#imm` was recorded as "0 hits"; the literal byte pattern does occur 7 times, but
   none is a real instruction (§1.4, §7 cmd 5). The claim "base offset is only ever set by the
   boot stub or 0x6000" survives, now with the false positives enumerated.
2. "The MCU firmware appears not to contain a flash-write driver" is **wrong**: the
   `ACCESS_FLASH_*` engine driver exists at 0x14:99F6 and mirrors (§3.1).

---

## 6. Open questions

1. Who evaluates `AA 55` at 0xF8FE on a cold boot: RTD2718 boot ROM, ISP tool, or nothing (dead
   OEM marker)? Not determinable from the 4 MiB dump.
2. Does `PBANK_SWITCH` survive a power cycle (battery/strap), or is slot B always transient?
   Live probe: run after a cold start and read the OSD FW version; ISP cannot read MCU xdata.
3. Does the vendor tool write both slots on update? Compare a post-update full dump of a unit
   flashed with F10 against `0x000000` and `0x200000`.
4. Exact semantics of `XDATA[0xD7EC]` (gates activation; value 1 = "do nothing") and of
   `0x3789` (32-bit helper with `DIV AB` at 0x37C2).
5. Which consumer reads 0x1B/0x1C and 0x1D/0x1E — scaler hardware path or OEM tool.

---

## 7. Commands the conclusions depend on

All run from `~/Projects/m28u-dualbank`, all exit code 0.

1. `sha256sum ~/Projects/m28u-smartod/dumps/M28U_live_F08_full_1.bin`
   → `a12cb3dcf0dec6f95017eb2cfe7503bec3d81dec47e596e7da760bfc6a94fac7`
2. per-bank map: `python3 -I - <<'EOF'` loop over `range(0x40)` printing
   `bank, nonFF, first16` of `d[b*0x10000:(b+1)*0x10000]`.
3. `LCALL 0x6000` inventory: `d.find(bytes.fromhex('126000'))` in a loop → `['0xe953','0x20e956']`;
   `MOV DPTR,#0xFFFF` inventory with a scan that stops at the next `MOV DPTR`/`RET`/`LJMP`.
4. `python3 -I tools/dis8051.py <dump> 0 50F1 24` and `… 0x20 50D6 30`
   (boot stubs, identical); `… 0 6000 22` and `… 0x20 6000 22` (`0x6000` primitive).
5. `88..8F 30` / `75 30` / `F5 30` / `E5 30` candidate enumeration with context bytes, then
   manual disassembly of each candidate (`§1.4`).
6. `0x0B9B + 0x13*32 == 0x0DFB` check plus `python3 -I tools/dis8051.py <dump> 0 0B9B 19`,
   `… 0 0D17 19`, `… 0 5350 60`, and hex dump of `0x0DFB`/`0x411D`.
7. search for `90 F8 FE` (0), `90 FF FD` (11, all reads or one table), `90 FF FE` (1, table at
   0x3358BD), `AA 55` (17), `55 AA` (0).
8. `MOV DPTR,#0xFF78` sites with 14 following bytes; scan for `74 1B..1F` after `90 FF 78/79/7A`
   → none.
9. EDID parse of 0x1F0000–0x1FFFFF: 9 blocks, `00 FF FF FF FF FF FF 00` header, mfg decode,
   `0x7E` extension count, checksum `sum(block)&0xFF == 0`.
10. region stats: per-sector `nonFF`, last non-FF, FF-runs ≥10, `d[0x1B0000:0x1C0000]` vs
    `d[0x1C0000:0x1D0000]` (0 differing bytes) and `d[0x1D0000:0x1E0000]` vs
    `d[0x1E0000:0x1F0000]` (36 410 differing bytes); `0x1B0010` 64-byte probe found at
    0x1D1402.
11. image identity: `d[0x200000:0x3B0000] == open('firmware/M28U_F10_mod.bin','rb').read()` →
    `True`; same comparison against `M28U_F10_stock_from_gzf.bin` and `M28U_F11_stock.bin` →
    `False`; `len()` of all three = 1 769 472.
12. version records: hex + ASCII dump of `0x0A9E60` (`FW :F08     20211027`) and `0x2A9E50`
    (`FW :F10     20220518`).

SDK citations: `Kernel/Common/L51_bank.a51:412-418` (`?C_BANKOFFSET`), `:487-496`
(`?C_INITSEG`); `Kernel/Common/STARTUP.a51:100-121`; `Kernel/Scaler/ScalerFunction/Code/
ScalerMcu.c:132` (`g_ucBankOffset _at_ 0x30`); `Kernel/Scaler/RL6410_Series_Scaler/Header/
RL6410_Series_McuCommonInclude.h:391-395`; `User/RTD Series/RTD2014Function/Code/
RTD2014UserBoot.c:26-36, 82-108`; `Kernel/User Common Function/Code/UserCommonInterface.c:279`;
`Kernel/System/Code/SysMain.c:155-158`.
