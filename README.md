# M28U Smart OD

Custom firmware patches for the **Gigabyte M28U** monitor (Realtek RTD2718QD scaler, Novatek TCONs), built by
reverse engineering the stock F11 firmware. Not affiliated with or endorsed by Gigabyte.

## Download

**[Releases](https://github.com/77x7/m28u-smartod/releases/latest)**, packaged like the community F10 TCON mod:

- `M28U_F11_smartod_v4.zip`: the firmware, `M28U_F11_smartod_v4.bin` (same 1,769,472-byte format as Gigabyte's
  `GIGABYTE_M28U_F11.bin`). SHA-256 of the .bin: `7784ac12b99d37f91d47baf0616216555a5043ca628ec7e0dad5bb579c1ae71d`.
- `m28u_smartod_details.zip`: source, patch specs, tools and notes, with a `README.txt`.

Gigabyte's **OSD Sidekick** firmware update (monitor's USB upstream cable connected, pick the .bin) is the official
way to load a .bin in this format, and the way I expect it to be flashed. To go back, flash Gigabyte's own F11.

> **Warning.** Flashing modified monitor firmware can brick the monitor and voids the warranty. This image was built
> and tested on **one unit**, flashed over DDC with the tools below, **not through OSD Sidekick**, so the OSD Sidekick
> route is untested with this file. What is known: the image has the same size and layout as Gigabyte's F11, and the
> F10 mod changed code bytes the same way without any checksum fix-up. Use at your own risk.

## What v4 changes

| Change | What it does | Evidence |
|---|---|---|
| Continuous Smart OD | Stock Smart OD switches between 3 fixed overdrive levels by the *nominal* refresh rate (≥120 Hz light, 75–119 Hz Speed, <75 Hz light). v4 interpolates the scaler overdrive gain from the refresh rate: 60 Hz → off, 144 Hz → 0x08, linear in between, with hysteresis. The curve follows RTINGS' per-mode measurements, where the lighter modes have the least overshoot at every rate. | `cod/`, `notes/COD_DESIGN.md`, `notes/COD_VALIDATION.md` |
| Neutral TCON overdrive | The Novatek TCONs run their own 17×17 overdrive table on top of the scaler's. v4 loads a neutral table at panel init, so overdrive is controlled only by the scaler. | `patches/tcon_f11/`, `notes/TCON_F11.md` |
| sRGB unlock | In sRGB mode, Super Resolution and the other picture settings that stock greys out become selectable. The sRGB colour mode itself is unchanged. | `notes/RE_SRGB.md`, `notes/RE_SRGB2.md` |

## Findings that need no firmware

- **Aim Stabilizer Sync (strobing) shows strong double images when the OSD's AMD FreeSync Premium is on**, even at a
  fixed 144 Hz with VRR off on the PC. With FreeSync off in the OSD the doubling goes away. The firmware's strobe
  timing code was not located, so no fix is offered (`notes/RE_STROBE.md`). Use Aim Stabilizer with FreeSync off.
- **Display Mode** greys out whenever FreeSync is on, in every picture mode. That is a FreeSync interlock, not an sRGB
  lock, so v4 leaves it as stock.
- Swapping the stock TCON overdrive table back in (image v3b) did not reduce strobe crosstalk.

## Building an image

You need the stock **F11** firmware from Gigabyte's M28U support page. The patch specs check its SHA-256
(`1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0`) and every byte they replace, so a wrong input
is refused, and you can check that the result matches the released .bin.

```sh
python3 -I tools/m28u_fw.py patch firmware/M28U_F11_stock.bin build/M28U_F11_custom_v4.bin patches/m28u_f11_custom_v4.json
# expected output image SHA-256: 7784ac12b99d37f91d47baf0616216555a5043ca628ec7e0dad5bb579c1ae71d
python3 -I -m unittest discover -s tests   # tests that need firmware images in firmware/ skip or error without them
```

The Smart OD curve lives in `cod/curve.json`; `cod/build.py` regenerates the patch spec from it. `cod/simulate.py`
runs the patched code in an 8051 simulator (`sdcc-ucsim_51`).

## Flashing over DDC (advanced, Linux)

The test unit's 4 MiB flash (GD25Q32C) holds two images: slot A (F08) at 0x000000 and slot B at 0x200000, which slot A
boots when flash 0x20F8FE = `AA 55`. Slot B already held a community TCON mod; the custom image replaces slot B and
never touches slot A. **A unit that was never modded may not have this layout.** Check yours with a full read-only dump
first (`notes/RE_DUALBANK.md`, `notes/RE_BOOTSLOT.md`).

Tools (Linux, `i2c-dev`, monitor on DisplayPort):

- `tools/m28u_isp_dump.py`: read-only flash dump over DDC ISP (I²C 0x4A). About 70 min for 4 MiB.
- `tools/m28u_flash_slot.py`: writes slot B. Before writing it checks the JEDEC ID, the protection status and the
  backup file, and `--changed-only` rewrites only the sectors that differ (about 2 minutes). Live write protection is
  SR1 = 0xFC with WP# held low; the tool raises WP# through the MCU's P3.2 pin while the MCU is halted, then restores
  everything (`notes/RE_FLASHWP.md`, FINDINGS §13–14).
- Both need [awto-ddc](https://github.com/awto-au/awto-ddc) checked out at `tools/awto-ddc`.

Unit-specific constants you **must** change for another monitor: `TARGET_BUS` (I²C bus, 7 here) and `BACKUP_NAME` /
`BACKUP_SHA` in `tools/m28u_flash_slot.py`.

Hard-won gotchas:

- Keep the monitor **awake** during any ISP session. ISP reads return `00` in DPMS standby. If the ISP resume (which
  resets the scaler) happens while the PC has the monitor powered off, the monitor drops the DisplayPort link and only
  a button press brings it back. Blank it with a black fullscreen window instead.
- An NVIDIA I²C adapter needs about 20 ms of pacing between messages; reads run at roughly 1 KB/s.

Recovery: slot A is never written, and clearing the slot B marker makes the monitor boot slot A.

## Notes

`notes/FINDINGS.md` is the running ledger. Every claim is tagged **[V]** (verified from bytes or on hardware),
**[H]** (hypothesis) or **[M]** (needs measurement). Reverse-engineering notes for each topic are in `notes/RE_*.md`.

## Credits

- The anonymous author of the community M28U F10 TCON mod. Their TCON table dump and write method are the basis of
  the TCON work.
- [RTINGS](https://www.rtings.com/monitor/reviews/gigabyte/m28u) for the per-mode response-time measurements behind
  the curve.
- [awto-ddc](https://github.com/awto-au/awto-ddc) (DDC/ISP access),
  [linsn_2796Code](https://github.com/weimuxing/linsn_2796Code) (Realtek SDK reference),
  [gbmonctl](https://github.com/kelvie/gbmonctl).

## License

MIT for the code and notes in this repository (see `LICENSE`). Gigabyte's firmware is not included and remains
theirs.
