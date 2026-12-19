#!/bin/sh
set -eu
export PATH="$PWD/.venv/bin:$(echo "$PWD"/.tools/arm-*/bin):$PATH"
cmake -S tests/bsp -B build/a -G Ninja -DCMAKE_TOOLCHAIN_FILE="$PWD/tools/arm.cmake"
cmake --build build/a
arm-none-eabi-objcopy -O binary build/a/minimal.elf build/a/minimal.bin
python3 - <<'PY'
import struct,subprocess
v=struct.unpack_from('<128I',open('build/a/minimal.bin','rb').read())
symbols={a[2]:int(a[0],16) for l in subprocess.check_output(['arm-none-eabi-nm','build/a/minimal.elf'],text=True).splitlines() if len(a:=l.split())==3}
assert v[0]==0x20018000
for i,k in [(1,'Reset_Handler'),(15,'SysTick_Handler'),(83,'USBFS_IRQHandler')]:
    assert v[i]==symbols[k]|1
assert v[15]!=v[2]
PY
cp third_party/gd32/include/gd32f30x.h build/a/
cc -std=c11 -DGD32F30X_CL -Ibuild/a -Itests/bsp/mock -Ifirmware/platform -Ishared -Ithird_party/gd32/include tests/bsp/registers.c -o build/a/registers
build/a/registers
echo "A vectors and register tests passed"
