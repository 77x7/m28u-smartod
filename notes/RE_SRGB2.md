# RE_SRGB2 — Super Resolution / Display Mode in sRGB: ids, grey conditions, minimal patch

**Not answered by this note (stated up front):**

1. The human meaning of `D143` (it is a 3-value enum tested as `==0` / `==1` / `==2`) — **[H]**.
   It is set only from the top-level menu title string code, so "which submenu is open" is the best
   reading, not a proven one.
2. The human meaning of each `D6DB` bit 0/1/2 and each `D6D0` bit 0–5 — **[H]**. The *expression*
   `carry(04:E019)` uses is fully verified; only the names of its inputs are open.
3. Why **Display Mode** is greyed while sRGB is active: the firmware's own predicate for item `0x0B`
   contains **no** sRGB term (§4.2). Either one of the two open [H] flags is true in sRGB, or the row
   is greyed by a path not in this image. The patch in §6 un-greys it regardless.
4. The label lookup routine *is* located — `01:E4E2` reads the 16-bit text id from `CA11:CA12`, sets
   `DPTR = 0xD7B5`, `B = 3`, `LCALL 0x3D17`, then `A = R6 * 3 ; ADD A,DPH` and `LCALL 0xFB3A` — but
   what `0x3D17` does to `DPTR` was not decoded, so the table format is established from the raw bytes
   plus the decoded text, not from that routine (§2.1).
5. The registration site for the picture page's row **select** actions was not traced. The rows'
   grey flags are verified (§4); that a row becomes selectable once its grey flag reads 0 is the OSD
   engine's contract, not something proven here (§2.2, `[H]`).

Everything else is `[V]` with a bank:address.

---

## 0. Inputs, integrity, and scope

Read-only static analysis. No `/dev/i2c-*`, no `/dev/hidraw*`, no hardware access of any kind.

| file | sha256 |
|---|---|
| `~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin` | `1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0` |
| `~/Projects/m28u-smartod/build/M28U_F11_custom_v3.bin` | `56a7d611fb579f4a08e6a3c50880dc8c9e7758d856a30aac49a5262c83dd0ac4` |

The flashed `custom_v3` differs from stock in 2767 bytes, confined to four banks: `00` (38 bytes,
patcher stubs), `03` (4 bytes), `05` (77 bytes), `14` (2648 bytes, Smart-OD curve + trampolines).
**All four bank-`03` bytes are the documented sRGB operand edits** (`03:6D56`, `03:9D76`,
`03:9E1D`, `03:9E56`, each `05`→`FF`). Every one of those four is a `D121 == 5` immediate, as are
`14:A4D3`, `14:A4F7`, `14:A50C`. **None of them touches a `D0F1 == 4` compare** — that is why the v3
build still greys both rows (§5).

Address notation `bank:addr`, bank in hex. `14:xxxx` means the 64 KiB bank selected by the trampoline
stub at `0x0B9B + 0x13*n` (see `notes/FINDINGS.md`).

---

## 1. Corrections to `notes/RE_SRGB.md`

### 1.1 §5.2 is wrong about `0x30DD`

`notes/RE_SRGB.md` §5.2 says the sRGB branch "calls `0x30DD` with `R6=R7=0` and returns early — a
forced write of 0 into whatever `0x30DD` addresses".

`0x30DD` is not a generic writer. **[V]**

```
03:30DD  907af9   MOV DPTR,#0x7AF9
03:30E0  020d17   LJMP 0x0D17            ; bank 0x14 entry point 0x7AF9
```

`14:7AF9` is the **picture-mode apply** routine: it clears `C9C2` bit 4, calls `0x2BC1`, then at
`14:7B49`–`14:7B8F` re-reads `C9C2`, and at `14:7B77` writes the mode index:

```
14:7B77  90d121   MOV DPTR,#0xD121
14:7B7A  ed       MOV A,R5
14:7B7B  f0       MOVX @DPTR,A            ; D121 = mode index
14:7B7C  12bf9d   LCALL 0xBF9D
14:7B7F  90d121   MOV DPTR,#0xD121 ; e0 ; ff
14:7B84  12bb3a   LCALL 0xBB3A
14:7B87  90d105   MOV DPTR,#0xD105 ; e0 ; ff
14:7B8C  12bf31   LCALL 0xBF31
14:7B8F  90d121   MOV DPTR,#0xD121 ; e0 ; ff
14:7B94  12bc3b   LCALL 0xBC3B
14:7B97  90d0f1   MOV DPTR,#0xD0F1 ; e0 ; 6404 XRL A,#0x04 ; 6007 JZ 0x7BA6
14:7B9F  90d121   MOV DPTR,#0xD121 ; e0 ; b40507 CJNE A,#0x05,0x7BAD
14:7BA6  90d0e9   MOV DPTR,#0xD0E9 ; e0 ; 54fe ANL A,#0xFE ; f0
14:7BAD  12848a   LCALL 0x848A
```

So `13:FA4C`–`13:FA59` is **"if the current picture mode is 5 (sRGB), re-apply picture mode 0
(Standard)"**, i.e. an OSD-mode-reset, not a forced-zero of a setting value. The address and the
`05` operand in §5.2 are correct; only the interpretation of `0x30DD` was wrong.

Corrected bytes **[V]**:

```
13:FA49  122dc5   LCALL 0x2DC5
13:FA4C  90d121   MOV DPTR,#0xD121
13:FA4F  e0       MOVX A,@DPTR
13:FA50  b40506   CJNE A,#0x05,0xFA59       ; operand 05 at 13:FA52
13:FA53  e4       CLR A
13:FA54  ff       MOV R7,A
13:FA55  fe       MOV R6,A
13:FA56  1230dd   LCALL 0x30DD               ; apply picture mode 0
13:FA59  0230e3   LJMP 0x30E3
```

### 1.2 §6.2 is wrong: the OSD text **is** in the image

`notes/RE_SRGB.md` §6.2 claims "the item labels are external to this image, so ids cannot be named
from it", based on ASCII scans returning 0 hits.

The labels are stored in a **1-byte-per-glyph font**, not ASCII. The encoding is
`0x20–0x39 → 'A'–'Z'` (`+0x21`), `0x3B–0x54 → 'a'–'z'` (`+0x26`), `0x0A–0x13 → '0'–'9'` (`+0x26`),
`0x02 → space`, `0xFF` = terminator. Verified by decoding a block of bank 1 that contains
`Standard`, `AORUS`, `FPS`, `RTS6RPG` (`6` = `/`), `Movie`, `Reader`, `sRGB`, `Custom 8`,
`Custom 9`, … at `01:5ABB`–`01:5E40`. **[V]**

The text-id table is at **`01:D7B6`**, 3-byte entries `[hi][lo][FF]`, indexed by the text id that the
row draw code passes in `A`. **[V]**

```
01:D7B6 + 3*0x43 = 77 4b ff   -> 01:774B   "Display Mode"
01:D7B6 + 3*0xAC = a5 34 ff   -> 01:A534   "Super Resolution"
```

The lookup routine is `01:E4E2`: it reads the 16-bit text id from `CA11:CA12`, sets `DPTR = 0xD7B5`
and `B = 3`, calls `0x3D17`, then does `A = R6 * 3 ; ADD A,DPH` before `LCALL 0xFB3A` — i.e. a
3-byte stride, which is the `[hi][lo][FF]` layout above. `01:D7B5` itself is `FF`; id `0x00` starts
at `01:D7B6 = 57 17 FF` → `01:5717`. **[V]** for the bytes and the stride.

---

## 2. Which OSD item is which row

### 2.1 Draw sites

The page-3 row block that contains the two rows of interest is `03:920F`–`03:92CE`. Each row is
`MOV R7,#<id> ; LCALL <enabled?>` then a `JNZ` to the normal-text arm. **[V]**

```
03:9243  7f10  MOV R7,#0x10 ; 129437 LCALL 0x9437 ; 700a JNZ 0x9254 ; ... 740c MOV A,#0x0C
03:925F  7f08  MOV R7,#0x08 ; 129437 LCALL 0x9437 ; 700a JNZ 0x9270 ; ... 74ac MOV A,#0xAC
03:927B  7f0b  MOV R7,#0x0B ; 12944b LCALL 0x944B ; 700a JNZ 0x928C ; ... 7443 MOV A,#0x43
03:9296  7f0c  MOV R7,#0x0C ; 12944b LCALL 0x944B ; 700a JNZ 0x92A7 ; ... 7444 MOV A,#0x44
03:92B5  7f0d  MOV R7,#0x0D ; 129469 LCALL 0x9469 ; 700a JNZ 0x92C6 ; ... 7446 MOV A,#0x46
```

* `A = 0xAC` → text id `0xAC` → `01:A534` = **"Super Resolution"** ⇒ **item id `0x08`**. **[V]**
* `A = 0x43` → text id `0x43` → `01:774B` = **"Display Mode"** ⇒ **item id `0x0B`**. **[V]**
* Neighbours on the same page, for orientation: `0x10` (text `0x0C`), `0x0C` (text `0x44` =
  "Overdrive", `01:77F6`), `0x0D` (text `0x46`, an AMD FreeSync variant).

### 2.2 The "enabled?" helper

```
03:942B  7f07 129cda ef 6401 90c99f 22    ; sets R7=0x07 itself
03:9437  129cda ef 6401 90c99f 22         ; generic: caller sets R7
03:944B  129cda ef 6401 90c99f 22         ; byte-identical to 03:9437
03:9469  129cda ef 6401 90c99f 22         ; byte-identical to 03:9437
```

`03:9437`, `03:944B` and `03:9469` are the **same 8-byte helper** at three addresses: `LCALL 0x9CDA`
(the per-item predicate dispatcher), `A = R7 xor 1`, `DPTR = 0xC99F`, `RET`. Only `03:942B`
hardcodes an id (`MOV R7,#0x07`). So the id is always whatever the caller left in `R7`, and the
`JNZ`/`JZ` after the call selects the normal-text or grey-text arm. **[V]**

Polarity: handler returns `R7 = 1` = greyed, `R7 = 0` = enabled, shared tail
`03:9F64  7f 00 22` (`MOV R7,#0 ; RET`). **[V]**

Row-registration helpers (these add a row whose select action opens a sub-page — `0x32CF` → `01:E5BF`,
which stores `(R7=id, R5, R3)` into `C9E3..C9E5`):

```
03:9441  e4 fb 7d19 7f08 1232cf 22    ; id 0x08, page 0x19
03:9455  e4 fb 7d19 7f0a 1232cf 22    ; id 0x0A, page 0x19
03:945F  e4 fb 7d19 7f0c 1232cf 22    ; id 0x0C, page 0x19
03:AA27  e4 fb 7d13 7f08 1232cf 22    ; id 0x08, page 0x13
03:AA1D  e4 fb 7d13 7f0b 1232cf 22    ; id 0x0B, page 0x13
```

**[V]** for the code; the picture-page rows' own registration site was not traced, so "the row opens
its editor once un-greyed" is **[H]** — the *selection* flag is what §4 computes, and un-greying is
the only change this note makes to it.

### 2.3 Scope: an id is only unique within a page

`01:E5BF` keeps the full row key as `(id, page, sub)` = `C9E3, C9E4, C9E5`, but the predicate
dispatcher `03:9CDA` stores only the **id** in `C9E1` before dispatching. So `03:9CF6` is keyed by
id alone, and the same numeric id can mean different rows on different pages — for example page
`0x13` builds rows `0x05`, `0x08`, `0x0B`, `0x0E` with labels `0x30` "Gaming Timer", `0x31`
"Gaming Counter", `0x32` "Refresh Rate", `0x35` "Info Location" (`03:A8B7`–`03:A8EA`). **[V]**

That does not create a collision for this patch, but the predicates do have more than one reader:

* `0x08` (`03:9E70`) is read by `03:9261` (the Super Resolution row), by `03:D2BB` (the quick-access
  selector, see below), and by `14:73A6`, which discards `A` immediately (`LCALL 0x9437` then
  `MOV 0x31,#0x2E`). **[V]**
* `0x0B` (`03:9E86`) is read by `03:927D` (the Display Mode row) and by `03:D2C5` (the same
  quick-access selector). **[V]**

`03:D2A5`–`03:D2F3` picks which entry the quick/function-key menu offers and stores the choice in
`D374`; it reads both predicates:

```
03:D2B9  7f08       MOV R7,#0x08
03:D2BB  129cda     LCALL 0x9CDA
03:D2BE  ef         MOV A,R7
03:D2BF  6401       XRL A,#0x01
03:D2C1  7028       JNZ 0xD2EB            ; A=1 -> 0x08 enabled -> D374 = 2
03:D2C3  7f0b       MOV R7,#0x0B
03:D2C5  129cda     LCALL 0x9CDA
03:D2C8  bf0117     CJNE R7,#0x01,0xD2E2  ; 0x0B enabled -> D374 = 3
03:D2CB  7f0c       MOV R7,#0x0C
03:D2CD  129cda     LCALL 0x9CDA
03:D2D3  bf0106     CJNE R7,#0x01,0xD2DC  ; 0x0C enabled -> D374 = 4, else 5
```

So the quick entry is `2` when Super Resolution is selectable, else `3` when Display Mode is, else
`4`/`5` depending on `0x0C`. In sRGB (`0x08` greyed by `D0F1 == 4`, `0x0C` greyed by `D121 == 5`)
it is `4` or `5`; with P1 it becomes `2`.




---

## 3. The predicate dispatcher and the table we patch

```
03:9CDA  90c9e1  MOV DPTR,#0xC9E1
03:9CDD  ef      MOV A,R7
03:9CDE  f0      MOVX @DPTR,A            ; C9E1 = item id
03:9CE3  126b2e  LCALL 0x6B2E
03:9CEC  122d47  LCALL 0x2D47
03:9CEF  90c9e1  MOV DPTR,#0xC9E1
03:9CF2  e0      MOVX A,@DPTR
03:9CF3  123dac  LCALL 0x3DAC           ; keyed dispatch, table at 0x9CF6
```

`03:3DAC` scans 3-byte entries `[tgt_hi][tgt_lo][key]`; on a key match it does
`MOVC A,@A+DPTR` (A=0) → `R0`, `MOVC` (A=1) → `DPL`, `DPH = R0`, `CLR A`, `JMP @A+DPTR`, i.e. it
jumps to `tgt_hi:tgt_lo`. A `00 00 <hi> <lo>` entry is the default. **[V]**

Table start `03:9CF6`, 31 entries, default entry `03:9D53  00 00 9F 64` (target `03:9F64`). **[V]**

```
03:9CF6  9D86 07 | 9E70 08 | 9E70 09 | 9E00 0A | 9E86 0B | 9DBC 0C | 9EAF 0D
03:9D0B  9E9C 10 | 9DD0 22 | 9DED 23 | 9E70 24 | 9E70 25 | 9E70 26 | 9E70 27
03:9D20  9D57 28 | 9EC7 2A | 9E49 2B | 9E13 2C | 9EE5 2E | 9EF5 32 | 9EF5 33
03:9D35  9F05 39 | 9F21 3A | 9F2C 58 | 9F5C 62 | 9F5C 65 | 9EBB 74 | 9F54 7A
03:9D4A  9F35 7B | 9F3E 7C | 9F49 7D
03:9D53  0000 9F64   (default)
```

Note `03:9E70` is shared by `0x08/09/24/25/26/27` and `03:9E86` serves `0x0B` alone — so re-pointing
the `0x08` entry leaves Sharpness/Gamma/Colour-Temperature/Dynamic-Contrast/Colour-Vibrance untouched.

---

## 4. Full grey condition for each row

### 4.1 Super Resolution — item `0x08`, guard `03:9E70`  [V]

```
03:9E70  126d51   LCALL 0x6D51           ; returns Z iff D121 == 5
03:9E73  600e     JZ 0x9E83              -> grey
03:9E75  90d105   MOV DPTR,#0xD105
03:9E78  e0       MOVX A,@DPTR            ; A = D105 (current Super-Resolution value)
03:9E79  ff       MOV R7,A
03:9E7A  122c4b   LCALL 0x2C4B           ; -> bank 0x14 routine 0xA4BB
03:9E7D  ef       MOV A,R7
03:9E7E  7003     JNZ 0x9E83              -> grey  (A4BB returned "locked")
03:9E80  029f64   LJMP 0x9F64             ; enabled
03:9E83  7f01     MOV R7,#0x01
03:9E85  22       RET                     ; greyed
```

`0x6D51` = `03:6D51  90d121 e0 6405 22` → `A = D121 xor 5`, Z iff `D121 == 5`. **[V]**

`0x2C4B` = `00:2C4B  90a4bb 020d17` → `14:A4BB`. Body (`[V]`, byte-exact):

```
14:A4BB  90ca07  DPTR=CA07 ; ef ; f0              ; CA07 = candidate value
14:A4C0  12266f  LCALL 0x266F                      ; R7 = class(candidate)
14:A4C3  bf0315  CJNE R7,#3,0xA4DB
14:A4C6  90d0f1  DPTR=D0F1 ; e0 ; 6404 XRL A,#4 ; 6007 JZ 0xA4D5
14:A4CE  90d121  DPTR=D121 ; e0 ; b40503 CJNE A,#5,0xA4D8
14:A4D5  7f01 22  R7=1 ; RET                        ; locked
14:A4D8  7f00 22  R7=0 ; RET

14:A4DB  90ca07  DPTR=CA07 ; e0 ; 6499 XRL A,#0x99 ; 701c JNZ 0xA4FF
14:A4E3  90d121  DPTR=D121 ; e0 ; ff ; 7d26 R5=0x26 ; 12926c LCALL 0x926C
14:A4ED  ef ; 6404 XRL A,#4 ; 6007 JZ 0xA4F9
14:A4F2  90d121  DPTR=D121 ; e0 ; b40503 CJNE A,#5,0xA4FC
14:A4F9  7f01 22  locked
14:A4FC  7f00 22  allowed

14:A4FF  90d0f1  DPTR=D0F1 ; e0 ; 6404 XRL A,#4 ; 6007 JZ 0xA50E
14:A507  90d121  DPTR=D121 ; e0 ; b40503 CJNE A,#5,0xA511
14:A50E  7f01 22  locked
14:A511  7f00 22  allowed
```

All three branches reduce to **locked ⟺ `D0F1 == 4` OR `D121 == 5`** (the `CA07 == 0x99` branch
substitutes `class == 4` for `D0F1 == 4`).

> **Super Resolution is greyed ⟺ `D121 == 5` OR `D0F1 == 4`.**  **[V]**

After the v3 edits (`D121 == 5` → never) the surviving term is **`D0F1 == 4`**.

### 4.2 Display Mode — item `0x0B`, guard `03:9E86`  [V]

```
03:9E86  122d41   LCALL 0x2D41           ; carry => unavailable
03:9E89  5003     JNC 0x9E8E
03:9E8B  7f01     MOV R7,#0x01
03:9E8D  22       RET                     ; greyed
03:9E8E  122d05   LCALL 0x2D05           ; R7 = 0x10 / 0x20 / 0x00
03:9E91  ef       MOV A,R7
03:9E92  6420     XRL A,#0x20
03:9E94  6003     JZ 0x9E99               ; == 0x20 -> greyed
03:9E96  029f64   LJMP 0x9F64             ; enabled
03:9E99  7f01     MOV R7,#0x01
03:9E9B  22       RET
```

`0x2D41` = `00:2D41  90e019 020be7` → bank 0x04 `E019`. **[V]**

```
04:E019  90d6db   DPTR=D6DB
04:E01C  e0       A=*D6DB
04:E01D  ff       R7=A
04:E01E  20e00d   JB ACC.0, 0xE02E       ; D6DB.0 -> carry
04:E021  c3       CLR C
04:E022  13       RRC A
04:E023  20e008   JB ACC.0, 0xE02E       ; D6DB.1 -> carry
04:E026  e0       A=*D6DB
04:E027  13 ; 13 ; 543f  A = (D6DB >> 2) & 0x3F
04:E02B  30e003   JNB ACC.0, 0xE031      ; D6DB.2
04:E02E  d3       SETB C
        ...                              ; then D6D0 bits 0-5 and 0C:F413 (0x117B)
```

`0C:F413` (`0x117B`) **[V]**:

```
0C:F413  e4 ff   A=0 ; R7=0
0C:F415  90d7ed  DPTR=D7ED ; e0 ; 13 ; 13 ; 543f  A=(D7ED>>2)&0x3F
0C:F41D  30e003  JNB ACC.0,+3
0C:F420  7408 ff  R7 = 0x08
0C:F423  90d7fe  DPTR=D7FE ; e0 ; 13 ; 13 ; 543f  A=(D7FE>>2)&0x3F
0C:F42B  30e004  JNB ACC.0,+4
0C:F42E  ef 4410 ff  R7 |= 0x10
0C:F432  ef ; 6003 JZ +3 ; d3 SETB C ; c3 CLR C
```

`0x2D05` = `03:2D05  90fd35 020c92` → bank 0x13 `FD35` **[V]**:

```
13:FD35  90d143   DPTR=D143 ; e0 ; ff
13:FD38  ...                             ; R7 = 0x10 if D143==1, 0x20 if D143==2, else 0
```

> **Display Mode is greyed ⟺ `carry(04:E019)` OR `D143 == 2`,** where `carry(04:E019)` = any of
> `D6DB.0`, `D6DB.1`, `D6DB.2`, `D6D0.0…D6D0.5`, or `0C:F413`'s two flags.  **[V]** for the
> expression, **[H]** for the meaning of each flag.

`D143` has only two immediate writers, both from the top-level menu title string code **[V]**:

```
03:A2B8 / 03:A2EA   D143 = 0 if title code == 0x3B ("Picture") 
                    D143 = 1 if title code == 0x3C ("Display", 01:72F5)
                    D143 = 2 if title code == 0x3D ("PIP6PBP")
```

**There is no `D0F1` / `D121` / sRGB term anywhere in item `0x0B`'s chain.** So the firmware does not
grey Display Mode by picture mode. If it is grey while sRGB is selected, one of the `[H]` flags
(`D143 == 2`, or a `D6DB`/`D6D0`/`D7ED`/`D7FE` bit) is set — most plausibly a PIP/PBP or HDR
interlock, which sRGB does not itself touch.

### 4.3 What sRGB *does* force, and why it is not Display Mode

`14:7B97`–`14:7BAC` clears `D0E9` bit 0 whenever `D0F1 == 4` or `D121 == 5` **[V]**. Bit 0 of
`D0E9` is **not** the aspect value: the Display-Mode writer `14:B5A3` stores its argument into
**bits 1–3** and preserves bit 0 via `ANL A,#0xF1` **[V]**:

```
14:B5A3  128452   LCALL 0x8452 ; 4003 JC 0xB5AB ; else R7=R6=0
14:B5AB  ef ; 5407 ANL A,#7 ; 25e0 ADD A,ACC ; ff
14:B5B1  90d0e9   DPTR=D0E9 ; e0 ; 54f1 ANL A,#0xF1 ; 4f ORL A,R7 ; 1283f0 LCALL 0x83F0
14:B5BB  122c33 / 122ccf / 128402
14:B5C4  022fcf   LJMP 0x2FCF
```

`D0E9.0` is read by the guards for items `0x22` (Brightness, `03:9DD8`), `0x2C` (`03:9E22`) and
`0x2B` (`03:9E5B`) — each is `90d0e9 e0 30e0 03 7f01 22`, i.e. `JB ACC.0` → return greyed — so it is
the "brightness locked" flag, the classic sRGB brightness clamp **[V for the reads, H for the name]**.
So the sRGB force is *brightness*, not Display Mode.

---

## 5. Why the v3 patch did not work

All seven v3 edits are `D121 == 5` immediates **[V]**:

| site | stock | v3 | instruction |
|---|---|---|---|
| `03:6D56` | `05` | `FF` | `03:6D51` `XRL A,#imm` (`D121`) |
| `03:9D76` | `05` | `FF` | `CJNE A,#imm` inside guard `03:9D57` |
| `03:9E1D` | `05` | `FF` | `CJNE A,#imm` inside guard `03:9E13` |
| `03:9E56` | `05` | `FF` | `CJNE A,#imm` inside guard `03:9E49` |
| `14:A4D3` | `05` | `FF` | `CJNE A,#imm` in `14:A4BB` branch 1 |
| `14:A4F7` | `05` | `FF` | `CJNE A,#imm` in `14:A4BB` branch 2 |
| `14:A50C` | `05` | `FF` | `CJNE A,#imm` in `14:A4BB` branch 3 |

Every `D0F1 == 4` compare next to them is untouched: `14:A4CA 64 04`, `14:A4EE 64 04`,
`14:A503 64 04`, `14:7B9B 64 04`, and `0B:EFA0 90d0f1 e0 6404 22`. So for item `0x08` the predicate
still returns "greyed" via its second half. Confirmed byte-for-byte on `custom_v3`:

```
pred 9CF9  stock 9e 70 08   v3 9e 70 08
pred 9D02  stock 9e 86 0b   v3 9e 86 0b
9E70       stock ... ef 70 03 02 9f 64 ...   v3 identical
9E86       stock ... ef 64 20 60 03 02 9f 64 ...   v3 identical
14:A4CB    stock 04         v3 04
14:A4EF    stock 04         v3 04
14:A504    stock 04         v3 04
```

### 5.1 Why `D0F1 == 4` and `D121 == 5` are the same preset (i.e. sRGB)

**[V]**

1. `D0F1` is a copy of the low byte of the 16-bit picture-mode cell `C9C2`: `14:96EF` writes
   `C9C2 = R6:R7` and compares `D0F1` against `R7` (the new low byte) at `14:96F7`.
2. The *only* place that writes `D0F1 = 4` is `08:C23F`, and it does so immediately after applying
   picture mode **5**: `08:C238  7f05 MOV R7,#5 ; 7e00 ; 1230dd LCALL 0x30DD ; 90d0f1 7404 f0`.
   So `D0F1 == 4` ⟺ mode index 5.
3. Mode 5 has its own stored brightness: `14:A2E1  ef ; b40508 CJNE A,#5,+8 ; 90d707` copies `D707`
   into `D0EC`, and the two `D0F1 == 4` sites `08:C262` and `0A:F012` read `D707` instead of `D0EC`.
   Same branch ⇒ same preset.
4. The OSD picture-mode name list says that preset is "sRGB": the row list at `03:5725` is
   `14 16 17 18 19 1A 1B 1C 1D 1E 1F`; `03:AD0E` computes `index = value - 0x14`; the jump table at
   `03:AD23` maps index 6 to `03:AD87`, which draws text id `0x14` = `01:5D19` = **"sRGB"**.
   List row 5 → `03:572A` = `0x1A` → index 6. **List row 5 is sRGB.**

Hence `D0F1 == 4` and `D121 == 5` both mean "picture mode 5 = sRGB". Patching only the `D121` half
leaves the identical `D0F1` half live — which is exactly the observed behaviour.

---

## 6. Minimal patch

Two independent parts. All edits are single/double byte, in place, no relocation, and apply
identically to stock F11 and to `custom_v3` (the target bytes are identical in both).

### P1 — make both rows selectable in **every** mode (4 bytes)

Re-point the two predicate-table entries at the shared "enabled" stub `03:9F64` (`7F 00 22` =
`MOV R7,#0 ; RET`). The dispatcher only ever jumps to `tgt_hi:tgt_lo`, so this is a pure data edit.

| bank:addr | stock | new | meaning |
|---|---|---|---|
| `03:9CF9` | `9E` | `9F` | item `0x08` target high byte |
| `03:9CFA` | `70` | `64` | item `0x08` target low byte → `03:9F64` |
| `03:9D02` | `9E` | `9F` | item `0x0B` target high byte |
| `03:9D03` | `86` | `64` | item `0x0B` target low byte → `03:9F64` |

Resulting table rows: `03:9CF9  9F 64 08` and `03:9D02  9F 64 0B`.

* Side effect 1: these two rows stop being greyed **for the non-sRGB reasons too** (for `0x0B`:
  PIP/PBP/HDR; for `0x08`: any `D0F1 == 4`/`D121 == 5` state). No other row is affected:
  `03:9E70`'s other five ids (`09`, `24`, `25`, `26`, `27`) keep their own entries.
* Side effect 2: the quick-access selector `03:D2A5` reads the same two predicates (§2.3), so in sRGB
  it now takes the "Super Resolution is selectable" branch: `D374` changes from `4`/`5` to `2`. That
  is consistent with the rows now being usable, but it is a visible change beyond the two rows
  themselves.
* Display Mode becomes fully functional with P1 alone: its writer `14:B5A3` has no picture-mode test.

### P2 — make the Super Resolution **value** accepted in sRGB (3 bytes)

The value gate `14:A4BB` refuses *any* candidate while `D0F1 == 4`. Neutralise its three
`XRL A,#0x04` immediates the same way the v3 patch neutralised the `D121` ones.

| bank:addr | stock | new | instruction |
|---|---|---|---|
| `14:A4CB` | `04` | `FF` | `14:A4CA  64 04  XRL A,#0x04` (branch 1) |
| `14:A4EF` | `04` | `FF` | `14:A4EE  64 04  XRL A,#0x04` (branch 2) |
| `14:A504` | `04` | `FF` | `14:A503  64 04  XRL A,#0x04` (branch 3) |

* Side effect: `14:A4BB` is the shared value gate — `0x2C4B` is called from exactly 11 places:
  `00:BE29`, `03:9E7A`, and nine in bank `0x0B` (`EA47`, `F07C`, `F0DD`, `F148`, `F220`, `F41C`,
  `F467`, `F6F4`, `FE9E`). With P2 those settings also stop being *value*-refused in sRGB. The rows
  themselves stay greyed unless P1 (or a per-row entry edit) is also applied.
* P1 + P2 is 7 bytes total and makes both rows selectable **and** functional.

### Patched bytes, verbatim

```
03:9CF6  9d86 07 | 9f64 08 | 9e70 09 | 9e00 0a | 9f64 0b | 9dbc 0c | 9eaf 0d
14:A4C6  90d0f1 e0 64FF 6007 90d121 e0 b4FF 03 7f01 22 7f00 22
14:A4DB  ... 12 926c ef 64FF 6007 90d121 e0 b4FF 03 7f01 22 ...
14:A4FF  90d0f1 e0 64FF 6007 90d121 e0 b4FF 03 7f01 22 7f00 22
```

(`tools/patch_srgb_rows.py` applies exactly these bytes and self-checks them.)

### Patches considered and rejected

| idea | why not |
|---|---|
| `03:9E73  60 0e` → `80 00` | falls into the `D105` → `0x2C4B` value gate, which still returns "locked"; and it only un-greys `0x08`, not `0x0B` |
| `03:9E94  60 03` → `80 00` | same for `0x0B`: falls into the `D143==2` arm |
| edit the shared guards `03:9E70` / `03:9E86` | `03:9E70` is shared with `0x09/0x24/0x25/0x26/0x27` (Sharpness, Gamma, Colour Temp, Dynamic Contrast, Colour Vibrance) — those must stay greyed in sRGB |
| patch `D0F1`/`D121` producers | far-reaching (they drive brightness redirection, `D0E9` clears, `13:FA53` mode reset) and would change the picture mode itself, not the menu |

---

## 7. Answers to the three questions asked

1. **Item ids.** On the picture page built at `03:920F`, Super Resolution = `0x08` and Display Mode =
   `0x0B` — proven by the text ids drawn beside each row (`0xAC`, `0x43`), not assumed (§2.1).
   Ids are page-scoped, so those numbers are only meaningful together with that page (§2.3). **[V]**
2. **Full grey condition.**
   * `0x08`: `D121 == 5` OR `D0F1 == 4` at `03:9E70`/`14:A4BB`. In sRGB both are true; after the v3
     patch only `D0F1 == 4` remains. **[V]**
   * `0x0B`: `carry(04:E019)` OR `D143 == 2` at `03:9E86`. **No sRGB term exists.** **[V]** for the
     expression; the fact that it is nevertheless observed grey in sRGB is unresolved (§0 item 3).
3. **Is the value forced / refused in sRGB?**
   * Super Resolution: **refused.** `14:A4BB` returns "locked" for every candidate while
     `D0F1 == 4`, and the guard passes `D105` (the current SR value) through it. Hence P2. **[V]**
   * Display Mode: **not forced and not refused.** `14:B5A3` writes `D0E9` bits 1–3 with no picture-mode
     test, and nothing else in the image re-asserts the aspect value. The sRGB-forced register is
     `D0E9.0` (brightness lock), which is a different bit. **[V]**
4. **Minimal patch.** P1 (4 bytes) = both rows selectable in all modes; P1 + P2 (7 bytes) = both rows
   selectable and functional (§6).

---

## 8. Proof of work

All commands run in `~/Projects/m28u-srgb2` with
`F11=~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin`.

```
$ sha256sum ~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin \
            ~/Projects/m28u-smartod/build/M28U_F11_custom_v3.bin
1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0  .../M28U_F11_stock.bin
56a7d611fb579f4a08e6a3c50880dc8c9e7758d856a30aac49a5262c83dd0ac4  .../M28U_F11_custom_v3.bin
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 3 9CDD 30
03:9CDD  ef         MOV A,R7
...
03:9CF3  123dac     LCALL 0x3DAC
03:9CF6  9d         SUBB A,R5
03:9CF9  9e         SUBB A,R6
03:9CFA  7008       JNZ 0x9D04
03:9D02  9e         SUBB A,R6
03:9D03  860b       MOV 0x0B,@R0
                                                            exit 0
```

NOTE: `tools/dis8051.py` takes `BANK` and `COUNT` in **decimal** (`int(arg, 0)` for BANK,
`int(arg)` for COUNT), so `0x17` must be written `23`.

```
$ python3 -I tools/dis8051.py $F11 3 9E70 23     # guard 0x08 then guard 0x0B, verbatim
03:9E70  126d51     LCALL 0x6D51
03:9E73  600e       JZ 0x9E83
03:9E75  90d105     MOV DPTR,#0xD105
03:9E78  e0         MOVX A,@DPTR
03:9E79  ff         MOV R7,A
03:9E7A  122c4b     LCALL 0x2C4B
03:9E7D  ef         MOV A,R7
03:9E7E  7003       JNZ 0x9E83
03:9E80  029f64     LJMP 0x9F64
03:9E83  7f01       MOV R7,#0x01
03:9E85  22         RET
03:9E86  122d41     LCALL 0x2D41
03:9E89  5003       JNC 0x9E8E
03:9E8B  7f01       MOV R7,#0x01
03:9E8D  22         RET
03:9E8E  122d05     LCALL 0x2D05
03:9E91  ef         MOV A,R7
03:9E92  6420       XRL A,#0x20
03:9E94  6003       JZ 0x9E99
03:9E96  029f64     LJMP 0x9F64
03:9E99  7f01       MOV R7,#0x01
03:9E9B  22         RET
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 3 9F60 36     # shared "enabled" tail
03:9F61  7f01       MOV R7,#0x01
03:9F63  22         RET
03:9F64  7f00       MOV R7,#0x00
03:9F66  22         RET
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 3 920F 150    # draw sites -> ids 0x08 / 0x0B
03:925F  7f08       MOV R7,#0x08
03:9261  129437     LCALL 0x9437
03:9266  1266af     LCALL 0x66AF
03:9269  74ac       MOV A,#0xAC
03:926b  1267d2     LCALL 0x67D2            ; greyed text, text id 0xAC
03:927b  7f0b       MOV R7,#0x0B
03:927d  12944b     LCALL 0x944B
03:9285  7443       MOV A,#0x43
03:9287  1267d2     LCALL 0x67D2            ; greyed text, text id 0x43
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 3 30DD 6
03:30DD  907af9     MOV DPTR,#0x7AF9
03:30E0  020d17     LJMP 0x0D17
03:30E3  90f10e     MOV DPTR,#0xF10E
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 20 7B69 64     # D121 write + D0E9.0 clear
14:7B77  90d121     MOV DPTR,#0xD121
14:7B7A  ed         MOV A,R5
14:7B7B  f0         MOVX @DPTR,A            ; D121 = mode index
...
14:7B97  90d0f1     MOV DPTR,#0xD0F1
14:7B9A  e0         MOVX A,@DPTR
14:7B9B  6404       XRL A,#0x04
14:7B9D  6007       JZ 0x7BA6
14:7B9F  90d121     MOV DPTR,#0xD121
14:7BA2  e0         MOVX A,@DPTR
14:7BA3  b40507     CJNE A,#0x05,0x7BAD
14:7BA6  90d0e9     MOV DPTR,#0xD0E9
14:7BA9  e0         MOVX A,@DPTR
14:7BAA  54fe       ANL A,#0xFE
14:7BAC  f0         MOVX @DPTR,A
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 8 C21D 68      # CEC4==5 -> apply mode 5, D0F1=4
08:C238  7f05       MOV R7,#0x05
08:C23A  7e00       MOV R6,#0x00
08:C23C  1230dd     LCALL 0x30DD
08:C23F  90d0f1     MOV DPTR,#0xD0F1
08:C242  7404       MOV A,#0x04
08:C244  f0         MOVX @DPTR,A
...
08:C262  b40405     CJNE A,#0x04,0xC26A        ; same preset -> separate brightness store
08:C265  90d707     MOV DPTR,#0xD707
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 3 AC9B 96      # mode-name list -> row 5 = sRGB
03:AD09  90c9a2     MOV DPTR,#0xC9A2
03:AD0C  e0         MOVX A,@DPTR
03:AD0D  ff         MOV R7,A
03:AD0E  905725     MOV DPTR,#0x5725
03:AD11  93         MOVC A,@A+DPTR
03:AD12  24ec       ADD A,#0xEC                ; index = value - 0x14
03:AD14  b40b00     CJNE A,#0x0B,0xAD17
03:AD17  4003       JC 0xAD1C
03:AD1C  90ad23     MOV DPTR,#0xAD23
03:AD1F  126948     LCALL 0x6948               ; *3
03:AD22  73         JMP @A+DPTR
03:AD23  02ad44     LJMP 0xAD44                 ; index 0
03:AD26  02ad50     LJMP 0xAD50                 ; index 1
...
03:AD35  02ad87     LJMP 0xAD87                 ; index 6 -> sRGB
                                                            exit 0
```

```
$ python3 -I tools/patch_srgb_rows.py --verify      # applies P1+P2 and self-checks
P1 03:9CF9 9e -> 9f  OK
P1 03:9CFA 70 -> 64  OK
P1 03:9D02 9e -> 9f  OK
P1 03:9D03 86 -> 64  OK
P2 14:A4CB 04 -> ff  OK
P2 14:A4EF 04 -> ff  OK
P2 14:A504 04 -> ff  OK
pred 9CF9 = 9f6408 ; pred 9D02 = 9f640b
all assertions passed
                                                            exit 0
```

```
$ python3 -I tools/label.py                         # bank-1 label decode
id 0x0C -> 5972 'Black Equalizer'
id 0x41 -> 7580 'Aim<00> Stabilizer'
id 0x42 -> 764F 'Aim<00> Stabilizer Sync'
id 0x43 -> 774B 'Display M<00>ode'
id 0x44 -> 77F6 'Overdrive'
id 0x46 -> 78BB 'AM<00>D FreeSync Prem<00>ium<00> Pro'
id 0xAC -> A534 'Super Resolution'
id 0x3B -> 729B 'Picture'
id 0x3C -> 72F5 'Display'
id 0x3D -> 7368 'PIP6PBP'
                                                            exit 0
```

Caveat on the decode: `0x00` is a spacing/advance glyph (`Display M<00>ode` = "Display Mode"), and
`0x10` is shared by the digit `6` and the `/` in "RTS/RPG"/"PIP/PBP". Neither ambiguity affects the
two ids this note is about.

```
$ python3 -I tools/patch_srgb_rows.py $F11 /tmp/opencode/m28u_P1P2_from_stock.bin
P1 03:9CF9 9e -> 9f  OK
P1 03:9CFA 70 -> 64  OK
P1 03:9D02 9e -> 9f  OK
P1 03:9D03 86 -> 64  OK
P2 14:A4CB 04 -> ff  OK
P2 14:A4EF 04 -> ff  OK
P2 14:A504 04 -> ff  OK
wrote /tmp/opencode/m28u_P1P2_from_stock.bin
                                                            exit 0
```

The same seven edits apply cleanly on top of `custom_v3` (that image has the same seven target bytes):

```
$ python3 -I tools/patch_srgb_rows.py \
    ~/Projects/m28u-smartod/build/M28U_F11_custom_v3.bin \
    /tmp/opencode/m28u_P1P2_from_v3.bin
... seven "OK" lines, identical to the above ...
wrote /tmp/opencode/m28u_P1P2_from_v3.bin
                                                            exit 0
```

Byte-level end-to-end check, run against both bases:

```
$ python3 -I tools/verify_patch.py $F11 /tmp/opencode/m28u_P1P2_from_stock.bin
differing bytes: 7 (expected 7)
  03:9CF9  9e -> 9f
  03:9CFA  70 -> 64
  03:9D02  9e -> 9f
  03:9D03  86 -> 64
  14:A4CB  04 -> ff
  14:A4EF  04 -> ff
  14:A504  04 -> ff
dispatch 03:9CF6, stock/P1P2 target:
  0x08 -> 9E70 -> 9F64
  0x0B -> 9E86 -> 9F64
other 29 ids: targets unchanged
OK
                                                            exit 0
```

```
$ python3 -I tools/verify_patch.py \
    ~/Projects/m28u-smartod/build/M28U_F11_custom_v3.bin \
    /tmp/opencode/m28u_P1P2_from_v3.bin
differing bytes: 7 (expected 7)
  ... same seven lines ...
dispatch 03:9CF6, stock/P1P2 target:
  0x08 -> 9E70 -> 9F64
  0x0B -> 9E86 -> 9F64
other 29 ids: targets unchanged
OK
                                                            exit 0
```

`verify_patch.py` also asserts that the other 29 keys in `03:9CF6` still resolve to their stock
targets, which is the mechanical form of the "no other item is affected" claim in §6.

### How `custom_v3` was measured (the "7 operand edits" claim)

```
$ python3 -I - <<'EOF'
a=open('.../M28U_F11_stock.bin','rb').read()
b=open('.../M28U_F11_custom_v3.bin','rb').read()
from collections import Counter
c=Counter(i>>16 for i in range(len(a)) if a[i]!=b[i])
print({"%02X"%k:v for k,v in sorted(c.items())})
EOF
{'00': 38, '03': 4, '05': 77, '14': 2648}
                                                            exit 0
```

i.e. 2767 differing bytes in total; the four in bank `03` are exactly `03:6D56`, `03:9D76`,
`03:9E1D`, `03:9E56`.

### The ids are page-scoped (§2.3)

```
$ python3 -I tools/label.py 0x30 0x31 0x32 0x35
id 0x30 -> 6C87 'Gam<00>ing Tim<00>er'
id 0x31 -> 6D40 'Gam<00>ing Counter'
id 0x32 -> 6DFB 'Refresh Rate'
id 0x35 -> 6FBF 'Info Location'
                                                            exit 0
```

`03:A8B7`–`03:A8EA` builds those four rows with ids `0x05`, `0x08`, `0x0B`, `0x0E` respectively — so
"id `0x08`" is *not* globally "Super Resolution".

```
$ python3 -I tools/dis8051.py $F11 3 9437 12
03:9437  129cda     LCALL 0x9CDA
03:943A  ef         MOV A,R7
03:943B  6401       XRL A,#0x01
03:943D  90c99f     MOV DPTR,#0xC99F
03:9440  22         RET
                                                            exit 0
```

`03:944B` and `03:9469` are byte-identical to `03:9437` (checked by comparing
`$F11[03*0x10000+0x9437 : +8]`, `+0x944B`, `+0x9469`); they are the same helper at three addresses.

```
$ python3 -I tools/dis8051.py $F11 20 739E 12
14:739E  40d6       JC 0x7376
14:73A0  e531       MOV A,0x31
14:73A2  642e       XRL A,#0x2E
14:73A4  6028       JZ 0x73CE
14:73A6  129437     LCALL 0x9437
14:73A9  75312e     MOV 0x31,#0x2E        ; A discarded
                                                            exit 0
```

```
$ python3 -I tools/dis8051.py $F11 3 D2B9 34    # second reader of both predicates
03:D2B9  7f08       MOV R7,#0x08
03:D2BB  129cda     LCALL 0x9CDA
03:D2BE  ef         MOV A,R7
03:D2BF  6401       XRL A,#0x01
03:D2C1  7028       JNZ 0xD2EB
03:D2C3  7f0b       MOV R7,#0x0B
03:D2C5  129cda     LCALL 0x9CDA
03:D2C8  bf0117     CJNE R7,#0x01,0xD2E2
03:D2CB  7f0c       MOV R7,#0x0C
03:D2CD  129cda     LCALL 0x9CDA
03:D2D0  90d374     MOV DPTR,#0xD374
03:D2D3  bf0106     CJNE R7,#0x01,0xD2DC
03:D2D6  7405       MOV A,#0x05
03:D2D8  f0         MOVX @DPTR,A
03:D2D9  02d35c     LJMP 0xD35C
03:D2DC  7404       MOV A,#0x04
03:D2DE  f0         MOVX @DPTR,A
03:D2DF  02d35c     LJMP 0xD35C
03:D2E2  90d374     MOV DPTR,#0xD374
03:D2E5  7403       MOV A,#0x03
03:D2E7  f0         MOVX @DPTR,A
03:D2E8  02d35c     LJMP 0xD35C
03:D2EB  90d374     MOV DPTR,#0xD374
03:D2EE  7402       MOV A,#0x02
03:D2F0  f0         MOVX @DPTR,A
03:D2F1  8069       SJMP 0xD35C
                                                            exit 0
```

So when `0x0B` is greyed the selector stores `3` (`03:D2E2`); when it is enabled it tests `0x0C`
and stores `4` or `5`. When `0x08` is greyed it stores `2` without looking at `0x0B`. P1 therefore
moves the sRGB case from `2` to one of `3/4/5`.


Every `LCALL 0x9CDA` site in the image, with the `MOV R7,#imm` that precedes it, was listed by
scanning for `12 9c da` in all 21 banks; the only sites whose immediate is `0x08` or `0x0B` are
`03:9261`/`03:D2BB` and `03:927D`/`03:D2C5`, plus the generic helpers `03:9437`/`03:944B`/`03:9469`
and `03:D36E`, which take `R7` from their caller.

```
$ python3 -I - <<'EOF'                      # every LCALL 0x2C4B (the 14:A4BB value gate)
img=open(F11,'rb').read(); p=bytes.fromhex('122c4b')
for b in range(0x15):
    d=img[b*0x10000:(b+1)*0x10000]; i=0
    while (j:=d.find(p,i))>=0: print("%02X:%04X"%(b,j)); i=j+1
EOF
00:BE29
03:9E7A
0B:EA47
0B:F07C
0B:F0DD
0B:F148
0B:F220
0B:F41C
0B:F467
0B:F6F4
0B:FE9E
total 11
                                                            exit 0
```




