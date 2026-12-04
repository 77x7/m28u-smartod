# Boot-slot selection and XDATA `0xD7EC` (M28U 4 MiB dump)

Status: 2026-12-04, read-only. Branch `re-d7ec`.
Artifact: `dumps/M28U_live_F08_full_1.bin` (4 194 304 bytes),
sha256 `a12cb3dcf0dec6f95017eb2cfe7503bec3d81dec47e596e7da760bfc6a94fac7` (`§9 cmd 1`).

Legend: **[V]** = verified from dump bytes / disassembly or SDK source `file:line`;
**[H]** = hypothesis. "[not found]" = searched and absent, searches listed in §8.
Address model: file offset = `bank*0x10000 + addr`. Slot A = banks `0x00–0x14` (F08),
slot B = banks `0x20–0x34` (F10); `0x14` is the bank offset of the second code half of both
builds (`LJMP 0x0D17` = call relative bank `0x14`, `LJMP 0x0B9B` = call relative bank `0`).
`XDATA 0xFFFF` = the code-bank (paging) register, `XDATA 0xFF78..0xFF7C` = the flash engine.

---

## 0. Answers

| # | question | answer |
|---|---|---|
| — | which slot boots now | **slot B (F10)** from this dump's contents, cold boot [V] code+bytes; the "`XDATA 0xFFFF` reads 0 at power-on" premise is [H] |
| Q1 | what writes `D7EC` | slot A: one writer, `14:9D60`; slot B: only `24:F2B5/F2CA/F2D2` (a different protocol); plus boot clear + init table `41 d7 ec 00` @ `0x4357` [V] |
| Q2 | where the value comes from | flash marker `AA 55` at `0x20F8FE`: present → `D7EC=2`, absent → `D7EC=1` [V] |
| Q3 | who reads / calls it | 5 readers in slot A (`00:E93C`, `00:E472`, `00:FD04`, `00:FD0C`, `14:8F78`, `14:AFB0`) + `24:5A89` in slot B; the `D7EC`-driven dispatch in `14:A98D` is **dead** for values ≠1 [V] |
| Q4 | slot B behaviour | slot B never uses `D7EC` to pick a slot: it gates on its own copy `D811` (`34:A0E3`, `20:E92C`); `0xD7EC` is reused by slot B's bank `0x24` as a `0x14`/`0x22` handshake flag [V] |
| Q5 | update target | `14:9D6B` maps `2→D7E6`, `3→D7DE`, seeded by the init table with `20 f3 04 00 05` / `34 f3 04 00 05`; but its only call site (`14:AFB7`) is in the dead branch, so no live `D7EC`-driven update path in this build [V] |

Short version: the slot-A boot code checks a 2-byte marker in slot B, stores the result in
`D7EC` (`2` = valid, `1` = invalid), and for `2` writes bank `0x20` into the paging register and
restarts into slot B. This dump has `aa 55` at `0x20F8FE`, so it boots slot B.

---

## 1. Q1 — what writes `XDATA 0xD7EC`?

`MOV DPTR,#0xD7EC` (`90 d7 ec`) occurs 11 times (`§9 cmd 3`):

| site | code |
|---|---|
| `00:E472` | `00:E46D` (case 4/5 helper) — read, copies to `C99B` |
| `00:E93C` | `00:E929` (slot-A activation) — read |
| `00:FD04` | read → `R7` → `LJMP 0x369B` (→ `14:9E77`) |
| `00:FD0C` | read → `R7` → `LJMP 0x369B` |
| `14:8F78` | `14:8EF3` member — read → `14:AF94` map → `LCALL 0x368F` (→ `0x6000`) |
| `14:9D60` | **write** `1`/`2` |
| `14:AFB0` | `14:AFA9` — read → `14:9D6B` |
| `24:5A89` | slot-B bank `0x24` — read (`==0x22`) then write `0` |
| `24:F2B5` | slot-B bank `0x24` — **write** `0x14` |
| `24:F2CA` | slot-B bank `0x24` — **write** `0x22` |
| `24:F2D2` | slot-B bank `0x24` — **write** `0` |

### 1.1 The only slot-A writer is the marker validator `14:9D10` [V]

```
14:9D1F  MOV DPTR,#0xFFFD ; CLR A ; MOVX @DPTR,A     ; XDATA_BANK_START = 0
14:9D24  R3=0x01
14:9D26  MOV DPTR,#0xC9A2
14:9D29  INC A            ; A=1
14:9D2A  MOVX @DPTR,A     ; C9A2 = 01  (dest generic ptr 01:C99B)
14:9D2C  MOV A,#0xC9 ; MOVX @DPTR,A   ; C9A3 = C9
14:9D30  MOV A,#0x9B ; MOVX @DPTR,A   ; C9A4 = 9B
14:9D33  INC R3           ; R3=2  -> length 2
14:9D34  R2=0x00 ; R5=0xFE ; R4=0xF8 ; R7=0x20
14:9D3C  LCALL 0x99E8     ; read 2 bytes from flash bank 0x20, offset 0xF8FE -> 01:C99B
14:9D3F  R0=0x9B R4=0xC9 R5=0x01  R3=0xFF R2=0x60 R1=0x45  R6=0 R7=2
14:9D4F  LCALL 0x3FEF     ; memcmp(01:C99B, 14:6045, 2)
14:9D52  MOV A,R7 ; JNZ 9D5B
14:9D55  MOV DPTR,#0xD7E4 ; INC A        ; A = 1
14:9D59  SJMP 9D5F
14:9D5B  CLR A          ; A = 0
14:9D5C  MOV DPTR,#0xD7E4
14:9D5F  MOVX @DPTR,A   ; D7E4 = 1 (match) / 0 (no match)
14:9D60  MOV DPTR,#0xD7EC
14:9D63  INC A          ; A = 2 / 1
14:9D64  MOVX @DPTR,A   ; D7EC = 2 / 1
14:9D65  MOV DPTR,#0xD7E4 ; MOVX A,@DPTR ; MOV R7,A ; RET   ; returns D7E4
```

`14:99E8` arg convention (confirmed from its prologue `14:99E8–14:9A55`): `R4:R5` = 16-bit flash
offset, `R2:R3` = length, `R7` = flash bank; source bytes are read through `0xFF7B` and stored to
the generic pointer built at `C9A2..C9A4`. So the compare target is **bank `0x20`, offset
`0xF8FE`, 2 bytes** = file `0x20F8FE` = `aa 55` (`§9 cmd 4`), constant at `14:6045` = `aa 55`
(`14:6045` = `aa 55 00 12 7a 8f …`).

### 1.2 Boot-time clear and init [V]

* The boot stub (`00:50F1`) clears `XDATA 0xC500–0xFAFF` (`00:5108–00:5114`), which covers
  `0xD7EC`; the soft restart into slot B runs the same stub (`20:50D6`, byte-identical prefix),
  so `D7EC`/`D7E4` are cleared again on the way into slot B.
* The `?C_INITSEG` table at `0x411D` writes `D7EC=0` from the entry `41 d7 ec 00` at `0x4357`,
  and `D7E4=0` (`41 d7 e4 00`), `D7E5..D7E9 = 20 f3 04 00 05`, `D7DD..D7E1 = 34 f3 04 00 05`.
  Slot B's table at `0x2040ED` has **no** `41 d7 ec` entry (`§9 cmd 5/6`).

### 1.3 Slot B's `D7EC` is a different protocol [V]

Slot B (F10) relative bank `0x04` (absolute `0x24`) writes the same cell with values that are
not the boot-selection coding:

```
24:F2B5  MOV DPTR,#0xD7EC ; MOV A,#0x14 ; MOVX @DPTR,A ; RET
24:F2CA  MOV DPTR,#0xD7EC ; MOV A,#0x22 ; MOVX @DPTR,A ; RET
24:F2D2  CLR A ; MOV DPTR,#0xD7EC ; MOVX @DPTR,A ; RET
24:5A89  MOV DPTR,#0xD7EC ; MOVX A,@DPTR ; XRL A,#0x22 ; JNZ 5AB7 ; MOVX @DPTR,A  ; consume
```

`0x14` and `0x22` are handled as one-shot commands (set by the two setters, cleared by the
consumer). No slot-B code ever tests `D7EC` for `1`/`2` (`§9 cmd 3`).

---

## 2. Q2 — where the value comes from / what it means

| value | meaning | producer |
|---|---|---|
| `0` | reset/cleared | boot stub `0xC500–0xFAFF` clear; init `41 d7 ec 00` @ `0x4357` |
| `1` | slot-B marker **invalid** → slot A stays | `14:9D60` |
| `2` | slot-B marker **valid** → boot slot B | `14:9D60` |
| `3` | would select bank `0x34` — **no in-image writer** | — (`14:AF94` maps it, nothing sets it) |
| `0x14`,`0x22` | slot-B `bank 0x24` handshake, unrelated to slot choice [H] | `24:F2B5`, `24:F2CA` |

The `1`/`2` coding is exactly the comparison result: `memcmp` return `0` → `D7E4=1,D7EC=2`;
non-zero → `D7E4=0,D7EC=1`. `14:9D10` therefore is a marker **validator**, not a flash writer:
`14:99E8` copies flash → XDATA (data port `0xFF7B`, store via `0x384D`).

---

## 3. Q3 — who reads / calls it

### 3.1 The call chain [V]

```
00:DB0E  LCALL 0xBFDF ; LCALL 0x0FE9
         MOV DPTR,#0xFFFF ; MOVX A,@DPTR ; JNZ 0xDB1D
00:DB1A  LCALL 0xFE30                  <- only when XDATA[0xFFFF] == 0
00:FE30  LJMP 0x3695                   (common-area thunk)
0x3695   MOV DPTR,#0xA98D ; LJMP 0x0D17   (call relative bank 0x14)
14:A98D  LCALL 0xB402
14:B402  LCALL 0x9D10                  <- validator, sets D7EC 1/2, returns D7E4 in R7
         MOV DPTR,#0xD7E4 ; MOV A,R7 ; MOVX @DPTR,A ; RET
14:A98D  MOV A,R7 ; DEC A ; JZ 0xA9AE  <- only R7==1 is reachable
14:A9AE  LCALL 0x3689                  -> 00:E929
00:E929  LCALL 0x3789 … ; MOV DPTR,#0xD7EC ; MOVX A,@DPTR ; MOV R7,A
         XRL A,#0x01 ; JZ 0xE956       <- D7EC==1: return, no switch
         R3=1,R2=0xC9,R1=0x9B ; LCALL 0x36AD   -> 14:AF94 (maps D7EC -> bank byte)
14:AF94  MOV A,R7 ; ADD A,#0xFD ; JZ 0xAFA0 (3->0x34) ; INC A ; JNZ 0xAFA4 (else 0)
         MOV A,#0x20 (2->0x20) ; LCALL 0x383B ; RET
00:E94E  MOV DPTR,#0xC99B ; MOVX A,@DPTR ; MOV R7,A
00:E953  LCALL 0x6000                  <- bank switch + restart
```

`00:6000` = `MOV 0x30,R7 ; CLR IE.7 ; MOV DPTR,#0xFFFF ; MOV A,R7 ; MOVX @DPTR,A ;
NOP×4 ; MOVX A,@DPTR ; JZ 0x6013 ; LCALL 0x0000 ; RET` — i.e. store the bank into IRAM `0x30`
and the paging register `0xFFFF`, then re-enter the reset vector `0x0000`, which in the newly
mapped bank is `LJMP <slot stub>` (`02 50 F1` in slot A, `02 50 D6` in slot B).

### 3.2 The dispatch in `14:A98D` is dead past case 1 [V]

```
14:A98D  LCALL 0xB402     ; R7 := D7E4, in {0,1} by construction
14:A990  MOV A,R7
14:A991  DEC A  ; JZ 0xA9AE   R7==1 -> activate            (live)
14:A994  ADD A,#0xFE ; JZ 0xA9A5   R7==3 -> 00:FD04        (dead)
14:A998  DEC A  ; JZ 0xA9A8       R7==4 -> 00:FD0C        (dead)
14:A99B  DEC A  ; JZ 0xA9AB       R7==5 -> 00:E46D        (dead)
14:A99E  ADD A,#0x03 ; JNZ 0xA9B1  else RET
14:A9A2  LJMP 0xAFA9              R7==2 -> update request   (dead)
```

Because `B402` always returns `R7 = D7E4 ∈ {0,1}`, only `0xA9AE` is reachable; `0` falls through
to `RET`. Searches for other entries into this code found none: `12 36 89` occurs only at
`14:A9AE`, `02 36 83` only at `14:A9AB`, `12 36 A1` only at `00:E4A1`, `12 36 AD` only at
`00:E94B` (`§9 cmd 7`). So `00:FD04`, `00:FD0C`, `00:E46D`, `14:AFA9` and everything they call
(including `14:8F78`, `14:AFB0`, `14:9D6B`) are unreachable code retained by the linker.

### 3.3 The live readers [V]

`00:E929` is the only **live** consumer of `D7EC`: `1` → leave slot A running; `2` → map to
`0x20`, write it to `0xFFFF`, restart into slot B.

---

## 4. Q4 — what does slot B do?

Slot B (F10) runs the same structure with its own variables and its own code bank `0x34`:

```
20:FE30  LJMP 0x203665                        (slot-B common-area thunk)
0x203667 MOV DPTR,#0xB298 ; LJMP 0x0D17       -> 34:B298 (slot B + relative bank 0x14)
34:B298  LCALL 0xBD53                         -> 34:BD53: LCALL 0xA0E3 ; store D809
34:A0E3  ... validator, 2 bytes from flash 0x20F8FE via 34:9B39, memcmp with 34:5FD8 (aa 55)
         D809 = 1/0 ; D811 = 2/1 ; RET with R7 = D809
34:B29B  MOV A,R7 ; DEC A ; JZ 0xB2B9         only R7==1 reachable (same dead 2..5 chain)
34:B2B9  LCALL 0x3659                         -> 20:E92C
20:E92C  MOV DPTR,#0xD811 ; MOVX A,@DPTR ; XRL A,#1 ; JZ 0xE959   ; D811==1 -> return
20:E94E  LCALL 0x367D                         -> 34:BA97
34:BA97  MOV A,R7 ; ADD A,#0xFD ; JZ 0xBAA3 (3->0x34) ; INC A ; JNZ 0xBAA7 (else 0)
         MOV A,#0x20 (2->0x20) ; LCALL 0x380B ; RET
20:E956  LCALL 0x6000                          ; switch/restart
```

* `D811` is slot B's equivalent of slot A's `D7EC`; `D809` the equivalent of `D7E4`.
* Slot B **never reads `D7EC` for slot selection**. Its `D7EC` use is the bank-`0x24`
  `0x14`/`0x22` handshake (§1.3).
* Entry into slot B is therefore a two-stage restart: slot A sets `0xFFFF = 0x20` and restarts;
  slot B's `20:DB11` checks `MOV DPTR,#0xFFFF ; MOVX A,@DPTR ; JNZ 0xDB20`, so the second pass
  skips the whole validator/switch block (no loop). This also explains the gate at `00:DB0E`:
  the select-once logic runs only while `0xFFFF == 0`.
* `0xFFFF` is the paging register, not plain RAM: the bank trampoline at `00:537E`
  (`MOV 0x2F,A ; LCALL 0x0DFB ; MOVX @DPTR,A` with `DPTR = 0xFFFF`) writes `IRAM[0x30] + relative
  bank` to it on every `?B_SWITCH`, and `0x0DFB` is literally `PUSH PSW ; ADD A,0x30 ; POP PSW ;
  RET` (= Keil `?C_BANKOFFSET`). **[H]** the write takes effect as a hardware page select and
  survives the `LCALL 0x0000` restart; nothing in the dump proves the silicon behaviour.

[H] Consequence for this dump: on a true cold boot `0xFFFF` reads 0, slot A runs, validates
slot B, and restarts into slot B; every later reset with `0xFFFF = 0x20` starts in slot B
directly. Power-cycle retention of the register is not determinable from the image.

---

## 5. Q5 — what is the "update target" tied to `D7EC`?

`14:9D6B` builds a request block from `R7 = D7EC` (`14:AFB0–14:AFB7`, with `R5=6`, `R6=7`):

```
14:9D6B  CLR A ; MOV R6,A ; MOV DPTR,#0xC99B ; MOVX @DPTR,A   ; C99B = 0
         MOV A,R7 ; ADD A,#0xFD ; JZ 0x9D86        ; R7==3 -> D7DE record
         INC A ; JNZ 0x9D93                        ; R7!=2 -> no address
         LCALL 0xA1F2 ; ADD A,#1 ; MOV R3,A
         MOV DPTR,#0xD7E6                          ; R7==2 -> D7E6 record
14:9D86  (R7==3) LCALL 0xA1FC ; ADD A,#1 ; MOV R3,A ; MOV DPTR,#0xD7DE
14:9D8F  MOVX A,@DPTR ; ADDC A,#0 ; MOV R2,A
14:9D93  A = R5 ; 0 -> C99B=0xAA, 1 -> C99B=0x55, else 0xFF
14:9DB3  build 01:C99B packet ; LJMP 0x2A4D
```

The two records are seeded by the init table (`§9 cmd 5`):

| record | bytes | first byte |
|---|---|---|
| `D7E5..D7E9` | `20 f3 04 00 05` | `0x20` (slot B base bank) |
| `D7DD..D7E1` | `34 f3 04 00 05` | `0x34` (slot B + relative `0x14`) |

So the intended mapping is "`D7EC` value → which slot's bank record the update request refers
to": `2 → 0x20`, `3 → 0x34`. In this build `D7EC` can only be `1` or `2`; the only caller of
`14:9D6B` is `14:AFB7` inside the unreachable `R7==2` branch of `14:A98D` (`§9 cmd 7`).
**No live code path in this image turns `D7EC` into an update request.** The live slot-B
dispatcher is `34:A2FD` (thunk `0x366D`), which takes its target from `D80A`/`D802`, not from
`D7EC`:

```
34:A2FD  R7==3 -> target bank from D802, size from D804
         R7==2 -> target bank from D80A, size from D80C
         else RET
```

---

## 6. End-to-end answer for this dump

1. [V] Slot-A stub `00:50F1` clears `IDATA` (except `0x30`) and `XDATA 0xC500–0xFAFF`, then
   runs init table `0x411D` (`?C_INITSEG`), which writes `D7EC=0`, `D7E4=0`.
2. [V] `?C_START` (thunk `0x36B3` → `00:E233`) reaches main init `00:DB0E`.
3. [V] `XDATA 0xFFFF` is 0 on a cold boot [H], so `00:DB1A` calls `00:FE30` → `14:A98D` →
   `14:9D10`.
4. [V] `14:9D10` reads `aa 55` at file `0x20F8FE` (slot B first bank, offset `0xF8FE`) and
   matches constant `aa 55` at `14:6045` → `D7E4=1`, `D7EC=2`.
5. [V] `14:A98D` sees `R7=1` → `00:E929`; `D7EC != 1` → `14:AF94` maps `2 → 0x20` →
   `00:6000` writes `0x20` to `XDATA 0xFFFF` (and `IRAM 0x30`) → `LCALL 0x0000`.
6. [V] The reset vector in bank `0x20` is `LJMP 0x50D6`; slot B's init table `0x2040ED` runs
   (no `D7EC` write), and `20:DB11` sees `0xFFFF != 0` → skips the selector → **slot B runs**.
7. [V] Slot B identifies itself as F10: `FW :F10     20220518` at file `0x2A9E71`; slot A is
   `FW :F08     20211027` at file `0x0A9E84`.

Counterfactual [V]: with `0x20F8FE != aa 55`, `D7EC=1`, `00:E929` returns at `00:E943`
(`XRL A,#1 ; JZ`), no `0x6000` call, and slot A (F08) keeps running.
Counterfactual [H]: `D7EC=3` would have booted bank `0x34`; nothing writes 3.

---

## 7. Corrections to `notes/RE_DUALBANK.md`

1. `§1.5` says `14:AF94` "maps 3→0x34, **4**→0x20". The bytes are `24 FD` (`ADD A,#0xFD` = −3)
   and `04` (`INC A` = −2), so it is **3→0x34, 2→0x20** (`§9 cmd 2`). This matters because
   `D7EC=2` is the value the validator produces.
2. `§1`/`§3.4` say "no code, flag or data byte in this dump chooses between slot A and slot B at
   power-on". That is wrong: `00:DB0E → 00:FE30 → 14:A98D → 14:9D10` chooses, using the `AA 55`
   marker at `0x20F8FE` and the paging write in `00:6000`. Only *power-cycle persistence* of
   `XDATA 0xFFFF` remains outside the image.
3. Open question 4 (`D7EC` semantics) is answered in §1–§5 above; open question 1 (who evaluates
   `AA 55`) is answered: `14:9D10`, reached from `00:DB0E`.
4. `§3.4` says the only runtime flags are `D7EC` and the `0xC99B` block; `D7E4`/`D811` should be
   added as the validator result flags.

---

## 8. "Not found" searches

* No `MOV 0x30,#imm` that sets the base offset outside `0x6000`/`0x206000` (re-checked in
  `RE_DUALBANK.md §1.4`; not re-run here).
* No writer of `D7EC = 3` anywhere in the 4 MiB image (`§9 cmd 3`: 11 sites, none writes 3).
* No `LCALL`/`LJMP` into `14:AFA9`, `00:FD04`, `00:FD0C`, `00:E46D` other than the `14:A98D`
  dispatch thunks `0x3677/0x367D/0x3683` (`§9 cmd 7`).
* Slot B's init table `0x2040ED` contains no `41 d7 ec` entry (`§9 cmd 6`).

---

## 9. Commands the conclusions depend on

All run from `~/Projects/m28u-d7ec`; `B` is the dump path.

1. `sha256sum "$B"` → `a12cb3dcf0dec6f95017eb2cfe7503bec3d81dec47e596e7da760bfc6a94fac7`, exit 0.
2. `python3 -I tools/dis8051.py "$B" 0x14 9D10 88` (and `0x14 A98D 40`, `0x00 E929 48`,
   `0x14 AF94 24`, `0x00 6000 24`, `0x14 99E8 112`) — exit 0 each; output saved to
   `/tmp/opencode/d7ec_9d10.txt`, `d7ec_a98d.txt`, `d7ec_e929.txt`, `d7ec_af94.txt`,
   `d7ec_6000.txt`, `d7ec_99e8.txt`.
3. `python3 -I - <<'EOF'` searching `bytes.fromhex('90d7ec')` over the whole file and printing
   `bank:addr` for each hit → the 11 sites in §1, exit 0.
4. same style: `print(d[0x20F8FE:0x20F900].hex(' '))` → `aa 55`; `d[0x146045:0x14604B]` →
   `aa 55 00 12 7a 8f`; `d[0x345FD8:0x345FDE]` → `aa 55 00 12 79 1b`, exit 0.
5. init-table walker: decodes `?C_INITSEG` entries from `0x411D` with control byte
   `kind = c&0xC0`, `count = c&0x3F`, bit 5 ⇒ `count = c&0x1F`, repeat byte (0 means 1),
   terminator `0x00`; result `entries=111 xdata_writes=298 end=0x4384`, `D7EC=0`, `D7E4=0`,
   `D7E5..D7E9 = 20 f3 04 00 05`, `D7DD..D7E1 = 34 f3 04 00 05`, exit 0.
6. same walker from `0x2040ED` → `entries=112 xdata_writes=316 end=0x204369`, `D7EC` not
   written, `D811=0`, `D809=0`; `d.find('41d7ec')` in `0x2040ED..0x204369` → no hit, exit 0.
7. `python3 -I - <<'EOF'` `d.find()` loops for `123683`, `023683`, `123689`, `023689`, `123677`,
   `023677`, `12367d`, `02367d`, `1236a1`, `1236ad`, `12368f` → the singletons quoted in §3.2,
   exit 0.
8. `python3 -I tools/dis8051.py "$B" 0x00 50F1 156` (boot stub), `0x00 FE20 32` (`00:FE30 =
   02 36 95`), `0x00 DB00 48` (validator gate), `0x00 0DFB 40` (`?C_BANKOFFSET`), `0x00 537E 80`
   (`?B_SWITCH` paging write), `0x34 B298 80`, `0x20 E92C 72`, `0x34 A0E3 80`, `0x34 BA97 60` —
   exit 0 each.
