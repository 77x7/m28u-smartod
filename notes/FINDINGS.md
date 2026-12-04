# M28U Smart OD reverse-engineering — findings ledger

Legend: **[V]** verified from bytes/disassembly in this repo · **[H]** hypothesis · **[M]** needs physical measurement

All addresses are `BANK:ADDR` (file offset = BANK*0x10000 + ADDR) in
`firmware/M28U_F10_stock_from_gzf.bin` (sha256 `cfdfd5dc…4381`) unless noted.

## 0. Inputs

| File | sha256 | Source |
|---|---|---|
| downloads/M28U_F10_mod.zip | 11c77ef9…e1a2 | Mediafire (mod author) |
| downloads/m28u_mod_details.zip | d84d9f27…d992 | Mediafire (mod author) |
| firmware/M28U_F10_mod.bin | 4e95d6ad…7278 | inside both zips (identical) |
| firmware/M28U_F10_stock_from_gzf.bin | cfdfd5dc…4381 | `RAM` block of author's Ghidra gzf, extracted with tools/ghidra_scripts/DumpBlocks.java |
| TCON1 I2C dump readBackRam.bin | bc967520…023d | author's RealNova2/Debug |
| F11 | — | **missing**: gigabyte.com blocks automated download (Akamai 403) |

Version string in image: `FW :F10     20220518`, `GIGABYTE M28U   RTD2718QD` **[V]**.

## 1. Image layout [V]
- 1,769,472 bytes = 27 × 64 KiB banks; banks 0x00–0x14 used, 0x15–0x1A all 0xFF.
- Common area 0x0000–~0x56FE duplicated in every bank (Keil BL51 banking).
- Bank select: write bank number to XDATA `0xFFFF`, shadow in IRAM `0x2F` (common 0x537E).
- Bank-call stubs at common 0x0B9B + 0x13·n (n = target bank). Calls are
  `MOV DPTR,#target ; LCALL stub`; common trampoline table entries `MOV DPTR,#t ; LJMP stub` (e.g. 0x2627 → 13:ED16).

## 2. The existing F10 mod (diff stock→mod) [V]
Exactly 3 changed regions:
1. `05:C50C` `44 03 F0` (ORL A,#3; MOVX @DPTR,A on reg 0xD8F4) → `02 FE EE` (LJMP 0xFEEE).
2. `05:FEEE` (was 0xFF) trampoline: replays `ORL A,#3; MOVX`, `MOV DPTR,#E000; LCALL 0D17` (→ bank 0x14), `LJMP C50F`.
3. `14:E000–E670` (was 0xFF): Keil-compiled `uv/code.c` (1,649 bytes).

What the injected code does (from source + listing): checks both TCONs' DPCD OUI (0x00400 = `38 EC 11`, Novatek),
writes DPCD 0x00102 = 0xC0 ("unlock TCON I2C"), then over **I²C-over-AUX** (DPTX1 regs 0x9DA3–0x9DB1 → I2C 0x62 (7-bit 0x31? author uses 0x62 as AUX address byte); DPTX2 0x9FA3–0x9FB1 → 0x60)
rewrites rows 1–15 of three TCON OD LUTs at TCON RAM 0x6800 / 0x6A00 / 0x6C00 to the neutral value (every column = row target).
The hook runs once per panel power-up in a bank-5 init path. The TCON copy is volatile (TCON reloads its own flash on panel power cycle).

## 3. Novatek TCON overdrive LUT (from readBackRam.bin) [V layout, H semantics]
- 3 identical copies at 0x6800, 0x6A00, 0x6C00.
- 17 rows × 16 bytes at base+0x00…0x100 (row r = target gray r·16, row 16 = 255), columns = previous gray 0,16,…,240.
- Base+0x110…0x120 (17 bytes) = **17th column (previous = 255)**: `0 16 28 34 53 66 83 99 116 132 150 162 181 200 218 238 255`
  (consistent with column 15 values → interpretation [H, strong]).
- Diagonal equals target ⇒ table holds absolute output codes (not deltas).
- **Gap in the existing mod [V from code]**: it writes rows 0x10–0xF0 only; the prev=255 column (base+0x110) is left stock,
  so falling transitions from full white still get TCON undershoot.
- Example stock overshoot: target 16 from prev 0 → 19; target 32 from 0 → 38; target 64 from prev 240 → 54 (undershoot).

## 4. Realtek scaler OD (RTD2718QD) [V]
Register naming follows Realtek RL6410 reference source (tools/linsn_2796Code); the M28U code uses identical
addresses and identical function bodies, so the map is treated as verified for these registers:

| Reg | Name (RL6410) | M28U use |
|---|---|---|
| 0x03A1 | P3_A1_LS_CTRL0 | bits 7:6 = OD enable (13:EB57 ScalerODEnable, 13:EBAB disable) |
| 0x03A3 | P3_A3_DELTA_GAIN | 13:FBEB = `MOV DPTR,#03A3; MOV A,R7; MOVX; RET` — byte-identical to RL6410 lib ScalerODAdjustDeltaGain |
| 0x03BF / 0x03C0 | LS_LUT_CTRL / LS_LUT_DATA | 13:D43F–D4E5 ScalerODLoadLUT, burst 0x121 (8-bit) or 0x242 (10-bit) bytes |

### OD LUTs in flash [V]
- `0D:56FF` normal LUT, `0D:5820` VRR/FreeSync LUT (17×17, 8-bit, zero diagonal = Realtek "Gen1" delta format). Nearly identical (1 byte differs).
- Pointer table `0D:5941` = `FF 56 FF`, `0D:5944` = `FF 58 20`; choice by `0D:FE36` using `05:E04C` (C=1 → VRR table) [H: E04C = "FreeSync active"].

### OD apply path [V]
`04:{BDDA,F06A,F4AB,FA3A}` → common 0x2627 → `13:ED16 ApplyOD(R7, rec*)`.
Record = 6 bytes `{enable, delta_gain, lut_bank, lut_ptr[3]}` filled by `0B:FB60` from bank-0D getters:
- enable = `0D:FEA5` → `(XDATA[D0F3] & 7) != 0`
- gain   = `0D:EDEC` (Smart OD logic, below)
- bank   = `0D:FED6` → XDATA[FFFF] (=0x0D)
- lut    = `0D:FE36`

### Stock Smart OD algorithm `0D:EDEC` [V]
Gain table (5 bytes, `0D:6589`) indexed by OSD OD mode m = `XDATA[D0F3] & 7`: `00 10 08 10 94`.
```
m == 1 (Smart OD):
    timing = GetTimingInfo()  (05:F33B into C9DB, 0x1C bytes); f = u16 at C9E9  [H: input V-freq in 0.1 Hz]
    f >= 1200            → 0x10
    750 <= f < 1200      → 0x94
    f < 750              → 0x10
else if (D0E9 bit0) and m == 4 → 0x40
else                     → table[m]   (0:0x00, 2:0x08, 3:0x10, 4:0x94)
```
[H] m=2 Picture Quality, m=3 Balance, m=4 Speed (OSD order Off/Smart OD/PQ/Balance/Speed).
Consequences:
- Smart OD is a 3-band switch evaluated at timing set-up, not a continuous control and not per-frame.
- Non-monotonic: 75–119.9 Hz gets Speed gain (0x94), ≥120 Hz and <75 Hz get Balance gain (0x10).
- A "120 Hz" signal measured as 119.9x Hz (e.g. 119.88 Hz) lands in the 0x94 band.
  This matches RTINGS: "at 120Hz the Smart OD setting performs like Speed" and "at max refresh it performs similarly to Balance". [V vs RTINGS text, H for cause]
- Under VRR the timing's nominal frequency is used, so the gain does not follow the actual frame rate. [H, strong — verify]

## 5. RTINGS reference (https://www.rtings.com/monitor/reviews/gigabyte/m28u)
Recommended: Picture Quality at all rates. Max refresh: total 7.7 ms, overshoot 6.9 %, worst-3 overshoot 21.8 %.
120 Hz: 8.7 ms, 7.9 %, worst-3 25.3 %. 60 Hz: 14.4 ms, 9.1 %, worst-3 30.3 %. VRR range <20–144 Hz (LFC).
Per-mode tables are not in the saved HTML.
[H] Overshoot remains even in PQ (scaler gain only 0x08) ⇒ the always-on Novatek TCON LUT is a major overshoot source,
which is what the existing mod removes.

## 6. Open questions
1. Gain register scale (0x08 vs 0x10 vs 0x94 vs 0x40): bit7 meaning unknown → **[M]** measure.
2. Is scaler OD actually enabled at 4K 144/120 (D897 "OD usable" depends on memory BW)? → read 0x03A1 live.
3. Where the firmware measures live frame rate (for the on-screen refresh counter, VCP 0xE022) → input for continuous OD.
4. F11 delta vs F10.

## 7. Live monitor and F11 (2026-12-04)
- **Live unit runs F08** [V]: ISP read of flash 0x0A9E80 = `FW :F08     20211027`, scaler string `GIGABYTE   RTD2718QD` at 0x0A9EB4.
  Bank 0 of the live flash matches neither F10 nor F11 (same code structure, shifted addresses).
- Flash chip [V]: JEDEC `C8 40 16` = GigaDevice, 4 MiB (2^0x16). Firmware image uses the first 1.75 MiB (27 banks); the rest is not yet inspected.
- DDC: M28U on `/dev/i2c-7` (NVIDIA adapter 3), ISP slave 0x4A answers. Dump speed with awto-ddc pacing (20 ms per message): ~1.06 s/KiB at block 128, ~74 min for 4 MiB.
- Tool: `tools/m28u_isp_dump.py` (read-only; SPI opcodes limited to 0x03/0x9F; `--resume` resets the MCU, monitor reboots).
- **F11** [V]: `downloads/GIGABYTE_M28U_F11.zip` sha256 `07ab01f0…10fd` → `firmware/M28U_F11_stock.bin` sha256 `1ff616f5…28d0`, `FW :F11     20221027`.
  Same Smart OD logic as F10 (thresholds 1200/750, gains 0x10/0x94/0x10, table `00 10 08 10 94` at 0D:65A1, function 0D:EE04).
  OD LUTs at 0D:5717 / 0D:5838, byte-identical to F10's.

## 8. Recovery backup (2026-12-04) [V]
- `dumps/M28U_flash_backup_2026-12-04.bin`, 4 MiB, sha256 `a12cb3dcf0dec6f95017eb2cfe7503bec3d81dec47e596e7da760bfc6a94fac7`.
- Two independent full ISP reads (4221 s and 4223 s, block 128) were byte-identical; also matches all earlier partial reads.
- Layout: slot A F08 0x000000-0x1AFFFF; data 0x1B0000-0x1FFFFF (tables x2, settings x2, EDIDs, high-entropy block = per-unit keys [H]); slot B = F10 mod 0x200000-0x3AFFFF. See notes/RE_DUALBANK.md.
- During ISP reads the MCU is halted: picture continues, buttons/OSD and mode changes do not work until resume.

## 9. Live measure probes (2026-12-04, PS5 HDMI 4K, VRR on in PS5 + FreeSync on, 30 fps game)
- `dumps/probe_page16_1.json`: page 0x16 on-line measure **absent on RTD2718QD** [V]: all 0x1600-0x161F read 0, write 0x1601=0xC0 reads back 0, while page-select writes work (page 0x30 reads real data in the same session).
- Page 0x30 off-line measure is **running in continuous mode** [V]: 0x3002 = 0x21 (bit5 conti_start, bit0 start).
  Snapshot: hs = 650, vs = 2250 lines, active V = 2160, active H/2 = 1920.
- Measure clock [V regs, H value]: page 0x40 reg 0x07 = 0x14 (bit4 = M2PLL source, divider 4). With M2PLL 351 MHz (SDK default, [H]) → 87.75 MHz, and 87.75e6/(650·2250) = 60.0 Hz, matching the PS5's 4K60 output. [M] confirm with a second refresh rate.
- `dumps/p30_vrr_1.json`: 22 pops over 20 s (MCU halted, pop = 0x3002|0x40): hs 650 constant, vs 2249/2250/2251 → the block re-measures on every pop [V]; frame rate stayed 60 Hz (30 fps game paced at 60 Hz), so tracking of a *varying* rate is still [M].
- Tools: `tools/m28u_measure_probe.py`, `tools/m28u_p30_sample.py` (guarded write allowlists).

## 10. Combined custom image v1 (2026-12-04)
- Spec `patches/m28u_f11_custom_v1.json` = `cod_f11_v1` (continuous Smart OD, notes/COD_DESIGN.md) + `tcon_f11_v1` (TCON LUT neutralize incl. 17th column, notes/TCON_F11.md), base F11 stock sha `1ff616f5…28d0`.
- Output `build/M28U_F11_custom_v1.bin` sha256 `6d37d8f406150e19934473bc5f4593593a3159193894c11d3b5bdb3ace0c028a`; verify-patch OK; 8 changed regions, 2775 bytes; slot marker `AA 55` at 0xF8FE unchanged.
- Not flashed. Needs: M28U-specific flash writer (notes/RE_FLASHWP.md pending) and owner approval.

## 11. sRGB unlock + custom image v2 (2026-12-04)
- notes/RE_SRGB.md: every sRGB gate is `MOV DPTR,#D121; MOVX; XRL/CJNE A,#5` (9 sites, exhaustive). D121 = picture-mode index written only by the mode-apply routine 14:7B77 [V]; "5 = sRGB" is [H] (fits the OSD order Standard, FPS, RTS/RPG, Movie, Reader, sRGB, Custom1-3 counted from 0 — confirm on hardware).
- `patches/srgb_unlock_f11_v1.json`: 7 operand bytes 05->FF (4 menu-greying gates, 3 value-apply refusals). Deliberately NOT patched: the two forced-value sites 13:FA51 (forces 0 via 0x30DD) and 14:7BA4 (clears D0E9.0) — they change what sRGB mode renders; add only if the owner wants them.
- `patches/m28u_f11_custom_v2.json` = v1 + sRGB unlock → `build/M28U_F11_custom_v2.bin` sha256 `227130b8dc5f339c844af3c0c659b298a53ba59c326af4481f8642f73c5dabf7`, verify-patch OK.

## 12. Flash status registers, live (2026-12-04 night, tools/m28u_flash_status.py, read-only)
- JEDEC `c84016`, **SR1 0xFC** (BP4-0 = 0x1F: whole array protected; **SRP0 = 1**), SR2 0x00 (SRP1 0, QE 0, LB 0, CMP 0), SR3 0x20.
- SRP0=1/SRP1=0 = hardware protection: WRSR only works while WP# is high. Whether WP# is high while the MCU is halted in ISP is [M]: next step is one WREN + WRSR(SR1=0x02) attempt, read back, and restore 0xFC (status register only, no erase).

## 13. ISP write attempt 2026-12-04 09:01 [V]
`tools/m28u_flash_slot.py write 7 build/M28U_F11_custom_v2.bin` (log build/flash-logs/write-1796358687390087082.log):
slot B read back identical to the backup (432/432 sectors), then WREN + WRSR1(0x80) was refused: SR1 read back 0xFE
(WEL=1, BP and SRP0 unchanged). So with the MCU halted in ISP, WP# is low and SRP0=1 locks the status register.
No erase was issued; protection verified 0xFC on cleanup; resume OK. Next: firmware-side update path (RE_FWUPDATE.md).

## 14. WP# released over ISP via reg 0xE3 (P3.2) — 2026-12-04 09:34 [V]
ISP slave register N = MCU register 0xFFNN (0x6F = FF6F isp_en bit 7, 0xEE = FFEE sof_rst bit 1).
0xE3 = MCU_FFE3_PORT3_PIN_REG (SDK RL6410_Series_Mcu.c:487, EMCU ISP page; regdb p3[7:0] RW, reset 0xFF).
`tools/m28u_wp_probe.py read 7`: E3 = 0xA8 (P3.2 = 0) with the MCU halted.
`tools/m28u_wp_probe.py same-sr 7`: E3 <- 0xAC (read back 0xAC), WREN + WRSR1(0xFC) -> SR1 0xFC with WEL clear
(accepted; at 09:01 the same frame without P3.2 left 0xFE). E3 restored 0xA8, final SR1 0xFC. Logs:
build/flash-logs/wp-probe-*-17963624*.log. So P3.2 is the WP# net [V]. tools/m28u_flash_slot.py now raises it
before unprotect and restores it after the protection read-back.

## 15. Custom F11 v2 flashed to slot B — 2026-12-04 [V]
`tools/m28u_flash_slot.py write 7 build/M28U_F11_custom_v2.bin` 09:36-13:39 (log build/flash-logs/write-1796362591775903101.log):
P3.2 raised, SR1 0xFC -> 0x80, marker sector erased first, 334 sectors erased/programmed/verified, marker AA 55 committed last,
SR1 restored 0xFC, P3 restored 0xA8. 97 sectors (0x34F000-0x3AF000) unchanged. Monitor rebooted into slot B, DP-2 relinked,
DDC/CI answers (VCP 0x10 = 100/100, VCP 0xC9 = 0.1). `resume-check` 13:40-14:10: slot B SHA-256
227130b8dc5f339c844af3c0c659b298a53ba59c326af4481f8642f73c5dabf7 == image. Hardware behaviour tests: COD_VALIDATION.md.

## 16. v3 curve flashed — 2026-12-04 17:07 [V]
Curve nodes 60 Hz 0x00 -> 144 Hz 0x08 (from RTINGS per-mode tables: Picture Quality 0x08 beats Balance 0x10 at every
rate; scaler OD adds overshoot for <0.4 ms). Image build/M28U_F11_custom_v3.bin sha 56a7d611…, differs from v2 only at
14:DE02-DE40 (flash sector 0x34D000). `write 7 v3 --before v2 --changed-only`: marker sector + 0x34D000 erased,
programmed, verified; marker AA 55 last; SR1 restored 0xFC. Log build/flash-logs/write-1796389627891285908.log.
Note: a first attempt at 17:06 with DP-2 in DPMS standby read slot B as 00 and aborted before any write — ISP reads
are invalid while the monitor sleeps; keep it awake for any ISP session.

## 17. v3b A/B (stock TCON OD) — no effect on strobe crosstalk (2026-12-04)
- [V] v3b (patches/m28u_f11_custom_v3b_stocktcon.json = v3 minus the 3 tcon_f11_v1 entries, sha a8f6db8e…) flashed 17:58,
  4 sectors, marker AA 55, SR1 0xFC restored (build/flash-logs/write-1796392550480942651.log).
- [V, owner's eyes] Aim Stabilizer Sync crosstalk (doubled UFO) "still really bad" with the stock TCON LUT, so the neutral
  TCON LUT is not the cause.
- [V] Reverted to v3 18:05 with `--changed-only --before v3b` (write-1796392941978281061.log), protection 0xFC restored,
  DDC/CI answers afterwards.
- [H] Remaining suspects: scaler OD strength while strobing (v3 Smart OD curve is gentler than stock), VRR strobing at
  low rates, or the stock strobe phase/width itself. Next test: fixed 120 Hz, VRR off, Overdrive Off/Balance/Speed.
- [V, owner's eyes, 2026-12-04 ~18:20] On v3: turning VRR off in niri did not change the doubling; turning **AMD FreeSync
  Premium off in the OSD** removed it. So the crosstalk comes from the monitor's strobe behaviour in its FreeSync mode,
  not from TCON OD or the Smart OD curve. [H] In FreeSync mode the firmware times the strobe for variable frame lengths
  (RTINGS: strobes down to 60 Hz with VRR), which lands the flash while the panel is still transitioning.

## 18. v4: Super Resolution unlocked in sRGB (2026-12-04 18:31)
- [V] RE_SRGB2.md (DeepSeek, branch re-srgb2): Super Resolution (picture-page item 0x08) is greyed iff D121==5 OR D0F1==4;
  v3 only neutralised the D121 half. Bytes checked by hand against custom_v3 before building.
- [V] v4 = v3 + 5 bytes: 03:9CF9/9CFA 9E70 -> 9F64 (item 0x08 predicate -> enabled stub), 14:A4CB/A4EF/A504 04 -> FF
  (D0F1==4 value refusals). patches/m28u_f11_custom_v4.json, build/M28U_F11_custom_v4.bin sha 7784ac12…
- [V] Flashed with `--changed-only --before v3`: 3 sectors, marker AA 55, SR1 0xFC restored, DDC/CI answers.
- Held back: Display Mode (item 0x0B). Its grey condition has no sRGB term (carry(04:E019) OR D143==2), so forcing it
  on would also bypass whatever interlock greys it (HDR / PIP / FreeSync are [H]). Needs an owner check of when it is grey.
- [V, owner] v4: Super Resolution is selectable in sRGB. Display Mode is grey only while OSD FreeSync is on, in any picture
  mode, so its lock is a FreeSync interlock (one of the carry(04:E019) flags), not sRGB. Left as stock; owner does not use it.

## 19. Strobe crosstalk with FreeSync on: no safe firmware fix found (2026-12-04)
- RE_STROBE.md (DeepSeek, branch re-strobe, b47730b). [V] Aim Stabilizer = picture-page item 0x07 (label from D11E.0);
  FreeSync state = carry(04:E019), read at 12 sites. [V] The only FreeSync-gated numbers: 14:BBC9 -> D6FB = 0/100 (a
  one-shot correction consumed at 0C:CA76) and a constant at 0D:FE25 with no caller found. [V by parent] 14:BBC9 bytes.
- Not found: the register that times the strobe pulse, and the Aim Stabilizer value variable. Without them no patch can
  target the strobe phase. Two one-byte probes (14:BBCC, 0D:FE28 JNC->SJMP) are [H] with no proven link to the backlight.
- Decision: not flashed. Use Aim Stabilizer with OSD FreeSync off.
