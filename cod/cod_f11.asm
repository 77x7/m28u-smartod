; M28U F11 continuous Smart OD. ASxxxx 8051, absolute CODE only.
.module cod_f11

acc_sfr = 0xe0
acc0    = 0xe0
acc7    = 0xe7
b_sfr   = 0xf0
dpl_sfr = 0x82
dph_sfr = 0x83
psw_sfr = 0xd0
ea      = 0xaf

od_control     = 0x03a1
od_gain        = 0x03a3
od_mode        = 0xd0f3
region_count   = 0xd8db
system_state   = 0xd8e0
region_events  = 0xd860
region_state   = 0xd861
region_action  = 0xd862
pending_reset  = 0xd509
measure_select = 0x3000
measure_power  = 0x3001
measure_ctl    = 0x3002
measure_error  = 0x3003
measure_hs     = 0x3005
measure_vs     = 0x3008
pll_enable     = 0x0158
measure_clock  = 0x4007

.area COD (ABS,CODE)
.org 0xe1fa
    lcall trampoline

.org 0xfe38
trampoline:
    lcall 0x0fad            ; stock SysTimerHandler, before any COD work
    push acc_sfr
    push dpl_sfr
    push dph_sfr
    mov  dptr,#od_mode
    movx a,@dptr
    anl  a,#7
    xrl  a,#1
    jnz  trampoline_return
    push 0x00              ; stock bank switch clobbers mainline R0
    mov  dptr,#cod_entry
    lcall 0x0d17           ; Keil bank 0x14, returns via common bank-0 selector
    pop  0x00
trampoline_return:
    pop  dph_sfr
    pop  dpl_sfr
    pop  acc_sfr
    ret

.org 0xbfde
cod_entry:
    push psw_sfr
    push b_sfr
    push 0x01
    push 0x02
    push 0x03
    push 0x04
    push 0x05
    push 0x06
    push 0x07

    ; Cheap rejection with interrupts enabled. Repeat checks inside capture.
    lcall guards
    jnc  try_capture
    ljmp done
try_capture:
    jbc  ea,capture_locked
    ljmp done             ; preserve an already-disabled caller
capture_locked:
    lcall guards
    jc   capture_failed
    orl  a,#0x40          ; reproduce stock 12:65CA, preserving start/continuous
pop_write:
    movx @dptr,a
    lcall measure_ready   ; allow bus settling and reject a new measurement error
    jc   capture_failed
    mov  dptr,#measure_select
    movx a,@dptr
    anl  a,#0x8f
    mov  r1,a
    mov  dptr,#measure_hs
    movx a,@dptr
    anl  a,#0x1f
    mov  r3,a
    inc  dptr
    movx a,@dptr
    add  a,#1
    mov  r2,a
    clr  a
    addc a,r3
    mov  r3,a
    mov  dptr,#measure_vs
    movx a,@dptr
    anl  a,#0x3f
    mov  r5,a
    inc  dptr
    movx a,@dptr
    add  a,#1
    mov  r4,a
    clr  a
    addc a,r5
    mov  r5,a
    setb ea
    sjmp validate_sample
capture_failed:
    setb ea
    ljmp done

validate_sample:
    mov  a,r3             ; reject HS < 128 ticks and VS < 200 lines
    jnz  check_vs
    mov  a,r2
    jnb  acc7,bad_sample
check_vs:
    mov  a,r5
    jnz  multiply
    mov  a,r4
    clr  c
    subb a,#200
    jc   bad_sample
multiply:
    push 0x01             ; retain mux and normalized result for the commit check
    push 0x02
    push 0x03
    push 0x04
    push 0x05
    lcall period_product
    mov  a,r7             ; R7:R6:R1:R0 = HS * VS, full precision
    jnz  drop_sample
    clr  c
    mov  a,r0
    subb a,#<period_min
    mov  a,r1
    subb a,#>(period_min)
    mov  a,r6
    subb a,#(period_min >> 16)
    jc   drop_sample
    clr  c
    mov  a,r0
    subb a,#<period_max_excl
    mov  a,r1
    subb a,#>(period_max_excl)
    mov  a,r6
    subb a,#(period_max_excl >> 16)
    jnc  drop_sample
    lcall select_gain     ; R7 = old gain, R6 = proposed gain, C = no change
    jc   drop_sample
    pop  0x05
    pop  0x04
    pop  0x03
    pop  0x02
    pop  0x01
    jbc  ea,commit_locked
    sjmp bad_sample
drop_sample:
    mov  a,0x81
    add  a,#-5
    mov  0x81,a
bad_sample:
    ljmp done

commit_locked:
    lcall guards
    jc   commit_done
    mov  dptr,#measure_select
    movx a,@dptr
    anl  a,#0x8f
    xrl  a,r1
    jnz  commit_done
    ; Verify the same latch is still present after the interruptible arithmetic.
    mov  dptr,#measure_hs
    inc  dptr
    movx a,@dptr
    add  a,#1
    xrl  a,r2
    jnz  commit_done
    mov  dpl_sfr,#<measure_hs
    movx a,@dptr
    anl  a,#0x1f
    addc a,#0
    xrl  a,r3
    jnz  commit_done
    mov  dpl_sfr,#<measure_vs+1
    movx a,@dptr
    add  a,#1
    xrl  a,r4
    jnz  commit_done
    mov  dpl_sfr,#<measure_vs
    movx a,@dptr
    anl  a,#0x3f
    addc a,#0
    xrl  a,r5
    jnz  commit_done
    lcall measure_ready
    jc   commit_done
    mov  dptr,#od_gain
    movx a,@dptr
    xrl  a,r7
    jnz  commit_done       ; stock changed the pending gain since the decision
    mov  a,r6
gain_write:
    movx @dptr,a
commit_done:
    setb ea
done:
    pop  0x07
    pop  0x06
    pop  0x05
    pop  0x04
    pop  0x03
    pop  0x02
    pop  0x01
    pop  b_sfr
    pop  psw_sfr
    ret

; Preserves all Rn. C set rejects. Success returns A=MEAS_CTL1 and DPTR=0x3002.
guards:
    mov  dptr,#od_mode
    movx a,@dptr
    anl  a,#7
    cjne a,#1,guard_failed
    mov  dptr,#od_control
    movx a,@dptr
    anl  a,#0xc8
    cjne a,#0xc8,guard_failed
    mov  dptr,#region_count
    movx a,@dptr
    anl  a,#3
    jnz  guard_failed     ; single displayed region owns the measurement
    mov  dptr,#system_state
    movx a,@dptr
    cjne a,#3,guard_failed ; stock display-check with no queued state
    mov  dptr,#region_events
    movx a,@dptr
    anl  a,#0x0b
    cjne a,#1,guard_failed ; timing confirmed, no timing double check/measure
    inc  dptr
    movx a,@dptr
    cjne a,#4,guard_failed ; region 0 is in stock DISPLAY_STATE_ACTIVE
    inc  dptr
    movx a,@dptr
    jnz  guard_failed     ; no pending region action
    mov  dptr,#pending_reset
    movx a,@dptr
    anl  a,#0xf0
    jnz  guard_failed
    mov  dptr,#pll_enable
    movx a,@dptr
    jnb  acc0,guard_failed
    mov  dptr,#measure_clock
    movx a,@dptr
    anl  a,#0x1f
    cjne a,#0x14,guard_failed
    mov  dptr,#measure_power
    movx a,@dptr
    jb   acc0,guard_failed
measure_ready:
    mov  dptr,#measure_error
    movx a,@dptr
    anl  a,#0xf3          ; all documented error bits, including half timeout
    jnz  guard_failed
    mov  dpl_sfr,#<measure_ctl
    movx a,@dptr
    jb   acc7,guard_failed
    jnb  0xe5,guard_failed ; continuous mode only
    clr  c
    ret
guard_failed:
    setb c
    ret

; Unsigned 16x16 multiplication using the four 8x8 partial products.
period_product:
    mov  a,r2
    mov  b_sfr,r4
    mul  ab
    mov  r0,a
    mov  r1,b_sfr
    mov  a,r3
    mov  b_sfr,r4
    mul  ab
    add  a,r1
    mov  r1,a
    clr  a
    addc a,b_sfr
    mov  r6,a
    mov  a,r2
    mov  b_sfr,r5
    mul  ab
    add  a,r1
    mov  r1,a
    mov  a,r6
    addc a,b_sfr
    mov  r6,a
    clr  a
    addc a,#0
    mov  r7,a
    mov  a,r3
    mov  b_sfr,r5
    mul  ab
    add  a,r6
    mov  r6,a
    mov  a,r7
    addc a,b_sfr
    mov  r7,a
    ret

; Inverse of the linear ROM node interpolation, quantized with hysteresis.
; At most one threshold row in each direction, and one gain count per pass.
select_gain:
    mov  dptr,#curve
    clr  a
    movc a,@a+dptr
    cjne a,#1,no_change
    mov  a,#3
    movc a,@a+dptr
    mov  r2,a             ; minimum = first node gain
    mov  a,#1
    movc a,@a+dptr
    clr  c
    subb a,#2
    jc   no_change
    cjne a,#7,check_node_count
check_node_count:
    jnc  no_change
    rl   a
    add  a,#5
    movc a,@a+dptr
    mov  r3,a             ; maximum = last node gain
    clr  c
    subb a,r2
    jc   no_change
    mov  a,r3
    clr  c
    subb a,#0x41
    jnc  no_change
    mov  dptr,#od_gain
    movx a,@dptr
    mov  r7,a
    clr  c
    subb a,r2
    jc   below_curve
    mov  b_sfr,#6
    mul  ab
    mov  r4,a             ; B:R4 is the row offset for rising from the current gain
    mov  a,r7
    cjne a,0x03,compare_max
    sjmp try_down
compare_max:
    jnc  above_curve
    mov  dptr,#curve_rows
    mov  a,r4
    add  a,dpl_sfr
    mov  dpl_sfr,a        ; curve_rows and row offsets may cross a 256-byte page
    mov  a,b_sfr
    addc a,dph_sfr
    mov  dph_sfr,a
    lcall compare_ticks   ; C set iff ticks < up limit (inclusive max plus one)
    jc   step_up
try_down:
    mov  a,r7
    xrl  a,r2
    jz   no_change
    mov  dptr,#curve_rows-3
    mov  a,r4
    add  a,dpl_sfr
    mov  dpl_sfr,a
    mov  a,b_sfr
    addc a,dph_sfr
    mov  dph_sfr,a
    lcall compare_ticks   ; C clear iff ticks >= down limit
    jc   no_change
    mov  a,r7
    dec  a
    sjmp gain_candidate
step_up:
    mov  a,r7
    inc  a
    sjmp gain_candidate
below_curve:
    mov  a,r2
    sjmp gain_candidate
above_curve:
    mov  a,r3
gain_candidate:
    mov  r6,a
    clr  c
    ret
no_change:
    setb c
    ret

compare_ticks:
    clr  a
    movc a,@a+dptr
    mov  r5,a
    mov  a,r0
    clr  c
    subb a,r5
    inc  dptr
    clr  a
    movc a,@a+dptr
    mov  r5,a
    mov  a,r1
    subb a,r5
    inc  dptr
    clr  a
    movc a,@a+dptr
    mov  r5,a
    mov  a,r6
    subb a,r5
    ret

.org 0xde00
.include "curve.inc"
