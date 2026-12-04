# NOT FOUND: the DDC/CI Set-VCP parser and the `0xE003` handler; the OSD item-id → menu-label names.

**Found:** the sRGB predicate is `D121 == 5`; every gate and forced write keyed on it is enumerated
below with a 1-byte patch per site, and OD's lock is proven to be menu-greying only.

**Not found / not answered, in full:** (1) the DDC/CI **Set-VCP entry point** that parses the 2-byte
code (`51 84 03 HH LL VH VL`, slave 0x6E) — the searches are listed in §7.3, the reply-side plumbing is
in §7; (2) the **numeric OSD item id → menu label** mapping — the OSD text is not in this image
(§6.2 proves it); (3) therefore the *name* of each gated row is not proven, only its id and its exact
guard expression; (4) per-setting DDC gating is proven only for **OD** (not gated) — the other rows'
set paths were not individually traced, so "DDC refusal" is *unproven* for them (the value-apply
helper in §4 is shared, so it very likely applies, but that is [H]).

Everything below is from bytes/disassembly of `M28U_F11_stock.bin`
(sha256 `1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0`). `[V]` = verified by
bytes or disassembly. `[H]` = hypothesis/interpretation, not proven.

Branch `re-srgb`. The analysis is commit `66d8b2c27dcfa723a83c9c16300834e163e47152` ("notes: F11 sRGB
picture-mode lock analysis …"), whose `git diff --stat master...66d8b2c` was:

```
 notes/RE_SRGB.md | 595 +++++++++++++++++++++++++++++++++++++++++++++++++++++++
 1 file changed, 595 insertions(+)
```

Later commits on the branch only correct and extend this same file (item-table alignment fix, evidence
citations), so the branch-head stat is one file with a few more insertions; the exact head SHA and
`git diff --stat master...HEAD` are in the task report.

---

## 1. The lock primitive: one byte, `D121 == 5`  [V for the code; H for "5 = sRGB"]

Every "this row/setting is not available together with the special picture mode" check in the image is
a comparison of the XDATA byte **`D121`** against the literal **`0x05`**. [V] There is no other
equality test on `D121` (§1 scan). `D121` is a *mode index* written only by the picture-mode apply
routine, so the whole lock family hangs on that one byte. [V]

**That mode 5 is the one the OSD calls "sRGB" is [H]**, and rests on these observations, not on a
string:

* the gated rows are exactly the picture-quality rows (14 ids of the picture menu, §3) plus a
  value-apply refusal (§4), which is the behaviour the brief describes for sRGB;
* `D121==5` is the *only* equality test in the image besides `D121==9` (a report override, §5.3), so
  if any picture mode locks rows, it is mode 5;
* the OSD label text is not in this image (§6.2), so the name cannot be read from bytes.

Evidence for the primitive:

* `03:6D51` is a 6-byte helper used by the menu code:

  ```
  03:6D51  90d121   MOV DPTR,#0xD121
  03:6D54  e0       MOVX A,@DPTR
  03:6D55  6405     XRL A,#0x05        ; Z=1  <=>  sRGB mode active
  03:6D57  22       RET
  ```

* An exhaustive scan for `MOV DPTR,#0xD121 / MOVX A,@DPTR / CJNE|XRL A,#imm` finds **10 sites** in
  the whole image (bank 0–0x14): **9 of them compare to `#5`**, and one (`13:DF53`) compares to
  `#9`. The only other literal use is the range test `6 <= D121 < 8` at `03:9ECF` (§3, id 0x2A).
  So `D121 == 5` *is* the sRGB test, and there is no second sRGB encoding.
* `D121` is read 52 times; it is written from exactly one place in the traced code, `14:7B77`
  (`MOV DPTR,#D121 ; MOV A,R5 ; MOVX @DPTR,A`), i.e. it is a *mode* variable, not a slider value. [V]
  The write sits in the picture-mode apply routine `14:7AF9`–`14:7C18`, which also stages the mode in
  `D130` (`14:7B32`–`14:7B38`) and re-applies the pipeline afterwards; a full caller trace of that
  routine was not completed, so *which* UI/DDC action reaches it is [H].

A second flag, **`D0F1 == 4`**, is tested together with the sRGB bit in the same helpers and means "the
other locked picture mode" (very likely HDR). `D0F1` is loaded by `MOV DPTR,#0xD0F1` at 70 sites in
the image, and 7 of those immediately compare it against 4 (§8 cmd 20). [V on the compare; H on the
name.]

### 1.1 Every `D121 == 5` compare site (the complete un-gate list)

Patch = change the **operand byte** `0x05` to `0xFF` so the compare can never match. `D121` has a
single writer (`14:7B77`, value taken from `R5`) and every consumer treats it as a small mode index,
so `0xFF` does not occur [V for the single writer, H for "cannot occur"].

| # | F11 opcode @ | **F11 operand byte (patch this)** | F10 opcode @ | **F10 operand byte** | effect of the compare |
|---|---|---|---|---|---|
| 1 | `03:6D55` `XRL A,#5` | `03:6D56` | `03:6D3D` | `03:6D3E` | the shared sRGB helper: flips Z for **all** callers |
| 2 | `03:9D75` `CJNE A,#5` | `03:9D76` | `03:9D5D` | `03:9D5E` | item 0x28 (§3) |
| 3 | `03:9E1C` `CJNE A,#5` | `03:9E1D` | `03:9E04` | `03:9E05` | item 0x2C |
| 4 | `03:9E55` `CJNE A,#5` | `03:9E56` | `03:9E3D` | `03:9E3E` | item 0x2B |
| 5 | `13:FA50` `CJNE A,#5` | `13:FA51` | `13:FA13` | `13:FA14` | in-sRGB force path (§5.2) |
| 6 | `14:7BA3` `CJNE A,#5` | `14:7BA4` | `14:7A0B` | `14:7A0C` | clears `D0E9.0` in sRGB (§5.1) |
| 7 | `14:A4D2` `CJNE A,#5` | `14:A4D3` | `14:A262` | `14:A263` | helper "value allowed?" (§4) |
| 8 | `14:A4F6` `CJNE A,#5` | `14:A4F7` | `14:A286` | `14:A287` | helper "value allowed?" |
| 9 | `14:A50B` `CJNE A,#5` | `14:A50C` | `14:A29B` | `14:A29C` | generic "picture locked" = `(D0F1==4 \|\| D121==5)` |

The F10 column is not derived by arithmetic on the F11 column: it comes from the same 10-site scan run
against the F10 image (§8 cmd 6b), and in every row the two offsets agree with the per-site shift that
`tools/addrmap.py` reports for that site (§8 cmd 7).

The scan that produced this list is §8 cmd 6 (F11) and cmd 6b (F10). Sites 1–4 lie in the bank-3 menu
block, where **F10 = F11 − 0x18**; the per-site shifts for 5–9 are F11 − 0x3D (`13:FA50`),
F11 − 0x198 (`14:7BA3`) and F11 − 0x270 (`14:A4xx`), each confirmed by a unique signature match in
`tools/addrmap.py` (§8 cmd 7). The tenth literal compare (`13:DF53  CJNE A,#0x09`) is a *report*
override in mode 9, not a lock: when `D121==9` the getter at `13:DF4F` answers the fixed value `0x32`
(50) instead of `D14A` — see §5.3. Its F10 twin is `09:FC82` (different bank in F10).

**Minimal global patch:** the nine operand bytes above → `0xFF`. Nine bytes, no code moved. That
removes every sRGB gate that is expressed as "compare against 5". It does **not** touch the
`D0F1==4` half of sites 7–9 or the `6 <= D121 < 8` test of item 0x28.

Why `0xFF` is the right replacement, and why it is safe per site [V]:

* `CJNE A,#imm,rel` jumps when `A != imm`; with `imm = 0xFF` and `D121` never 0xFF, it *always* jumps.
  In all eight `CJNE` sites the jump target is the "skip the lock" arm (`03:9D7B`, `03:9E22`,
  `03:9E5B`, `13:FA59`, `14:7BAD`, `14:A4D8`/`14:A4FC`/`14:A511`), so the lock block becomes dead
  code. The only flag side effect is `C = 1`, and no target tests carry before its next flag-setting
  instruction.
* `XRL A,#imm` (site 1) leaves `A = D121 ^ 0xFF`, i.e. A is clobbered but `Z` is forced to 0. All six
  callers of `0x6D51` (`03:9DB1`, `03:9DC5`, `03:9DF5`, `03:9E08`, `03:9E70`, `03:9EA4`, §8 cmd 19)
  use only the `Z` flag and the first five immediately do `JZ <grey> / LJMP 0x9F64`; the sixth
  (`03:9E70`) reloads `A` from `D105` before using it. So no caller reads the clobbered `A`.

---

## 2. The menu greying mechanism  [V]

The OSD row enable/disable state is computed per item id by a dispatcher:

```
03:9CDA  90c9e1  MOV DPTR,#0xC9E1
03:9CDD  ef      MOV A,R7            ; R7 = item id (argument)
03:9CDE  f0      MOVX @DPTR,A
03:9CDF  7ac9    MOV R2,#0xC9
03:9CE1  79e2    MOV R1,#0xE2
03:9CE3  126b2e  LCALL 0x6B2E
03:9CE6  7ac9    MOV R2,#0xC9
03:9CE8  79e2    MOV R1,#0xE2
03:9CEA  e4      CLR A
03:9CEB  ff      MOV R7,A
03:9CEC  122d47  LCALL 0x2D47         ; bank-4 trampoline, pre-update
03:9CEF  90c9e1  MOV DPTR,#0xC9E1
03:9CF2  e0      MOVX A,@DPTR
03:9CF3  123dac  LCALL 0x3DAC         ; keyed dispatch, table starts at 0x9CF6
```

`0x3DAC` is a code-space scanner over 3-byte entries `[target_hi][target_lo][key]`, terminated by
`00 00 <default_hi> <default_lo>`; it jumps to the handler for `key == item id`.

Table at **`03:9CF6`** (31 entries + default, verified by parsing the raw bytes, §8 cmd 22):

```
9d86 07 | 9e70 08 | 9e70 09 | 9e00 0a | 9e86 0b | 9dbc 0c | 9eaf 0d | 9e9c 10
9dd0 22 | 9ded 23 | 9e70 24 | 9e70 25 | 9e70 26 | 9e70 27 | 9d57 28 | 9ec7 2a
9e49 2b | 9e13 2c | 9ee5 2e | 9ef5 32 | 9ef5 33 | 9f05 39 | 9f21 3a | 9f2c 58
9f5c 62 | 9f5c 65 | 9ebb 74 | 9f54 7a | 9f35 7b | 9f3e 7c | 9f49 7d | 00 00 9f64
```

**Polarity: `R7 = 1` means disabled/greyed, `R7 = 0` means enabled.** [V]

* Every chain falls through to the shared tail `03:9F64  MOV R7,#0x00 ; RET` when the row is usable.
* The callers invert it: `03:75F3  12 9c da  ef 64 01  ...` = `R7 = !R7`, i.e. 1 → "enabled".
* `03:9CDA` is called with `R7 = item id` from the page builders; e.g. `03:81D0  7f 07  12 9c da`
  asks about item 0x07 (§6).

Patch idea for any single row: point its table entry at the shared "enabled" stub (`9d57 28` →
`9f64 28`) — a 3-byte data edit, no relocation — or change the row's `60 03` grey branch to `80 00`
(§3). Side effect: that row stops disappearing in **all** modes, not only sRGB.

---

## 3. Per-item lock table  [V for every guard, H for names]

`*` = the guard contains the sRGB test, i.e. the row is hidden in sRGB and the §1.1 patch (or the
row patch) unlocks it. "carry(x)" = the routine returns carry set.

The six-id handler `03:9E70` greys on `JZ` (i.e. in sRGB) and otherwise continues to the §4 helper
check; every other `*` chain does `LCALL 0x6D51 / JZ <grey> / LJMP 0x9F64`, or a direct
`CJNE A,#5,<continue> / <grey>`. For any single row a 2-byte local unlock exists: change the
`60 03` (`JZ +3`, jump to the grey arm) to `80 00` (`SJMP +0`, fall into `LJMP 0x9F64`), or change the
`CJNE`'s rel operand. For `03:9E70` the pair is `60 0e` → `80 00`, which falls through to the §4
helper instead. That unlocks **one** row in **all** modes; §1.1 unlocks all 14 sRGB-gated ids at
once.

| setting (OSD item id; label unknown) | lock site F11 | guards that grey it, in order | locked by sRGB | patch idea | side effect |
|---|---|---|---|---|---|
| 0x07 | `03:9D86` | `D143!=0`; 16-bit value at `C9F0 < 99`; carry(`0x2BC1`); carry(`0x2D2F`); **sRGB** | * | `03:9DB4 60 03` → `80 00` (fall into `LJMP 0x9F64`), or §1.1 site 1 | row also stops hiding for the non-sRGB reasons only if you patch the whole chain |
| 0x08 0x09 0x24 0x25 0x26 0x27 | `03:9E70` | **sRGB**; then `0x2C4B(D105)!=0` (the §4 helper) | * | §1.1 site 1 (all six share it) | six rows appear in sRGB |
| 0x0A | `03:9E00` | carry(`0x2BC1`); **sRGB** | * | §1.1 site 1 | — |
| 0x0B | `03:9E86` | carry(`0x2D41`); `0x2D05()==0x20` | no | `03:9E94 60 03`→`80 00` | not an sRGB lock |
| 0x0C | `03:9DBC` | `D143!=0`; **sRGB** | * | §1.1 site 1 | — |
| 0x0D | `03:9EAF` | `0x2D05()==0` required | no | — | — |
| 0x10 | `03:9E9C` | carry(`0x2BC1`); **sRGB** | * | §1.1 site 1 | — |
| 0x22 | `03:9DD0` | carry(`0x2BC1`); `D0E9.0`; carry(`0x2D2F`) | no | — | — |
| 0x23 | `03:9DED` | carry(`0x2BC1`); **sRGB** | * | §1.1 site 1 | — |
| 0x28 | `03:9D57` | `D143!=0`; `D120!=0`; carry(`0x2BC1`); **`D121==5`**; carry(`0x2D2F`) | * | §1.1 site 2 | — |
| 0x2A | `03:9EC7` | carry(`0x2BC1`); enabled only when `6 <= D121 < 8` | inverse | table entry `9ec7 2a` → `9f64 2a` | row appears in all modes |
| 0x2B | `03:9E49` | carry(`0x2BC1`); **`D121==5`**; `D0E9.0`; carry(`0x2D2F`) | * | §1.1 site 4 | — |
| 0x2C | `03:9E13` | `!carry(0x2BC1)` **&& sRGB**; `D0E9.0`; `D0E9.5`; `!D11E.2` | * | §1.1 site 3 | — |
| 0x2E 0x32 | `03:9EF5` | carry(`0x2D2F`); then carry(`0x2BC1`) | no | — | — |
| 0x33 | `03:9F05` | `D143!=0`; `D120!=0`; `D11E.0==0` | no | — | — |
| 0x39 | `03:9F21` | `D143==2` | no | — | — |
| 0x3A 0x58 0x7B | `03:9F2C` / `03:9F2C` / `03:9F35` | `D143!=0` | no | — | 0x3A and 0x58 share one handler |
| 0x62 0x65 | `03:9F5C` | `0x6DA8()!=0` | no | — | both ids share one handler |
| 0x74 | `03:9EBB` | `0x698A` bit0 clear (enabled when set) | no | — | — |
| 0x7A | `03:9F54` | `0x6DA8()!=0` | no | — | — |
| 0x7C | `03:9F3E` | `D12E!=1` | no | — | — |
| 0x7D | `03:9F49` | `D143==1` | no | — | — |

Raw evidence for the three direct-compare chains — `03:9D57` = id 0x28, `03:9E13` = id 0x2C,
`03:9E49` = id 0x2B (verbatim disassembly, §8 cmd 2–4):

```
03:9D57  90d143 MOV DPTR,#0xD143 ; e0 MOVX A,@DPTR ; 6003 JZ +3 ; 7f01 MOV R7,#1 ; 22 RET
03:9D60  90d120 MOV DPTR,#0xD120 ; ... same
03:9D69  122bc1 LCALL 0x2BC1 ; 5003 JNC +3 ; 7f01 ; 22
03:9D71  90d121 MOV DPTR,#0xD121 ; e0 ; b40503 CJNE A,#0x05,+3 ; 7f01 ; 22      <- sRGB grey
03:9D7B  122d2f LCALL 0x2D2F ; 4003 JC +3 ; 029f64 LJMP 0x9F64 ; 7f01 ; 22

03:9E13  122bc1 LCALL 0x2BC1 ; 400a JC 0x9E22 ; 90d121 ; e0 ; b40503 CJNE A,#0x05
03:9E1F  7f01 ; 22                                                              <- sRGB grey
03:9E22  90d0e9 ; e0 ; fe ; 30e003 JNB ACC.0 ; 7f01 ; 22                        <- D0E9.0 grey
03:9E2D  c4 SWAP A ; 13 RRC ; 5407 ANL A,#7 ; 30e003 JNB ACC.0 ; 7f01 ; 22      <- D0E9.5 grey
03:9E38  90d11e ; e0 ; 13 ; 13 ; 543f ; 20e003 JB ACC.0 ; 029f64 ; 7f01 ; 22

03:9E49  122bc1 ; 5003 ; 7f01 ; 22 ; 90d121 ; e0 ; b40503 CJNE A,#0x05 ; 7f01 ; 22  <- sRGB grey
03:9E5B  90d0e9 ; e0 ; 30e003 ; 7f01 ; 22 ; 122d2f ; 4003 ; 029f64 ; 7f01 ; 22
```

Values guarded by these flags: `D143` (three different meanings are tested: `==0`, `==1`, `==2`, so
it is an enum — most plausibly the display/HDR region) [H]; `D120` (an OSD page selector — set from
`0xCEC2` at `00:5AAA`, which also clears `D11E.2` when non-zero) [V that it is a page index];
`D11E`, `D0E9`, `D12E` = bit flags [V], names unknown.

---

## 4. Shared "value is locked" helper  [V]

There is one shared entry, **`14:A4BB`**, called from three banks through the common trampoline at
**`00:2C4B`** (`MOV DPTR,#0xA4BB ; LJMP 0x0D17`). Its 11 callers are `00:BE29`, `03:9E7A` (item
0x08/09/24/25/26/27), `0B:EA47`, `0B:F07C`, `0B:F0DD`, `0B:F148`, `0B:F220`, `0B:F41C`, `0B:F467`,
`0B:F6F4`, `0B:FE9E` (§8 cmd 18). It takes the candidate value in `R7`, stores it in `CA07`, and
returns `R7 = 1` for "locked", `R7 = 0` for "allowed", via three branches:

```
14:A4BB  90ca07  MOV DPTR,#0xCA07 ; ef ; f0          ; CA07 = candidate
14:A4C0  12266f  LCALL 0x266F                          ; R7 = class(candidate)
14:A4C3  bf0315  CJNE R7,#0x03,0xA4DB
14:A4C6  90d0f1  MOV DPTR,#0xD0F1 ; e0 ; 6404 XRL A,#0x04 ; 6007 JZ 0xA4D5
14:A4CE  90d121  MOV DPTR,#0xD121 ; e0 ; b40503 CJNE A,#0x05,0xA4D8
14:A4D5  7f01    MOV R7,#0x01 ; 22 RET                ;  class==3: locked iff (D0F1==4 || D121==5)
14:A4D8  7f00    MOV R7,#0x00 ; 22 RET

14:A4DB  90ca07  MOV DPTR,#0xCA07 ; e0 ; 6499 XRL A,#0x99 ; 701c JNZ 0xA4FF
14:A4E3  90d121  MOV DPTR,#0xD121 ; e0 ; ff ; 7d26 MOV R5,#0x26 ; 12926c LCALL 0x926C
14:A4ED  ef ; 6404 XRL A,#0x04 ; 6007 JZ 0xA4F9
14:A4F2  90d121  MOV DPTR,#0xD121 ; e0 ; b40503 CJNE A,#0x05,0xA4FC
14:A4F9  7f01    MOV R7,#0x01 ; 22 RET                ;  CA07==0x99: locked iff (class==4 || D121==5)
14:A4FC  7f00    MOV R7,#0x00 ; 22 RET

14:A4FF  90d0f1  MOV DPTR,#0xD0F1 ; e0 ; 6404 XRL A,#0x04 ; 6007 JZ 0xA50E
14:A507  90d121  MOV DPTR,#0xD121 ; e0 ; b40503 CJNE A,#0x05,0xA511
14:A50E  7f01    MOV R7,#0x01 ; 22 RET                ;  other values: locked iff (D0F1==4 || D121==5)
14:A511  7f00    MOV R7,#0x00 ; 22 RET
```

So `0xA4CE`, `0xA4F2`, `0xA4FF` are **internal labels of one routine**, not separate entry points;
there is no trampoline for `0xA4FF` (the `90 a4 ff` sequence at `10:A2BD` is data — the next byte is
`C3`, not `02`). This routine is the single place where a *set/apply* of a value is refused, so
patching sites 7–9 (`14:A4D3`, `A4F7`, `A50C` in §1.1) is what unlocks a **value change** while
sRGB is active; patching `03:6D51` only affects the OSD-row greying.

---

## 5. What the firmware *forces* while sRGB is active  (type (c) locks)

### 5.1 `D0E9.0` cleared in sRGB  [V]

```
14:7B8F  90d121 MOV DPTR,#0xD121
14:7B92  e0     MOVX A,@DPTR
14:7B93  ff     MOV R7,A
14:7B94  12bc3b LCALL 0xBC3B
14:7B97  90d0f1 MOV DPTR,#0xD0F1
14:7B9A  e0     MOVX A,@DPTR
14:7B9B  6404   XRL A,#0x04
14:7B9D  6007   JZ 0x7BA6              ; D0F1==4 -> clear
14:7B9F  90d121 MOV DPTR,#0xD121
14:7BA2  e0     MOVX A,@DPTR
14:7BA3  b40507 CJNE A,#0x05,0x7BAD   ; D121!=5 -> skip
14:7BA6  90d0e9 MOV DPTR,#0xD0E9
14:7BA9  e0     MOVX A,@DPTR
14:7BAA  54fe   ANL A,#0xFE
14:7BAC  f0     MOVX @DPTR,A            ; D0E9.0 = 0
14:7BAD  12848a LCALL 0x848A
```

So while `D0F1==4` or `D121==5`, **`D0E9` bit 0 is cleared every time this apply path runs** (it is a
recurring override, not a one-shot). `D0E9.0` is itself one of the greying inputs (ids 0x22/0x2B/0x2C),
so this is the firmware re-asserting the lock. Patch: site 6 in §1.1 (imm `0x05`→`0xFF`, so `CJNE`
always takes the skip at `7BAD`) — the `D0F1==4` clear is unaffected because it is a separate `JZ`.

### 5.2 sRGB zeroes a value in the 0x13-bank path  [V]

```
13:FA4C  90d121 MOV DPTR,#0xD121 ; e0 ; b40506 CJNE A,#0x05,+6
13:FA53  e4 CLR A ; ff MOV R7,A ; fe MOV R6,A ; 1230dd LCALL 0x30DD ; 0230e3 LJMP 0x30E3
```

i.e. in sRGB the routine calls `0x30DD` with `R6=R7=0` and returns early — a forced write of 0 into
whatever `0x30DD` addresses. Patch: site 5.

No other forced writes keyed on `D121` exist (the 9-site scan is exhaustive).

### 5.3 Picture mode 9 forces a reported value  [V]

```
13:DF4F  90d121 MOV DPTR,#0xD121 ; e0 ; b4090a CJNE A,#0x09,+0x0A
13:DF56  12fbd6 LCALL 0xFBD6 ; 900001 MOV DPTR,#0x0001 ; 7432 MOV A,#0x32 ; 800c SJMP 0xDF6C
13:DF60  90d14a MOV DPTR,#0xD14A ; e0 ; ff ; 12fbd6 ; 900001 ; ef MOV A,R7
13:DF6C  123823 LCALL 0x3823          ; writes the reply field
```

In mode 9 the DDC/OSD getter returns the constant `0x32` (50) instead of `D14A`. This is the only
`D121 == 9` site; mode 9 is *not* sRGB and the patch in §1.1 does not touch it.

---

## 6. Where the OD gate sits, and why DDC 0xE009 still works

**OD value is `D0F3` (`& 7`).** [V]

* setter `14:BB53`/`14:BB5B`: `MOV DPTR,#0xD0F3 ; LCALL 0x8474 ; ORL A,R7 ; MOVX @DPTR,A ;
  LCALL 0x31FD ; LCALL 0x8402 ; LJMP 0x2FCF` — **no `D121`/`D0F1` test anywhere in it**
  (disassembly at §8 cmd 9). This is exactly why `DDC 0xE009` succeeds while the row is greyed.
* getter `14:BA24` reads `D120` and adds `−6`/`+1` for `D120` 6/7, i.e. the reported OD value is
  remapped for two picture modes. [V]
* display path `03:8218  MOV DPTR,#0xD0F3 ; MOVX A ; ANL A,#7 ; LCALL 0x6FB3` — this is the row that
  prints the OD value; the page builder that contains it (`03:81xx`) also calls
  `03:81D0  7f 07  12 9c da` (item **0x07**). So item 0x07 is on the same page as the OD value. [V]

**Not proven:** the item id of the OD row itself. No predicate handler reads `D0F3`, so the row's
grey state is decided by one of the `D121`/`D0F1` helpers in §4 called from the row's own code — i.e.
type (a) "menu greying only", never type (b) or (c), for OD. Which of the 14 sRGB-gated ids it is
cannot be settled without the label table (§6.2).

### 6.1 Why the documented behaviour matches the code

* OSD greys OD → the row's enable function returns 1 because `D121==5` (or `D0F1==4`).
* DDC `0xE009` still works → `14:BB53` has no such test, and the DDC Set path never calls `14:A4FF`.
* Therefore OD's lock in sRGB is **(a) menu/OSD greying only**, not (b) or (c). [V for the code
  property; the classification follows from it]

### 6.2 OSD text is not in the image  [V]

`grep`-equivalent scans: `sRGB`, `Srgb`, `SRGB`, `Standard`, `Movie`, `Game` → **0 hits**;
UTF-16LE `s\x00R\x00G\x00B\x00` → **0 hits**. The 2809 printable runs ≥5 bytes are instruction bytes,
font glyph bitmaps (bank 0x13 rows like `5IFOG`, `#CMJF;S/ILN`) and EDID text (`RTK QHD HDR` at
`0x55ee4`). Banks `0x15`–`0x1A` are entirely `0xFF` (unused). The item labels are external to this
image, so ids cannot be named from it.

Page-builder cross-references that *are* available (each is `MOV R7,#id ; LCALL 0x9CDA`):
`03:81D0→07`, `03:8CA3→0D`, `03:9352→3A`, `03:942B→07`, `03:A746→01`, `03:A76E→03`,
`03:ACB2→1F`, `03:ADCC→20`, `03:AE32→62`, `03:AE5F→65`, `03:AF60→65`, `03:AFE8→1F`,
`03:B102→20`, `03:B499→01`, `03:B4C4→03`, `03:B766→65`, `03:C1A6→3A`, `03:C1E0→3A`,
`03:C553→65`, `03:C58C→62`, and the picture-mode apply block `03:D2B9…03:D2F3 → 08, 0B, 0C, 07`.

---

## 7. DDC/CI plumbing (what *was* found)

### 7.1 Reply side  [V]

`01:E5F7` is the only caller of the reply dispatcher `01:DBFD`:

```
01:E5EC  90c9e7 MOV DPTR,#0xC9E7 ; e0 MOVX A ; fe MOV R6,A ; a3 ; e0 ; ff MOV R7,A ; a3 ; e0 ; fd MOV R5,A
01:E5F7  12dbfd LCALL 0xDBFD
```

* `0xC9E7:C9E8` = 16-bit message key, `0xC9E9` = field index. `01:DBFD` stores them at
  `0xCA11:0xCA12` / `0xCA13`, zeroes the 3-byte reply buffer at `0xCA14`, then calls the 4-byte-entry
  scanner `03:3DD2` (`[target_hi][target_lo][key_hi][key_lo]`, `00 00 tt tt` = default).
* Table at `01:DC19`: key `0x0181`→`0xDCD5`, `0x0182`→`0xDCE6`, `0x0183`→`0xDD09`, `0x0184`→`0xDD16`,
  `0x0185`→`0xDD65`, `0x0186`→`0xDD3D`, `0x0187`→`0xDD84`, … up to `0x01A8`→`0xE4F0`; default
  `0xE4FF`. These are internal message ids, not VCP codes.
* `0xDD84`+ is the per-VCP descriptor table (plain `CJNE R7,#code` chain) and the `0xE4FF`–`0xE5B6`
  stubs each do `MOV R5,0xCA13 ; MOV R7,#<vcp> ; LCALL 0x3581` (trampoline `0x3581` →
  `MOV DPTR,#0xEB59 ; LJMP 0x0BD4` = bank 3).
* `03:EB59` is the Get-VCP value core: a 3-byte table at `03:EB5F` keyed by VCP code →
  handler that returns `table[field]`:
  `03`→`0xEB84`(tbl `0x571F`), `05`→`0xEBC4`(`0x5730`), `08`→`0xEBCC`(const `0x7F`), `0C`→`0xEB8C`
  (`0x5742`), `0D`→`0xEB94`(`0x5753`), `0E`→`0xEB9C`(`0x5758`), `0F`→`0xEBA4`(`0x575C`),
  `10`→`0xEBAC`(`0x573D`), `11`→`0xEBB4`(`0x5764`), `12`→`0xEBBC`(`0x575E`), `14`→`0xEBD0`
  (`0x574D`), default `0xEBD6`.

### 7.2 Vendor framing  [V] (from `tools/gbmonctl/main.go`)

`preamble {0x51, 0x81+len(msg), 0x03}` then the payload; 2-byte codes (0xE003, 0xE009 …) carry two
code bytes, so the length byte is `0x85`. `0xE003` is the colour-mode/preset code (tool accepts 0–3:
cool/normal/warm/user), `0xE009` is OD, `0xE00B` LBL, `0xE004/05/06` R/G/B, `0x10` brightness,
`0x12` contrast, `0x87` sharpness, `0x62` volume, `0xE022` refresh, `0xE069` KVM.

### 7.3 Set-VCP entry point — not found

Searches run and their results:

* reply dispatcher xref: `LCALL 0xDBFD` → exactly **1** hit (`01:E5F7`), i.e. nothing else calls it.
* `MOV DPTR,#0xC9E7` → 112 hits, `#0xC9E9` → 131, `#0xC9EC` → 141: all are *getters* reading the
  request fields; none is a setter that consumes `value_hi/value_lo` from the `0x03` payload.
* `#0xE003`-style immediate compares do not exist as data pointers; `CJNE A,#0xE0` returns 272 hits
  that are all unrelated register compares.
* `0x3581`/`0x3587` trampolines (the Get path) have **no** sibling trampoline feeding a writer.
* Conclusion [V]: the Set-VCP handler is **not identified**. It is not reachable from `0xDBFD`, and
  the writers that do exist (`14:BB53` for OD, `14:7B77` for `D121`) are called from the OSD/apply
  side, not from a parsed-DDC buffer.

So: the picture-mode variable is `D121` and the sRGB value is 5 (§1) — that part of the brief *is*
answered; the `0xE003` handler that would prove which incoming value maps to 5 was **not found**.

### 7.4 Colour-temp variable `D366` — a separate, *not* sRGB, axis  [V/H]

`03:6933 = MOV DPTR,#0xD365 ; CLR A ; MOVX @DPTR,A ; INC DPTR ; RET`, so every
`LCALL 0x6933 ; MOV A,#n ; MOVX @DPTR,A` writes **`D366`**. The mode-apply switch at `03:D2F8` writes
`D366` = 1, 4, 5, 6, 7, 8, 9 for `R7` = 1…9. The linsn/Realtek SDK defines
`_CT_SRGB = 4` in the colour-temperature enum (`RTD2014Osd/Header/RTD2014Include.h`), so `D366==4`
is the SDK's "sRGB colour preset". [H]: whether `D366` is what `0xE003` writes was not traced — do
not rely on it. `D121` (mode 5) and `D366` (preset 4) are different axes; the *menu* locks in this
firmware key on `D121` only (§1 scan).

---

## 8. Commands the conclusions depend on (verbatim, with exit code)

`F11=~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin`
`F10=~/Projects/m28u-smartod/firmware/M28U_F10_stock_from_gzf.bin`
(workdir `~/Projects/m28u-srgb`; `tools/dis8051.py IMAGE BANK START COUNT`, COUNT decimal)

1. ```cd ~/Projects/m28u-srgb && sha256sum ~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin```
   exit 0 → `1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0`
2. ```python3 -I tools/dis8051.py $F11 3 9D57 60``` exit 0 — item 0x28 chain (§3)
3. ```python3 -I tools/dis8051.py $F11 3 9D86 60``` exit 0 — item 0x07 chain
4. ```python3 -I tools/dis8051.py $F11 3 9E13 60```, ```… 3 9E49 40```, ```… 3 9E70 40```,
   ```… 3 9EC7 40```, ```… 3 9F05 34```, ```… 3 9EBB 20``` exit 0 — full predicate set
5. ```python3 -I tools/dis8051.py $F11 3 9CC0 60``` exit 0 — `03:9CDA` dispatcher + table start
6. D121==5 scan (produced §1.1):
   ```
   python3 -I - <<'EOF'
   img=open("…/M28U_F11_stock.bin",'rb').read()
   hits=[]
   for b in range(0,0x15):
       d=img[b*0x10000:(b+1)*0x10000]
       for i in range(len(d)-8):
           if d[i]==0x90 and d[i+1]==0xD1 and d[i+2]==0x21:
               j=i+3
               if d[j]==0xE0: j+=1
               if d[j] in (0xB4,0x64) and d[j+1]==0x05:
                   hits.append((b,i,d[j]))
   print(len(hits))
   EOF
   ```
   exit 0 → `9` (9 sites with `#5`)
 6b. same scan with `M28U_F10_stock_from_gzf.bin`, exit 0 →
   `03:6D3D 64 05`, `03:9D5D B4 05`, `03:9E04 B4 05`, `03:9E3D B4 05`, `09:FC82 B4 09`,
   `13:FA13 B4 05`, `14:7A0B B4 05`, `14:A262 B4 05`, `14:A286 B4 05`, `14:A29B B4 05`
   (opcode addresses; operand byte = +1). Same 9 `#5` sites, relocated.
7. ```python3 -I tools/addrmap.py $F10 $F11 03:9D71 03:9D86 03:9DBC 03:9DD0 03:9DED 03:9E00 03:9E13 03:9E49 03:9E70 03:9EC7 03:9F05 03:9F2C 03:9F49 03:9EBB 03:9F54 03:9F64 03:6D51 14:7B9F 14:A4CE 13:FA4C```
   exit **1** (`not-found` for `03:9CDA`, `03:9F3E`, `03:9F5C`). Output is *F10 → F11*, so reverse it
   for the F10 addresses used above: `03:6D51→03:6D69` means **F11 = F10 + 0x18** for the bank-3
   block (hence F10 = F11 − 0x18); likewise `14:A4CE→14:A73E` (+0x270), `13:FA4C→13:FA89` (+0x3D),
   `14:7B9F→14:7D37` (+0x198), `14:BA24→14:BC34`, `14:7B77→14:7D0F`, `03:D2F8→03:D313`.
   `14:BB53` → `not-found` (F10's OD setter is `14:B94B`, established in `notes/RE_T2.md`, not by this
   signature match).
8. ```python3 -I tools/dis8051.py $F11 20 A470 192``` exit 0 — `14:A4BB/A4CE/A4F2/A4FF/A507` helpers,
   `14:A514` colour-temp switch
9. ```python3 -I tools/dis8051.py $F11 20 BB4B 40``` / ```… 20 7B8F 40``` / ```… 20 BA24 40``` exit 0 —
   OD setter / the `D0E9.0` force / OD getter
10. ```python3 -I tools/dis8051.py $F11 3 81C0 60``` exit 0 — OD value row (`D0F3 & 7` → `0x6FB3`)
    plus `7f 07 12 9c da`
11. ```python3 -I tools/dis8051.py $F11 1 DB80 224``` exit 0 — reply dispatcher + `01:DC19` table
12. ```python3 -I tools/dis8051.py $F11 1 E5C0 128``` exit 0 — `01:E5F7`, reply assembly
13. ```python3 -I tools/dis8051.py $F11 3 EB59 110``` exit 0 — Get-VCP core dispatch
14. ```python3 -I tools/dis8051.py $F11 3 D2F8 100``` exit 0 — mode-apply switch writing `D366`
15. ASCII/label absence scan:
    ```
    python3 -I - <<'EOF'
    import re
    img=open("…/M28U_F11_stock.bin",'rb').read()
    for p in [b'sRGB',b'Srgb',b'SRGB',b'Standard',b'Movie',b'Game',b's\x00R\x00G\x00B\x00']:
        print(p, len([m.start() for m in re.finditer(re.escape(p),img)]))
    EOF
    ```
    exit 0 → all `0` (only `HDR` matches, 9×, all EDID at `0x55ee4`+)
16. `MOV R7,#id ; LCALL 0x9CDA` page-builder scan (regex `\x7f(.)\x12\x9c\xda`) exit 0 → the 25 pairs
    in §6.2
17. `grep -n "0B9B\|0x0B9B\|stub\|bank-select\|0x0D17" notes/FINDINGS.md` exit 0 — trampoline scheme
    (`0x0B9B + 0x13·n`)
18. callers of the `14:A4BB` trampoline (produced §4):
    ```
    python3 -I - <<'EOF'
    img=open("…/M28U_F11_stock.bin",'rb').read()
    pat=b'\x12\x2c\x4b'
    for b in range(0,0x15):
        d=img[b*0x10000:(b+1)*0x10000]; i=0
        while True:
            i=d.find(pat,i)
            if i<0: break
            print("%02X:%04X"%(b,i)); i+=1
    EOF
    ```
    exit 0 → 11 hits `00:BE29 03:9E7A 0B:EA47 0B:F07C 0B:F0DD 0B:F148 0B:F220 0B:F41C 0B:F467
    0B:F6F4 0B:FE9E`; the trampoline itself is at common `00:2C4B` = `90 a4 bb 02 0d 17`
    (`MOV DPTR,#0xA4BB ; LJMP 0x0D17`).
19. callers of `0x6D51` (produced the safety note in §1.1):
    ```
    python3 -I - <<'EOF'
    img=open("…/M28U_F11_stock.bin",'rb').read()
    pat=b'\x12\x6d\x51'
    for b in range(0,0x15):
        d=img[b*0x10000:(b+1)*0x10000]; i=0
        while True:
            i=d.find(pat,i)
            if i<0: break
            print("%02X:%04X next=%s"%(b,i,d[i+3:i+9].hex(' '))); i+=1
    EOF
    ```
    exit 0 → 6 hits, all in bank 3: `9DB1 9DC5 9DF5 9E08 9EA4` (each followed by `60 03 02 9f 64`)
    and `9E70` (followed by `60 0e 90 d1 05 e0`, reloads `A`).
20. pointer counts quoted in §1 and §2 (`MOV DPTR,#D121` = 52, `MOV DPTR,#D0F1` = 70,
    `#D0F1` immediately `MOVX A` then `XRL/CJNE #4` = 7):
    ```
    python3 -I - <<'EOF'
    img=open("…/M28U_F11_stock.bin",'rb').read()
    def count(pat):
        n=0
        for b in range(0,0x15):
            d=img[b*0x10000:(b+1)*0x10000]; i=0
            while True:
                i=d.find(pat,i)
                if i<0: break
                n+=1; i+=1
        return n
    print(count(b'\x90\xd1\x21'), count(b'\x90\xd0\xf1'),
          count(b'\x90\xd0\xf1\xe0\x64\x04')+count(b'\x90\xd0\xf1\xe0\xb4\x04'))
    EOF
    ```
    exit 0 → `52 70 7`
22. predicate-table parse (produced §2's key list and §3's id→handler assignments):
    ```
    python3 -I - <<'EOF'
    img=open("…/M28U_F11_stock.bin",'rb').read()
    b=img[3*0x10000:4*0x10000]
    o=0x9CF6
    while True:
        hi,lo,key=b[o],b[o+1],b[o+2]
        if hi==0 and lo==0:
            print("%04X: default %02X%02X"%(o,b[o+2],b[o+3])); break
        print("%04X: key %02X -> %02X%02X"%(o,key,hi,lo)); o+=3
    EOF
    ```
    exit 0 → 31 entries, last `9D50: key 7D -> 9F49`, terminator `9D53: default 9F64`. This is the
    authoritative key list; an earlier hand-built version of this table was off by one key from 0x28
    on, which is why §3's ids were re-derived from this parse.

**Commands that failed** (kept for honesty, none support a conclusion): two shell loops where zsh
did not word-split `$r` (`invalid literal for int() with base 0: '3 9E49 40'`, exit 1) and one where
the disassembler's decimal COUNT got `E0`/`C0` (`ValueError … 'E0'`, exit 1); all were re-run
correctly (items 2–4, 8–9 above).

---

## 9. Answer to the three lock classes

* **(a) menu/OSD greying:** the whole of §2–§3. **14** item ids are gated on `D121==5` (11 through the
  shared `0x6D51` helper, 3 by direct compare); the rest on
  `D143`/`D120`/`D11E`/`D0E9`/`D12E`/helper returns. sRGB-gated ids:
  **0x07, 0x08, 0x09, 0x0A, 0x0C, 0x10, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2B, 0x2C** (0x2A is
  the inverse: enabled only in modes 6–7).
* **(b) DDC refusal:** found **only** as a code property of the shared helpers (§4) — no per-VCP
  gate was located, and OD proves the pattern of *(a) only, DDC still accepted*: the OD setter
  `14:BB53` contains no sRGB test. The Set-VCP parser itself is not found (§7.3), so a per-setting
  DDC refusal cannot be asserted for any other row.
* **(c) forced/overridden while sRGB:** two forced writes, both from the 9-site scan — `D0E9.0`
  cleared on every apply (`14:7BA6`, §5.1) and a forced zero via `0x30DD` (`13:FA53`, §5.2). OD is
  **not** forced. Additionally one non-sRGB report override exists in mode 9 (`13:DF56`, §5.3).

### 9.1 Summary in the requested shape

| setting | lock site F11 bank:addr | lock type | patch idea | side effect |
|---|---|---|---|---|
| all 14 sRGB-greyed menu rows (ids 0x07 0x08 0x09 0x0A 0x0C 0x10 0x23 0x24 0x25 0x26 0x27 0x28 0x2B 0x2C) | `03:6D51` (11 ids) and `03:9D75` / `03:9E1C` / `03:9E55` (3 ids) | (a) menu/OSD greying | §1.1 sites 1–4: imm `0x05` → `0xFF` | those rows become selectable in sRGB (and nothing else changes) |
| any value **apply** while sRGB is active (all 11 callers of `14:A4BB`) | `14:A4CE` / `14:A4F2` / `14:A4FF` | (a-variant) set refused by the same `D121==5` predicate, no DDC involvement proven | §1.1 sites 7–9: imm → `0xFF` | values apply; the `D0F1==4` (other locked mode) refusal stays |
| OD (value `D0F3`, row printed on the `03:81xx` page next to item 0x07) | row gate via the `14:A4BB` family; setter `14:BB53` | **(a) greying only — DDC 0xE009 works because `14:BB53` has no sRGB test** | none needed for DDC; the row unlocks only if its own grey test is the §4 helper (not proven which of the 14 ids it is) | OSD row stays grey in sRGB unless patched; DDC unaffected either way |
| `D0E9` bit 0 (input to ids 0x22/0x2B/0x2C) | `14:7BA3` | (c) firmware forces `D0E9.0 = 0` on every apply | §1.1 site 6: imm → `0xFF` | no clear in sRGB; `D0F1==4` clear still happens (separate `JZ` at `14:7B9D`) |
| value pushed via `0x30DD` in the `0x13` bank | `13:FA50` | (c) firmware forces `R6=R7=0` | §1.1 site 5: imm → `0xFF` | that forced zero no longer happens in sRGB |
| DDC/CI Set-VCP for any of the above (0xE003 colour mode, 0x10/0x12/0x87 …) | **not found** (§7.3) | unknown — OD is the only code-proven case, and it is (a) | none proposed | — |

## 10. Cheapest end-to-end patch to test

1. Write `0xFF` to the nine operand bytes in §1.1 (`…6D56, …9D76, …9E1D, …9E56, …FA51, …7BA4,
   …A4D3, …A4F7, …A50C`).
2. Flash, enter sRGB, open the picture menu: every row that was greyed by the `D121==5` test should
   now be selectable.
3. If a row is still grey, it is gated by `D143`/`D120`/`D11E`/`D0E9`/`0x2BC1`/`0x2D2F` — say which
   row and re-check its chain in §3 (every handler is 8–54 bytes, listed with its site).
4. OD should need no patch at all for DDC (`0xE009` already works); if its *row* is still grey after
   step 1, that row is gated by the `D0F1==4` half (the `64 04` compares at `14:7B9B`, `14:A4CA`,
   `14:A503`), not by sRGB.
