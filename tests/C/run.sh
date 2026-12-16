#!/bin/sh
set -eu
mkdir -p build/c
cc -std=c11 -Wall -Wextra -Werror -Ifirmware/bsp -Ishared tests/C/test_usb.c -o build/c/test_usb
build/c/test_usb
