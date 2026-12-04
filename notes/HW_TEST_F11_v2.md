# Hardware test checklist — custom F11 v2 (slot B, flashed 2026-12-04)

Image: build/M28U_F11_custom_v2.bin, SHA-256 227130b8…5dabf7 (read back from the monitor and matched).
Contents: stock F11 + continuous Smart OD (cod_f11_v1) + TCON LUT neutralisation (tcon_f11_v1) + sRGB unlock (7 bytes).

Write down anything odd (photo of the OSD is ideal). Stop at the first failure and report it.

## A. Nothing else broke (about 10 min)
1. OSD opens with the joystick; Information page shows the firmware version (expected: F11).
2. PC over DisplayPort: 4K 144 Hz, VRR on (niri `variable-refresh-rate`), picture stable.
3. PS5 over HDMI: 4K 120 Hz with VRR, HDR on; a streaming app plays (HDCP works).
4. HDR toggle on the PC: picture switches to HDR without flicker or black screen.
5. Picture modes Standard → sRGB → Custom 1 switch without a black frame longer than usual.

## B. sRGB unlock (5 min)
1. Picture Mode = sRGB.
2. Open every Picture/Display row that used to be grey. Each should now be selectable and change the picture.
3. If a row is still grey, or selectable but has no effect, photograph it. That row is gated by something else, or by the two
   "forced" sites (RE_SRGB.md §5); tell me which row.

## C. Continuous Smart OD (15 min)
Only active when Overdrive = **Smart OD**. Use testufo.com (UFO + "Ghosting" test) at the refresh rates below.
1. Overdrive = Smart OD, fixed 144 Hz: compare with Balance — trail should be similar or cleaner, no bright halo.
2. Fixed 60 Hz (set the mode in niri): Smart OD should show **less inverse ghosting** (bright/dark halo behind the UFO) than
   Speed and Balance at 60 Hz.
3. VRR with a frame cap (e.g. testufo at 48, 75, 100 fps): halo should stay small at every rate, with no sudden change in look
   as the rate moves (the old firmware switched bands).
4. Rate each: halo none / slight / strong, trail none / slight / strong. That tells me which end of the curve to retune
   (curve nodes: 48 Hz gain 0x08 → 144 Hz gain 0x10, COD_DESIGN.md).

## D. TCON change (5 min)
1. Overdrive = Off: moving UFO should show plain blur with no overshoot halo at all.

## If something is wrong
- The original firmware is safe: slot A (F08) was never touched, and the full backup is in dumps/ (and your copy).
- Fast fallback (about 1 min, not built yet): erase the AA 55 marker so the monitor boots F08.
- Full fallback: rewrite slot B with the backed-up F10 mod (about 4 h, same procedure). The writer currently expects
  slot B to hold the backup, so this needs a small `--before IMAGE` option first.
