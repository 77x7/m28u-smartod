// ==== FUN_CODE_fea5 @ CODE:fea5 body=CODE:fea5-CODE:fead

void FUN_CODE_fea5(void)

{
  char cVar1;
  
  cVar1 = func_0xe980();
  if (cVar1 == '\0') {
    return;
  }
  return;
}


// ==== FUN_CODE_edec @ CODE:edec body=CODE:edec-CODE:ee5f

char FUN_CODE_edec(void)

{
  char cVar1;
  byte bVar2;
  
  func_0x3759(0xd6,0x89,0x65,0xff,0xc9,1,0,5);
  cVar1 = func_0xe980();
  if (cVar1 != '\x01') {
    if ((bEXTMEMd0e9 & 1) != 0) {
      cVar1 = func_0xe980();
      if (cVar1 == '\x04') {
        return '\x04';
      }
    }
    bVar2 = func_0xe980();
    return *(char *)CONCAT11(-0x37 - (((0x29 < bVar2) << 7) >> 7),bVar2 - 0x2a);
  }
  func_0x3fe3(0xdb,0xc9,1,0,0,0x1c);
  func_0x2d47(0xdb,0xc9,1,0);
  bVar2 = 4 - (((bEXTMEMc9ea < 0xb0) << 7) >> 7);
  if (bVar2 <= bEXTMEMc9e9) {
    return bEXTMEMc9e9 - bVar2;
  }
  bVar2 = 2 - (((bEXTMEMc9ea < 0xee) << 7) >> 7);
  cVar1 = bEXTMEMc9e9 - bVar2;
  if (bEXTMEMc9e9 < bVar2) {
    return cVar1;
  }
  return cVar1;
}


// ==== FUN_CODE_fed6 @ CODE:fed6 body=CODE:fed6-CODE:fedb

undefined1 FUN_CODE_fed6(void)

{
  return uEXTMEMffff;
}


// ==== FUN_CODE_fe36 @ CODE:fe36 body=CODE:fe36-CODE:fe46

void FUN_CODE_fe36(void)

{
  char in_PSW;
  undefined2 uVar1;
  
  func_0x2d41();
  if (in_PSW < '\0') {
    uVar1 = 0x5944;
  }
  else {
    uVar1 = 0x5941;
  }
  func_0xe95b(uVar1);
  return;
}


