# F11 continuous Smart OD verification

Working directory `~/Projects/m28u-cod`. The branch was brought up to
the current `master`, `c822a048f5ce4d4a519e04c2f8ed6354d2c2301a`, before
verification. The output image and all assembler and simulator intermediates
are under `/tmp/m28u-cod-f11-verify`.

## Commands and final output

```text
$ python3 -I cod/build.py ~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin /tmp/m28u-cod-f11-verify patches/cod_f11_v1.json
exit 0
00:E1FA    3 B  Redirect main-loop timer call to the trampoline
00:FE38   36 B  Run stock timer first, then dispatch continuous Smart OD
14:BFDE  552 B  Guard, latch, and update the Smart OD gain
14:DE00   66 B  Versioned interpolation nodes and their hysteresis thresholds
Spec written to patches/cod_f11_v1.json

$ python3 -I cod/simulate.py ~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin /tmp/m28u-cod-f11-verify
exit 0
Commit IRQ mask: 173 classic machine cycles
135 v1 curve and 5 retuned scenarios passed, including gain/pop watchpoints
Maximum hook stack growth 28 bytes, from SP 0x57 to 0x73
Maximum simulated hook path 896 classic machine cycles (timer shim included)
Trace /tmp/m28u-cod-f11-verify/sim.log

$ python3 -I tools/m28u_fw.py patch ~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin /tmp/m28u-cod-f11-verify/M28U_F11_cod.bin patches/cod_f11_v1.json
exit 0
  patch[1]  00:FE38  36 bytes  Run stock timer first, then dispatch continuous Smart OD
  patch[2]  14:BFDE  552 bytes  Guard, latch, and update the Smart OD gain
  patch[3]  14:DE00  66 bytes  Versioned interpolation nodes and their hysteresis thresholds
sha256: b2c9ec7c7d189cc63c1f70931930344adcc4c79e439aa74ff61355b2dd1f2459
re-verify: only spec ranges changed

$ python3 -I tools/m28u_fw.py verify-patch ~/Projects/m28u-smartod/firmware/M28U_F11_stock.bin /tmp/m28u-cod-f11-verify/M28U_F11_cod.bin patches/cod_f11_v1.json
exit 0
  patch[1]  00:FE38  36 bytes  Run stock timer first, then dispatch continuous Smart OD
  patch[2]  14:BFDE  552 bytes  Guard, latch, and update the Smart OD gain
  patch[3]  14:DE00  66 bytes  Versioned interpolation nodes and their hysteresis thresholds
sha256: b2c9ec7c7d189cc63c1f70931930344adcc4c79e439aa74ff61355b2dd1f2459
verify-patch: OK (output matches spec result exactly)

$ ln -s ~/Projects/m28u-smartod/firmware firmware
$ trap 'unlink firmware' EXIT
$ python3 -I -m unittest discover -s tests
exit 0
.......................................
----------------------------------------------------------------------
Ran 39 tests in 1.679s

OK
```

The fixture link supplies the ignored F10 inputs that the separate worktree
lacks. The initial suite run without it stopped at `M28UTests.setUpClass`
with `FileNotFoundError`. The 39-test suite passed with the link in place.
After tightening the queued-state guard, the hardware-independent build,
simulator and image checks ran again. The repository tools and suite files
were identical for both revisions.

## Disassembly from the patched image

```text
00:E1F7  120fa7     LCALL 0x0FA7
00:E1FA  12fe38     LCALL 0xFE38
00:E1FD  120fb3     LCALL 0x0FB3
00:E200  120fb9     LCALL 0x0FB9
00:E203  120fbf     LCALL 0x0FBF
00:FE38  120fad     LCALL 0x0FAD
00:FE3B  c0e0       PUSH ACC
00:FE3D  c082       PUSH DPL
00:FE3F  c083       PUSH DPH
00:FE41  90d0f3     MOV DPTR,#0xD0F3
00:FE44  e0         MOVX A,@DPTR
00:FE45  5407       ANL A,#0x07
00:FE47  6401       XRL A,#0x01
00:FE49  700a       JNZ 0xFE55
00:FE4B  c000       PUSH 0x00
00:FE4D  90bfde     MOV DPTR,#0xBFDE
00:FE50  120d17     LCALL 0x0D17
00:FE53  d000       POP 0x00
00:FE55  d083       POP DPH
00:FE57  d082       POP DPL
00:FE59  d0e0       POP ACC
00:FE5B  22         RET
14:BFDE  c0d0       PUSH PSW
14:BFE0  c0f0       PUSH B
14:BFE2  c001       PUSH 0x01
14:BFE4  c002       PUSH 0x02
14:BFE6  c003       PUSH 0x03
14:BFE8  c004       PUSH 0x04
14:BFEA  c005       PUSH 0x05
14:BFEC  c006       PUSH 0x06
14:BFEE  c007       PUSH 0x07
14:BFF0  12c0e8     LCALL 0xC0E8
14:BFF3  5003       JNC 0xBFF8
14:BFF5  02c0d5     LJMP 0xC0D5
14:BFF8  10af03     JBC IE.7,0xBFFE
14:BFFB  02c0d5     LJMP 0xC0D5
14:BFFE  12c0e8     LCALL 0xC0E8
14:C001  4031       JC 0xC034
14:C003  4440       ORL A,#0x40
14:C005  f0         MOVX @DPTR,A
14:C006  12c13a     LCALL 0xC13A
14:C009  4029       JC 0xC034
14:C00B  903000     MOV DPTR,#0x3000
14:C00E  e0         MOVX A,@DPTR
14:C00F  548f       ANL A,#0x8F
```

Disassembly commands, each exit 0

```sh
python3 -I tools/dis8051.py /tmp/m28u-cod-f11-verify/M28U_F11_cod.bin 0x00 E1F7 5
python3 -I tools/dis8051.py /tmp/m28u-cod-f11-verify/M28U_F11_cod.bin 0x00 FE38 17
python3 -I tools/dis8051.py /tmp/m28u-cod-f11-verify/M28U_F11_cod.bin 0x14 BFDE 23
```

The full simulator transcripts are `/tmp/m28u-cod-f11-verify/sim.log` and
`/tmp/m28u-cod-f11-verify/sim-retuned.log`. The linked assembler listing is
`/tmp/m28u-cod-f11-verify/cod_f11.rst`.
