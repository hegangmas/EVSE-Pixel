#!/bin/sh
set -eu
mkdir -p build/c
cc -std=c11 -Wall -Wextra -Werror -Ifirmware/bsp -Ishared tests/usb/test_usb.c -o build/c/test_usb
build/c/test_usb
cc -std=c11 -Wall -Wextra -Werror -Ifirmware/bsp -Ishared tests/usb/registers.c -o build/c/registers
build/c/registers
if cc -std=c11 -DUSB_PRODUCTION -Ifirmware/bsp -Ishared -c tests/usb/registers.c -o build/c/rejected.o 2>build/c/id.log; then
    echo "Production accepted missing IDs"; exit 1
fi
grep -q 'Supply an assigned' build/c/id.log
cc -std=c11 -DUSB_PRODUCTION -DUSB_VID=123 -DUSB_PID=456 -Ifirmware/bsp -Ishared -c tests/usb/registers.c -o build/c/ids.o
cc -std=c11 -Wall -Wextra -Werror -DPIXEL_GPIO_VBUS -Ifirmware/bsp -Ishared tests/usb/registers.c -o build/c/gpio
build/c/gpio
