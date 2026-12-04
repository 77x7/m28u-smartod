M28U_F11_smartod_v4.bin:
Stock GIGABYTE M28U F11 with three changes:
- Smart OD scales the scaler overdrive gain with the refresh rate (60 Hz off -> 144 Hz 0x08, linear,
  with hysteresis) instead of switching between 3 fixed levels. Only active when Overdrive = Smart OD.
- The Novatek TCON overdrive tables are set to neutral at panel init (same idea as the F10 TCON mod,
  rewritten for F11), so only the scaler applies overdrive.
- Settings greyed out in sRGB mode (Super Resolution and others) can be changed.
Built from GIGABYTE_M28U_F11.bin (sha256 1ff616f5adcebf5057bd33405709757a68918b3cbfc0fabcad109e8a0a8128d0).

cod:
Source of the Smart OD code (8051 asm, built with sdcc) and the curve (curve.json).
simulate.py runs it in the ucsim 8051 simulator against the real F11 image.

patches:
JSON patch specs. tools/m28u_fw.py patch applies them to the stock F11 file and checks every byte it
replaces, so you can rebuild the .bin yourself and compare the hash.
tcon_f11 is the TCON table code (C, sdcc), placed at 0x14E000 like the F10 mod.

tools:
m28u_isp_dump.py reads the flash over DDC/I2C (ISP, slave 0x4A) on Linux.
m28u_flash_slot.py writes it. Both are hard-wired to my unit (I2C bus, backup hash); read before use.

notes:
Everything I found, with every claim tagged [V] verified or [H] hypothesis. FINDINGS.md is the index.

Sources used:
https://github.com/awto-au/awto-ddc
https://github.com/weimuxing/linsn_2796Code
https://www.rtings.com/monitor/reviews/gigabyte/m28u
The community M28U F10 TCON mod (M28U_F10_mod.bin and its details package)
