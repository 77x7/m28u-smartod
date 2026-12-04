#!/usr/bin/env python3
"""Minimal 8051 disassembler for banked Realtek scaler images.

Usage: dis8051.py IMAGE BANK START_ADDR [COUNT]
  BANK: 64 KiB bank index (file offset = BANK*0x10000 + addr)
  START_ADDR: 16-bit code address inside the bank (hex)
"""
import sys

# (mnemonic, length, operand format)
# operand tokens: a8 = direct addr, i8 = #imm8, i16 = #imm16, r8 = rel, a11 = ajmp/acall, a16 = ljmp/lcall, b = bit
OPS = {}
def op(code, mnem, ln, fmt=''):
    OPS[code] = (mnem, ln, fmt)

op(0x00,'NOP',1)
for i in range(8):
    op(0x01 + i*0x20, 'AJMP', 2, 'a11')
    op(0x11 + i*0x20, 'ACALL', 2, 'a11')
op(0x02,'LJMP',3,'a16'); op(0x03,'RR A',1); op(0x04,'INC A',1); op(0x05,'INC',2,'a8')
op(0x06,'INC @R0',1); op(0x07,'INC @R1',1)
for r in range(8): op(0x08+r,'INC R%d'%r,1)
op(0x10,'JBC',3,'b,r8'); op(0x12,'LCALL',3,'a16'); op(0x13,'RRC A',1); op(0x14,'DEC A',1)
op(0x15,'DEC',2,'a8'); op(0x16,'DEC @R0',1); op(0x17,'DEC @R1',1)
for r in range(8): op(0x18+r,'DEC R%d'%r,1)
op(0x20,'JB',3,'b,r8'); op(0x22,'RET',1); op(0x23,'RL A',1); op(0x24,'ADD A,',2,'i8')
op(0x25,'ADD A,',2,'a8'); op(0x26,'ADD A,@R0',1); op(0x27,'ADD A,@R1',1)
for r in range(8): op(0x28+r,'ADD A,R%d'%r,1)
op(0x30,'JNB',3,'b,r8'); op(0x32,'RETI',1); op(0x33,'RLC A',1); op(0x34,'ADDC A,',2,'i8')
op(0x35,'ADDC A,',2,'a8'); op(0x36,'ADDC A,@R0',1); op(0x37,'ADDC A,@R1',1)
for r in range(8): op(0x38+r,'ADDC A,R%d'%r,1)
op(0x40,'JC',2,'r8'); op(0x42,'ORL',2,'a8,A'); op(0x43,'ORL',3,'a8,i8'); op(0x44,'ORL A,',2,'i8')
op(0x45,'ORL A,',2,'a8'); op(0x46,'ORL A,@R0',1); op(0x47,'ORL A,@R1',1)
for r in range(8): op(0x48+r,'ORL A,R%d'%r,1)
op(0x50,'JNC',2,'r8'); op(0x52,'ANL',2,'a8,A'); op(0x53,'ANL',3,'a8,i8'); op(0x54,'ANL A,',2,'i8')
op(0x55,'ANL A,',2,'a8'); op(0x56,'ANL A,@R0',1); op(0x57,'ANL A,@R1',1)
for r in range(8): op(0x58+r,'ANL A,R%d'%r,1)
op(0x60,'JZ',2,'r8'); op(0x62,'XRL',2,'a8,A'); op(0x63,'XRL',3,'a8,i8'); op(0x64,'XRL A,',2,'i8')
op(0x65,'XRL A,',2,'a8'); op(0x66,'XRL A,@R0',1); op(0x67,'XRL A,@R1',1)
for r in range(8): op(0x68+r,'XRL A,R%d'%r,1)
op(0x70,'JNZ',2,'r8'); op(0x72,'ORL C,',2,'b'); op(0x73,'JMP @A+DPTR',1); op(0x74,'MOV A,',2,'i8')
op(0x75,'MOV',3,'a8,i8'); op(0x76,'MOV @R0,',2,'i8'); op(0x77,'MOV @R1,',2,'i8')
for r in range(8): op(0x78+r,'MOV R%d,'%r,2,'i8')
op(0x80,'SJMP',2,'r8'); op(0x82,'ANL C,',2,'b'); op(0x83,'MOVC A,@A+PC',1); op(0x84,'DIV AB',1)
op(0x85,'MOV',3,'a8src,a8dst'); op(0x86,'MOV',2,'a8,@R0'); op(0x87,'MOV',2,'a8,@R1')
for r in range(8): op(0x88+r,'MOV',2,'a8,R%d'%r)
op(0x90,'MOV DPTR,',3,'i16'); op(0x92,'MOV',2,'b,C'); op(0x93,'MOVC A,@A+DPTR',1)
op(0x94,'SUBB A,',2,'i8'); op(0x95,'SUBB A,',2,'a8'); op(0x96,'SUBB A,@R0',1); op(0x97,'SUBB A,@R1',1)
for r in range(8): op(0x98+r,'SUBB A,R%d'%r,1)
op(0xA0,'ORL C,/',2,'b'); op(0xA2,'MOV C,',2,'b'); op(0xA3,'INC DPTR',1); op(0xA4,'MUL AB',1)
op(0xA5,'DB A5',1); op(0xA6,'MOV @R0,',2,'a8'); op(0xA7,'MOV @R1,',2,'a8')
for r in range(8): op(0xA8+r,'MOV R%d,'%r,2,'a8')
op(0xB0,'ANL C,/',2,'b'); op(0xB2,'CPL',2,'b'); op(0xB3,'CPL C',1)
op(0xB4,'CJNE A,',3,'i8,r8'); op(0xB5,'CJNE A,',3,'a8,r8'); op(0xB6,'CJNE @R0,',3,'i8,r8'); op(0xB7,'CJNE @R1,',3,'i8,r8')
for r in range(8): op(0xB8+r,'CJNE R%d,'%r,3,'i8,r8')
op(0xC0,'PUSH',2,'a8'); op(0xC2,'CLR',2,'b'); op(0xC3,'CLR C',1); op(0xC4,'SWAP A',1)
op(0xC5,'XCH A,',2,'a8'); op(0xC6,'XCH A,@R0',1); op(0xC7,'XCH A,@R1',1)
for r in range(8): op(0xC8+r,'XCH A,R%d'%r,1)
op(0xD0,'POP',2,'a8'); op(0xD2,'SETB',2,'b'); op(0xD3,'SETB C',1); op(0xD4,'DA A',1)
op(0xD5,'DJNZ',3,'a8,r8'); op(0xD6,'XCHD A,@R0',1); op(0xD7,'XCHD A,@R1',1)
for r in range(8): op(0xD8+r,'DJNZ R%d,'%r,2,'r8')
op(0xE0,'MOVX A,@DPTR',1); op(0xE2,'MOVX A,@R0',1); op(0xE3,'MOVX A,@R1',1); op(0xE4,'CLR A',1)
op(0xE5,'MOV A,',2,'a8'); op(0xE6,'MOV A,@R0',1); op(0xE7,'MOV A,@R1',1)
for r in range(8): op(0xE8+r,'MOV A,R%d'%r,1)
op(0xF0,'MOVX @DPTR,A',1); op(0xF2,'MOVX @R0,A',1); op(0xF3,'MOVX @R1,A',1); op(0xF4,'CPL A',1)
op(0xF5,'MOV',2,'a8,A'); op(0xF6,'MOV @R0,A',1); op(0xF7,'MOV @R1,A',1)
for r in range(8): op(0xF8+r,'MOV R%d,A'%r,1)

SFR = {0x80:'P0',0x81:'SP',0x82:'DPL',0x83:'DPH',0x87:'PCON',0x88:'TCON',0x89:'TMOD',0x8A:'TL0',
       0x8C:'TH0',0x90:'P1',0x98:'SCON',0x99:'SBUF',0xA0:'P2',0xA8:'IE',0xB0:'P3',0xB8:'IP',
       0xD0:'PSW',0xE0:'ACC',0xF0:'B'}

def name(a):
    return SFR.get(a, '0x%02X' % a)

def dis(img, bank, addr, count):
    base = bank * 0x10000
    out = []
    for _ in range(count):
        if addr > 0xFFFF:
            break
        b = img[base + addr]
        mnem, ln, fmt = OPS.get(b, ('DB 0x%02X' % b, 1, ''))
        raw = img[base + addr: base + addr + ln]
        nxt = addr + ln
        ops = []
        p = 1
        for tok in [t for t in fmt.split(',') if t]:
            if tok == 'a8':
                ops.append(name(raw[p])); p += 1
            elif tok == 'a8src':
                src = raw[p]; dst = raw[p + 1]; ops = [name(dst), name(src)]; p += 2
            elif tok == 'a8dst':
                pass
            elif tok == 'i8':
                ops.append('#0x%02X' % raw[p]); p += 1
            elif tok == 'i16':
                ops.append('#0x%04X' % ((raw[p] << 8) | raw[p + 1])); p += 2
            elif tok == 'r8':
                rel = raw[p] - 256 if raw[p] > 127 else raw[p]
                ops.append('0x%04X' % ((nxt + rel) & 0xFFFF)); p += 1
            elif tok == 'a11':
                ops.append('0x%04X' % ((nxt & 0xF800) | ((b >> 5) << 8) | raw[p])); p += 1
            elif tok == 'a16':
                ops.append('0x%04X' % ((raw[p] << 8) | raw[p + 1])); p += 2
            elif tok == 'b':
                bit = raw[p]; p += 1
                ops.append(('%d.%d' % (0x20 + bit // 8, bit % 8)) if bit < 0x80 else ('%s.%d' % (name(bit & 0xF8), bit & 7)))
            else:
                ops.append(tok)
        sep = '' if mnem.endswith((',', '/')) else ' '
        txt = mnem + (sep + ','.join(ops) if ops else '')
        out.append('%02X:%04X  %-10s %s' % (bank, addr, raw.hex(), txt))
        addr = nxt
    return out

if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    bank = int(sys.argv[2], 0)
    start = int(sys.argv[3], 16)
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 40
    print('\n'.join(dis(img, bank, start, count)))
