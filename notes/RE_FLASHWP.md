# M28U flash write-protect: what the firmware actually does

Scope: reverse engineering only. Nothing in this note was obtained by touching
hardware, and no flash image was modified or written.

Image analysed (read-only, sha256 in
`dumps/M28U_flash_backup_2026-12-04.sha256`):

    dumps/M28U_flash_backup_2026-12-04.bin   4194304 bytes

Reference writer being adapted:

    tools/awto-ddc/scripts/rtd_flash_sector.py   (RTD2795 + MX25L8006E, JEDEC 0xC22014)

Target: Gigabyte M28U, RTD2718QD, GD25Q32C (JEDEC 0xC84016), 4 MiB, 64 x 64 KiB
banks, 4 KiB sectors, 3 status bytes.

Claim tags: **[V]** = verified against a byte in the image, a disassembly line, or
a named line of the SDK source. **[H]** = hypothesis / inference, not verified.

8051 addressing used throughout: file offset = `bank * 0x10000 + addr`.

---

## The four questions

| # | Question | Answer |
|---|---|---|
| Q1 | Where and how does the M28U firmware release and re-assert the flash WP# ? | WP# is not on the `0xFE26`/P8.6 port the RTD2795 writer uses. The flash driver raises **P3.2** (`SETB P3.2`, `D2 B2` @ `0x07:95F7`) for the duration of *every* flash command and lowers it (`C2 B2` @ `0x07:9650`) after the trailing `0xFF` (no-op) opcode. Answered [V] for the code; the P3.2 net name is [H]. |
| Q2 | Which status-register values and opcodes does the firmware use to unprotect / reprotect ? | Per-chip table row (13 bytes, `0x07:5712`, GD25Q32C at index 44 = `0x07:594E`): WREN `0x06`, WRDI `0x04`, sector erase `0x20`, **unprotect value `0x02`**, **protect value `0xFC`**. WRSR-1 opcode `0x01`, SR2 write `0x31`, SR3 write `0x11`, SR4 write `0x41`; read path `0x42`/`0x43` into `FF67/68/69`. SR1 is additionally set to a graduated 20-entry ladder keyed on (bank, page). Answered [V]. |
| Q3 | What must change in the RTD2795/MX25L8006E writer for this part ? | JEDEC, size, sector count, protect model, SRWD policy and command handshake all differ; notably **SRWD is never set by this firmware** (all values ≤ `0xFC`, bit 7 = 0), so the WP# release dance is not required to clear block protect. Full table in §4.1. Answered [V] except where marked. |
| Q4 | Which 4 KiB sectors live in `0x200000-0x3AFFFF`, and is the `AA 55` marker at `0x20F8FE` in the first sector written ? | The range is 432 sectors of 4 KiB; `0x20F8FE` is in sector `0x20F000-0x20FFFF` (sector index 15 of slot B). The `AA 55` there is **code, not a data marker** — it is byte-identical to `0x00F8FE` in slot A and is followed by executable instructions. Whether that sector is the first *written* by a settings save is [H]; the write driver takes a computed (bank, page) pair and no literal for the target bank exists. |

---

## 1. Part identification

### 1.1 Live image record

The firmware carries its own flash-descriptor table at `0x07:5712`, 13 bytes per
record, indexed with

    07:AB1F  75f00d   MOV B,#0x0D        ; 13
    07:AB22  ef       MOV A,R7
    07:AB23  a4       MUL AB
    07:AB24  2412     ADD A,#0x12
    07:AB26  f582     MOV DPL,A
    07:AB28  e5f0     MOV A,B
    07:AB2A  3457     ADDC A,#0x57       ; base 0x5712
    07:AB2C  12974c   LCALL 0x974C

The GD25Q32C row sits at `0x07:594E` = `0x5712 + 13 * 44`:

    9f c8 40 16  90 c8 15 00  06 04 20 02  fc

Field order is the SDK's `StructFlashInformation`
(`tools/linsn_2796Code/source/Kernel/Scaler/ScalerFunction/Header/ScalerNVRamCommonInclude.h:82-94`):

| off | field | value | meaning |
|---|---|---|---|
| 0 | `ucIDCheck1OpCode` | `9F` | RDID |
| 1-3 | `ucIDCheck1_ID0..2` | `C8 40 16` | GD25Q32C JEDEC [V] |
| 4 | `ucIDCheck2OpCode` | `90` | RES |
| 5-7 | `ucIDCheck2_ID0..2` | `C8 15 00` | device id `0x15` [V] |
| 8 | `ucWRENOpCode` | `06` | WREN |
| 9 | `ucWRDisOpCode` | `04` | WRDI |
| 10 | `ucPageEraseOpCode` | `20` | 4 KiB sector erase |
| 11 | `ucUnprotectWRSR` | `02` | "unprotected" SR1 |
| 12 | `ucProtectWRSR` | `FC` | "protected" SR1 |

Byte-identical to the SDK table row
(`tools/linsn_2796Code/source/Kernel/Scaler/ScalerFunction/Code/ScalerNVRam.c:106`,
comment there reads `// _FLASH_GD25Q32C; ucUnprotectWRSR is not used here`),
and consistent with the flash database record
(`tools/awto-ddc/re/flashdb/FlashSet_v3.8.json` index 28: jedec `c84016`,
dev_id `0x15`, `size_bytes` 4194304, `bank_count` 64, `sr_byte_count` 3,
`sr2_read_op 0x35`, `sr3_read_op 0x15`, `sr3_write_op 0x11`,
`sr4_read_op 0x45`, `sr4_write_op 0x41`). [V]

### 1.2 Address model

The firmware never addresses the flash as a flat 24-bit number at the command
layer. It converts address to (bank, page) = (`A >> 16`, `(A >> 12) & 0xF`) and
stages those two bytes:

    07:A934  ec       MOV A,R4
    07:A935  c4       SWAP A
    07:A936  540f     ANL A,#0x0F        ; page = (addr >> 12) & 0xF
    07:A938  90cbcb   MOV DPTR,#0xCBCB
    07:A93B  f0       MOVX @DPTR,A
    ...
    07:A97B  90cbc8   MOV DPTR,#0xCBC8
    07:A97E  f0       MOVX @DPTR,A        ; 0xCBC8 = page counter

and the port driver loads

    07:A990  90cbc0   MOV DPTR,#0xCBC0
    07:A993  e0       MOVX A,@DPTR        ; bank
    07:A994  90ff78   MOV DPTR,#0xFF78
    07:A997  f0       MOVX @DPTR,A        ; FF78 = ACCESS_FLASH_ADDR_0

So (bank, page) is exactly the 4 KiB sector index, 16 pages per bank, 64 banks.
[V]

---

## 2. Q1 — WP# release and re-assert

### 2.1 `0xFE26` is absent from the flash driver

Every `90 FE 26` (`MOV DPTR,#0xFE26`) occurrence in the image, by bank:

    bank 0x00: 0x24D7, 0x924B, 0x9279, 0xBE77
    bank 0x05: 0x24D7, 0xEE46, 0xEE6C
    bank 0x11: 0x24D7, 0xFB2A, 0xFB51, 0xFB68
    bank 0x13: 0x24D7, 0xD755, 0xD76E
    bank 0x20: 0x9077, 0x90A7, 0xBE1C          (slot-B mirror of 0x00)
    bank 0x25: 0xEE72, 0xEE98                  (slot-B mirror of 0x05)
    bank 0x33: 0xE6D7, 0xE6F0                  (slot-B mirror of 0x13)
    bank 0x34: 0x9C27, 0x9C4E, 0x9C65          (slot-B mirror of 0x11)
    every other bank: 0x24D7 only

`0x24D7` in *every* bank is not an access at all; it is an entry in the
cross-bank call trampoline table:

    07:24D7  90fe26   MOV DPTR,#0xFE26
    07:24DA  020ca5   LJMP 0x0CA5

The flash driver lives in banks `0x07` / `0x27` (slot B mirror) / `0x34`. **None
of them contains a single `0xFE26` access.** [V]

`0xFE26` is the RTD6410/RL6410 XDATA name `MCU_FE26_PORT86_PIN_REG`
(`tools/linsn_2796Code/source/Kernel/Scaler/RL6410_Series_Scaler/Code/RL6410_Series_Mcu.c:153`),
i.e. port 8 bit 6. The M28U does write it, but only from the display / power
state machine, e.g.

    00:924B  90fe26   MOV DPTR,#0xFE26
    00:924E  7401     MOV A,#0x01
    00:9250  f0       MOVX @DPTR,A        ; P8.6 = 1
    00:9251  90fe1e   MOV DPTR,#0xFE1E
    00:9254  7401     MOV A,#0x01
    00:9256  f0       MOVX @DPTR,A        ; P? on 0xFE1E = 1

and the four-state sequencer at `0x05:EE20-0xEE92`, which writes `FE38`, `FE2A`,
`FE26`, `FE1E`, `FE27`, `FE23`, `FE09`, `FE22` and clears `P3.1`/`P3.0` - a panel
power-up/power-down order, not a flash command. [V for the bytes; H for "panel"]

### 2.2 The real control line: P3.2

Every flash command in the driver is bracketed by the same two helpers.

    07:95F7  d2b2     SETB P3.2                 ; bit address 0xB2 = P3.2
    07:95F9  e58e     MOV A,0x8E
    07:95FB  54f8     ANL A,#0xF8
    07:95FD  4407     ORL A,#0x07
    07:95FF  22       RET

    07:964A  90ff61   MOV DPTR,#0xFF61
    07:964D  74ff     MOV A,#0xFF                 ; "no command"
    07:964F  f0       MOVX @DPTR,A
    07:9650  c2b2     CLR P3.2
    07:9652  22       RET

Callers (all in bank `0x07`, mirrored at `0x27` / `0x34`):

| helper | call sites | command implemented |
|---|---|---|
| `0x95F7` + `0x964A` | `0xF63C` | WRSR-1 (opcode `0x01`, `FF60=0x68`) |
| | `0xEDCB` | WRSR-2 one-by-one (`0x01` then `0x31`) |
| | `0xF221` | WRSR-2 single shot (`FF60=0x70`, `FF64`,`FF65`) |
| | `0xF3CB` | SR3 write (`0x11`) |
| | `0xF3EF` | SR4 write (`0x41`) |
| | `0xF4BD` | SR2 write (`0x31`) |

`SFR 0x8E` is `CKCON` (`tools/linsn_2796Code/source/Kernel/Common/reg52_RTD.h:25`);
the low three bits are `MD[2:0]`, the MOVX stretch. The driver sets
`MD = 7` (slowest) around each command and clears it afterwards
(`ANL 0x8E,#0xF8`). It is bus timing, not a GPIO. [V]

Therefore: on this board the flash `/WP` (or `/HOLD`) input is driven by MCU
**P3.2**, asserted-high-for-write, and the RTD2795 `0xFE26` bit-0 write that
`rtd_flash_sector.py` performs does not correspond to it. [V for the code,
H for the net]

### 2.3 Full WRSR-1 sequence as executed

    07:F63C  1295f7   LCALL 0x95F7        ; SETB P3.2, A = CKCON|7
    07:F63F  300505   JNB 0x25,0xF647     ; SST flag -> 0x88 instead of 0x68
    07:F642  12969d   LCALL 0x969D        ; CKCON = A ; DPTR = FF60 ; A = 0x88
    07:F645  8003     SJMP 0xF64A
    07:F647  1296a5   LCALL 0x96A5        ; CKCON = A ; DPTR = FF60 ; A = 0x68
    07:F64A  f0       MOVX @DPTR,A        ; FF60 = 0x68 (common-inst en, WRSR)
    07:F64B  538ef8   ANL 0x8E,#0xF8
    07:F64E  1295d6   LCALL 0x95D6        ; FF61 = 0x01 ; FF64 = R7
    07:F651  129544   LCALL 0x9544        ; CKCON |= 7 ; DPTR = FF60
    07:F654  129653   LCALL 0x9653        ; FF60 |= 1  -> engine runs, 8051 stalls
    07:F657  12964a   LCALL 0x964A        ; FF61 = 0xFF ; CLR P3.2

`R7` is the value to write. This is the SDK's `ScalerFlashSetWRSR`
(`ScalerNVRam.c:2166-2196`) with the `PCB_FLASH_WRITE_PROTECT(...)` pair replaced
by P3.2, and with the SDK's `PCB_FLASH_WRITE_PROTECT` macro being empty by
default (`tools/linsn_2796Code/source/Kernel/Common/RL6410_Pcb_Default.h:1717`).
[H: that the board-level P3.2 pair replaces the macro; V: the empty default and
the identical register choreography]

Two-byte variants:

    07:EDCB  1295f7   LCALL 0x95F7            ; P3.2 = 1, CKCON |= 7
    07:EDE3  129653   LCALL 0x9653            ; start WRSR (0x01, FF64 = R7)
    07:EDE6  1295f9   LCALL 0x95F9            ; re-arm CKCON only, P3.2 stays 1
    07:EDFB  7431     MOV A,#0x31
    07:EDFD  f0       MOVX @DPTR,A            ; FF61 = 0x31 (write SR2)
    07:EDFE  90ff64   MOV DPTR,#0xFF64
    07:EE01  ed       MOV A,R5
    07:EE02  f0       MOVX @DPTR,A            ; FF64 = R5
    07:EE03  129544   LCALL 0x9544
    07:EE06  129653   LCALL 0x9653            ; start
    07:EE09  12964a   LCALL 0x964A            ; FF61 = FF, CLR P3.2

    07:F221  ...      FF60 = 0x70 ; FF61 = 0x01 ; FF64 = R7 ; FF65 = R5

---

## 3. Q2 — status register values and command encodings

### 3.1 Chip constants used by the firmware

From the `0x07:594E` record (§1.1): WREN `0x06`, WRDI `0x04`, 4 KiB erase
`0x20`, unprotect value `0x02`, protect value `0xFC`. [V]

If the GD25Q32C SR1 layout is the usual
`WIP(0) WEL(1) BP0(2) BP1(3) BP2(4) BP3(5) BP4(6) SRP0(7)`, then `0x02` is
`BP4..BP0 = 0` with bit 1 (WEL, not writable by `WRSR`) written as 1, and `0xFC`
is `BP4..BP0 = 0x1F`. Note that **bit 7 (SRWD) is 0 in both values**, so this
firmware never latches the WP# pin. [V for the values, H for the bit naming]

### 3.2 Graduated ladder (the real protect policy)

The SDK builds SR1 per (bank, page) instead of using `ucUnprotectWRSR`
(`ScalerNVRam.c:1876-2050`), and the same arbitration exists in the image: a
family of 20 constant stubs writes the chosen SR1 value into XDATA `0xCBD5`,
e.g.

    07:9570  90cbd5   MOV DPTR,#0xCBD5
    07:9573  7402     MOV A,#0x02
    07:9575  f0       MOVX @DPTR,A
    07:9576  22       RET

with sibling stubs `0x9570`=02, `0x95BC`=06, `0x95E2`=0E, `0x95E9`=6E,
`0x95F0`=0A, `0x9600`=16, `0x9607`=26, `0x9673`=12, `0x967A`=6A, `0x9681`=72,
`0x9688`=4A, `0x968F`=4E, `0x9696`=52, `0x96B4`=36, `0x96C5`=2E, `0x96FE`=1A,
`0x9705`=32, `0x9730`=2A, `0x9737`=7A, `0x973E`=18. [V]

`0x18` and `0x7A` are not in the SDK's GD25Q32C arm, so those two stubs belong to
other chip families sharing the same staging byte; the other 18 values match the
ladder below one-for-one. [V for the values, H for the attribution]

The SDK ladder those values come from (SR1, plus SR2 = `0x40`):

| write target | SR1 | SDK comment (protected region) |
|---|---|---|
| bank 0 page 0 | `0x66` | - |
| bank 0 page 1 | `0x6A` | - |
| bank 0 page 2-3 | `0x6E` | - |
| bank 0 page 4-7 | `0x72` | - |
| bank 0 page 8-15 | `0x26` | protect bank 1-63 |
| bank 1 | `0x2A` | protect bank 2-63 |
| bank 2-3 | `0x2E` | protect bank 4-63 |
| bank 4-7 | `0x32` | protect bank 8-63 |
| bank 8-15 | `0x36` | protect bank 16-63 |
| bank 16-31 | `0x3A` | protect bank 32-63 |
| bank 32-47 | `0x1A` | protect bank 0-31 |
| bank 48-55 | `0x16` | protect bank 0-47 |
| bank 56-59 | `0x12` | protect bank 0-55 |
| bank 60-61 | `0x0E` | protect bank 0-59 |
| bank 62 | `0x0A` | protect bank 0-61 |
| bank 63 page 15 | `0x46` | protect bank 0-62 |
| bank 63 page 14 | `0x4A` | - |
| bank 63 page 12-13 | `0x4E` | - |
| bank 63 page 8-11 | `0x52` | - |
| bank 63 page 0-7 | `0x06` | protect bank 0-62 |
| other | `0x02` | none |

The figure of merit is the comment, not a bit decode: the rule is "protect the
slot you are not writing". Bank 16-31 = `0x1B..0x1F` (slot-A data banks) maps to
`0x3A` = "protect bank 32-63" = slot B, and bank 59-63 = `0x3B..0x3F` (slot-B
data banks) maps to the `0x06`-`0x16` entries = "protect the low banks". [V for
the table; H for any BP4..BP0 reading of it, which the SDK never states]

### 3.3 Reading status registers

    07:F782  129544   LCALL 0x9544        ; CKCON |= 7 ; DPTR = FF60
    07:F785  7442     MOV A,#0x42
    07:F787  f0       MOVX @DPTR,A        ; "issue read-status, opcode follows"
    07:F788  538ef8   ANL 0x8E,#0xF8
    07:F78B  90ff61   MOV DPTR,#0xFF61
    07:F78E  ef       MOV A,R7
    07:F78F  f0       MOVX @DPTR,A        ; FF61 = opcode (0x05 / 0x35 / 0x15 / 0x45)
    07:F790  129544   LCALL 0x9544
    07:F793  7443     MOV A,#0x43
    07:F795  f0       MOVX @DPTR,A        ; "read the three bytes"
    07:F796  538ef8   ANL 0x8E,#0xF8
    07:F799  90ff67   MOV DPTR,#0xFF67
    07:F79C  e0       MOVX A,@DPTR        ; FF67 = SR1

`FF67/FF68/FF69` are `MCU_FF67/68/69_COMMON_INST_READ_PORT0/1/2`
(`RL6410_Series_Mcu.c:397-399`); `0x960E` copies them out, `0x962C`/`0x965B`
keep a shadow copy in `0xCBE2..0xCBE4`. [V]

So the engine supports **three** status bytes on this chip (SR1 `0x05`,
SR2 `0x35`, SR3 `0x15`, SR4 `0x45`), and the firmware has a write opcode for
each of SR2 (`0x31`), SR3 (`0x11`), SR4 (`0x41`) - matching the flashdb fields
exactly. [V]

### 3.4 Protect-everything path

    07:AF6D  12955b   LCALL 0x955B        ; A = record byte 12 = ucProtectWRSR
    07:AF70  ff       MOV R7,A            ; 0xFC
    07:AF71  c205     CLR 0x25            ; not SST
    07:AF73  12f63c   LCALL 0xF63C        ; WRSR-1(0xFC)

    07:AFA3  12955b   LCALL 0x955B
    07:AFA6  ff       MOV R7,A            ; 0xFC
    07:AFA9  e4       CLR A
    07:AFAA  fd       MOV R5,A            ; SR2 = 0x00
    07:AFAB  12f221   LCALL 0xF221        ; 2-byte WRSR in one shot

    07:AFB4  12955b   LCALL 0x955B
    07:AFB7  ff       MOV R7,A            ; 0xFC
    07:AFB8  c205     CLR 0x25
    07:AFBA  e4       CLR A
    07:AFBB  fd       MOV R5,A
    07:AFBC  12edcb   LCALL 0xEDCB        ; 2-byte WRSR one-by-one

`0x955B` computes `0x5712 + 13*idx + 12` (§1.1), so the value is `0xFC` and the
SR2 value written alongside it is `0x00`, not `0x40`. The QE bit (`0x40` in
SR2) is only written on the graduated ladder path. [V]

---

## 4. Q3 — adapting `rtd_flash_sector.py`

### 4.1 Item-by-item

| item | RTD2795 + MX25L8006E (current writer) | RTD2718QD + GD25Q32C (this unit) | evidence |
|---|---|---|---|
| JEDEC | `C2 20 14` | `C8 40 16` | `0x07:594E` [V] |
| second ID | - | RES `0x90` -> `C8 15` | record bytes 4-7 [V] |
| size | 1 MiB = 16 banks x 64 KiB = 256 x 4 KiB sectors | 4 MiB = 64 banks x 64 KiB = 1024 x 4 KiB sectors | flashdb `size_bytes` 4194304 [V] |
| WP# release | sys `0x1036` bit3, sys `0xFE26` bit0 | MCU **P3.2**, set by the firmware around every command; not reachable over DDC | §2.2 [V code / H net] |
| unprotect SR1 | `0x00` then verify `SR & 0x9C == 0` | `0x02` (firmware's own "unprotected"), also satisfies `& 0x9C == 0` | record byte 11 [V] |
| reprotect SR1 | `0x9C` = SRWD + BP2..0 | `0xFC`, or a ladder value from §3.2 if the host wants to mirror firmware | record byte 12 [V] |
| SRWD | set in factory value `0x9C`, so WP# low blocks WRSR | never set; all firmware values have bit 7 = 0 | §3.1 [V] |
| status bytes | 1 | 3 (+ SR4 read) | flashdb `sr_byte_count` 3 [V] |
| SR2 handling | none | `0x31` write, `0x35` read, `0x40` = QE on ladder paths | `0xF4BD`, `0xF782` [V] |
| erase opcode | `0x20` | `0x20` | record byte 10 [V] |
| program opcode | `0x02` (page program via `0x6D/0x71` engine) | `0x02`; the image has **no** `0x6F`/`0x71`/`0x72` handshake - it programs through the `0xFF78..0xFF7C` port | `0x07:A990`, `0x07:A970` [V] |
| WRSR handshake | `60<-68, 61<-01, 64<-val, 60<-69` | identical, preceded by `SETB P3.2` and followed by `61<-FF`, `CLR P3.2` | §2.3 [V] |
| block-protect values | one value | 21-entry ladder keyed on (bank,page) | §3.2 [V] |

### 4.2 The consequence that matters

Because this firmware never sets SRWD, **the host does not have to move any GPIO
to clear block protection**: with bit 7 = 0, `WRSR` is not gated by the WP# pin,
only program and erase are gated by BP4..BP0. So the practical write sequence is:

1. `RDSR1` (`0x05`); if `BP4..BP0 != 0`, `WREN` + `WRSR(0x02)`; `RDSR1` again and
   require `SR1 & 0x7C == 0`.
2. Erase/write the 4 KiB sectors with `0x20` / `0x02`.
3. Restore with `WREN` + `WRSR(0xFC)` (what the firmware itself writes when it
   wants the chip locked), then `RDSR1` and require `SR1 == 0xFC`.

Only if step 1 fails because `SR1` bit 7 reads 1 (SRWD latched, i.e. a part that
left the factory in the MX-style `0x9C` state) does the WP# question come back,
and then `sys 0xFE26` bit 0 (P8.6) is the only candidate the host can reach -
with the caveat that the firmware also drives P8.6 from its panel state machine,
so writing it is not side-effect free. [H, but it is the failure branch, and the
reason is written out]

The current writer's unconditional `WP_RELEASE` writes and its `--reprotect 0x9C`
default are therefore both wrong for this part: `0x9C` on a GD25Q32C sets SRWD
and BP2..0 = `0b111`, which protects only the top ~1/4 of the device and leaves
the rest writable - a silent under-protect, not a full protect. [V for the value,
H for the exact protected size]

---

## 5. Q4 — sectors, and the marker at `0x20F8FE`

### 5.1 Sector arithmetic

Slot B spans `0x200000-0x3FFFFF` (32 banks). The region asked about is
`0x200000-0x3AFFFF`:

    (0x3B0000 - 0x200000) / 0x1000 = 0x1B0000 / 0x1000 = 0x1B0 = 432 sectors
    banks 0x20..0x3A inclusive       = 27 banks x 16 pages = 432 sectors   [V]

The marker address `0x20F8FE` is in

    sector base 0x20F000 .. 0x20FFFF
    offset within sector 0x8FE
    sector index within slot B ((0x20F000-0x200000)/0x1000) = 15

### 5.2 What the `AA 55` actually is

    00F8FE: aa 55 7f 01 12 dc c5 7f 02 12 dc c5 7f 04 12 dc
    20F8FE: aa 55 7f 01 12 dc c8 7f 02 12 dc c8 7f 04 12 dc

    `7f 01` = MOV R7,#0x01
    `12 dc c5` / `12 dc c8` = LCALL 0xDCC5 / 0xDCC8

Both slots carry a byte-identical block at offset `0xF8FE` of bank 0, differing
only in the two call targets, which are slot-relative. What follows `AA 55` is
valid executable code, and the same `AA 55` appears at the same offset in the
slot-A image. So this is the **image signature at a fixed offset in each slot,
not a data-save marker**. [V]

That makes the second half of Q4 a "no": the sector `0x20F000` is boot/image
space, so it cannot be the first sector a settings save writes. [H, but the
"it is image space" part is [V]]

### 5.3 Which sector a save writes first

Not found. The write driver takes a computed pair:

    07:AAD8  90cbc0   MOV DPTR,#0xCBC0
    07:AADB  e0       MOVX A,@DPTR        ; bank
    07:AADC  ff       MOV R7,A
    07:AADD  90cbc8   MOV DPTR,#0xCBC8
    07:AAE0  e0       MOVX A,@DPTR        ; page
    07:AAE1  fd       MOV R5,A
    07:AAE2  125afb   LCALL 0x5AFB        ; dispatch on chip family

and no `MOV R7,#0x1B..0x1F` or `#0x3B..0x3F` constant exists in bank `0x07`
(the only `#0x1E` hits are `0x07:7AD4` / `0x07:7F64`, both a `LCALL 0x9DE9`
delay argument, `MOV R6,#0x00`). The bank comes from a caller-supplied 24-bit
address, so the answer is in the settings layer, not in the flash layer.

Searches run to try to pin it, all with no result:

- `MOV R7,#0x1B` .. `#0x1F`, `#0x3B` .. `#0x3F` in bank `0x07`: only the two
  delay uses above.
- `MOV R7,#0x1D` / `#0x1E` as a *bank* immediately before `LCALL 0x5AFB` or
  `LCALL 0x96E0`: none. The only `#0x1E` hits are `0x07:7AD4` and `0x07:7F64`
  (delay arguments to `LCALL 0x9DE9`) and `0x07:C045` (`#0x1F` passed to
  `LCALL 0xBEAB` with four ASCII-looking registers, an OSD/string call).
- callers of `0x5AFB`: only `0x07:AAE2` and `0x07:E702`, both take the bank from
  XDATA (`0xCBC0`, `0xCBB8`) rather than a literal.
- callers of `0x96E0` (the family dispatcher): `0x07:5B08`, `0x07:ACBB`,
  `0x07:AE6C`; none carries a literal bank.

[H] Note that the checkpoint's `0x1D0000/0x1E0000` hypothesis is *consistent*
with the ladder (§3.2): banks `0x1B..0x1F` = 27..31 fall in the `case 16..31`
arm, whose value `0x3A` protects banks 32..63, i.e. exactly the other slot. That
is a coherence argument, not a proof of the save address.

---

## 6. Evidence index

| address | what |
|---|---|
| `07:5712` | flash descriptor table base, 13 bytes/record |
| `07:594E` | GD25Q32C record (index 44) |
| `07:9550` | read record byte 12 (`ucProtectWRSR` = `0xFC`) |
| `07:9544` | `CKCON = (CKCON & 0xF8) | 7`, `DPTR = 0xFF60` |
| `07:95F7` | `SETB P3.2` + `A = CKCON|7` |
| `07:964A` | `FF61 = 0xFF`, `CLR P3.2` |
| `07:95D6` | `FF61 = 0x01`, `FF64 = R7` |
| `07:96A5` | `A = 0x68` (WRSR type) |
| `07:969D` | `A = 0x88` (SST WRSR type) |
| `07:9653` | `FF60 |= 1` (start) |
| `07:9570`..`07:9744` | SR1 ladder constant stubs -> `0xCBD5` |
| `07:F63C` | WRSR-1 |
| `07:EDCB` | WRSR-2 one-by-one (`0x01`, then `0x31`) |
| `07:F221` | WRSR-2 single shot (`FF60 = 0x70`) |
| `07:F3CB` / `07:F3EF` / `07:F4BD` | SR3 `0x11` / SR4 `0x41` / SR2 `0x31` writes |
| `07:F782` | read status: `FF60 = 0x42`, opcode, `FF60 = 0x43`, `FF67` |
| `07:960E` / `07:962C` / `07:965B` | SR1/SR2/SR3 shadow in `0xCBE2..0xCBE4` |
| `07:AF6D`..`07:AFBC` | protect-everything path (`0xFC`, SR2 `0x00`) |
| `07:A8E0`..`07:A9A0` | port-access driver: bank/page -> `FF78/79/7A`, `FF7C` |
| `07:AD80`..`07:AE7F` | flash command dispatcher (jump table at `0xAD80`) |
| `07:5AFB` | erase/program family dispatcher; jump table at `0x5B1B` |
| `07:9577` | alternate command staging: `FF61 = 0x39`, `FF64 = 0xCBD3`, `FF65 = (0xCBD4<<4)&0xF0`, `FF66 = 0` (opcode `0x39` is none of the GD25Q32C record's opcodes -> other chip family) [V bytes, H attribution] |

SDK citations:

| file:line | what |
|---|---|
| `.../Code/ScalerNVRam.c:106` | GD25Q32C table row |
| `.../Code/ScalerNVRam.c:1876-2050` | SR1 ladder |
| `.../Code/ScalerNVRam.c:2166` | `ScalerFlashSetWRSR` |
| `.../Code/ScalerNVRam.c:2233` | `ScalerFlashSet2ByteWRSRonebyone` |
| `.../Header/ScalerNVRamCommonInclude.h:82-94` | `StructFlashInformation` |
| `.../RL6410_Series_Scaler/Code/RL6410_Series_Mcu.c:153` | `0xFE26` = `PORT86_PIN_REG` |
| `.../RL6410_Series_Scaler/Code/RL6410_Series_Mcu.c:390-418` | `0xFF60`..`0xFF7C` names |
| `.../Kernel/Common/reg52_RTD.h:25` | `CKCON = 0x8E` |
| `.../Kernel/Common/RL6410_Pcb_Default.h:1710-1719` | WP enable = 0 / disable = 1, macro empty by default |

---

## 7. Open items

1. **P3.2 net name** [H]. The code proves P3.2 is raised around every flash
   command and lowered after; it does not prove the pin is `/WP`. Candidates:
   `/WP`, `/HOLD`, or a level-shifter/buffer enable on the flash bus.
2. **Which sector a settings save writes first** [H]. §5.3.
3. **Exact BP4..BP0 decode of the ladder** [H]. The SDK only publishes the
   comment text (§3.2), and the values do not follow the plain top-down BP
   table for a 32 Mbit part, which suggests the CMP bit (SR2 `0x40`, written on
   every ladder arm) is in play. A host writer should copy the ladder verbatim
   rather than re-derive it.
4. **Live SR1/SR2 of this unit** - cannot be read without hardware access, which
   this task excludes. §4.2 handles both possibilities.

## Parent correction (2026-12-04)
- **Wrong claim above: "bit 7 (SRWD) is 0 in both values".** `0xFC` = `1111 1100`, so bit 7 (SRP0 on GD25Q32C) **is set** in the protect value. With SRP0=1 and SRP1=0 the status register is hardware-protected while WP# is low, which is consistent with the firmware raising P3.2 around every flash command. So the host may NOT be able to clear block protection over ISP unless WP# is high (or SR1 bit 7 is currently 0). [M] Read SR1/SR2/SR3 (opcodes 0x05/0x35/0x15) on the live unit before any write.
- P3.2 is an 8051 port pin (reg52_RTD.h:105); the RL6410 reference boards use it for an LED, so "P3.2 = WP#" on the M28U board is [H].
