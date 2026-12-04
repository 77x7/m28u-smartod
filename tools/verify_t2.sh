#!/bin/sh
# Evidence harness for notes/RE_T2.md. Every command's exit code is recorded.
# Usage: sh tools/verify_t2.sh   (run from the repo root)
IMG=../m28u-smartod/firmware/M28U_F10_stock_from_gzf.bin

d() {
    python3 -I tools/dis8051.py "$@"
}

run() {
    echo "\$ $*"
    "$@"
    echo "exit=$?"
    echo
}

run sha256sum "$IMG"
run d "$IMG" 0 0000 60
run d "$IMG" 0 E230 70
run d "$IMG" 0 538A 80
run d "$IMG" 0x08 CFE6 70
run d "$IMG" 0x13 C438 12
run d "$IMG" 0x13 D860 60
run d "$IMG" 0x13 EB50 70
run d "$IMG" 0x14 9FF0 60
run d "$IMG" 0x13 F998 30
run d "$IMG" 0x13 FBE0 20
run d "$IMG" 0x0C DB7C 25
run d "$IMG" 0x0C E6B0 20
run d "$IMG" 0x0C FEAE 20
run d "$IMG" 0x01 DD73 40
run d "$IMG" 0x12 92DB 60
run grep -c sRGB "$IMG"
run grep -c E022 "$IMG"
