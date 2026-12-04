        .module entry
        .globl _tcon_neutralize

        ; First HOME object at 14:E000. The F11 stub calls this
        ; with the normal foreground IRAM stack already active.
        .area HOME (CODE)
entry:
        ljmp    _tcon_neutralize

        .area TRAMPOLINE (ABS,CODE)
        .org 0xff00
trampoline:
        orl     a,#0x03
        movx    @dptr,a
        push    acc
        push    psw
        ; Above 0x7F on entry, leave the stock stack to the firmware.
        ; Compare after saving two bytes. Keep the stock write on this path.
        mov     a,sp
        clr     c
        subb    a,#0x82
        jnc     restore
        push    dpl
        push    dph
        push    b
        anl     psw,#0xe7
        push    0x00
        push    0x01
        push    0x02
        push    0x03
        push    0x04
        push    0x05
        push    0x06
        push    0x07
        mov     dptr,#0xe000
        lcall   0x0d17
        pop     0x07
        pop     0x06
        pop     0x05
        pop     0x04
        pop     0x03
        pop     0x02
        pop     0x01
        pop     0x00
        pop     b
        pop     dph
        pop     dpl
restore:
        pop     psw
        pop     acc
        ljmp    0xc527
