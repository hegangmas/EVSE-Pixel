#!/bin/sh
set -eu
mkdir -p build/b
cc -std=c11 -Wall -Wextra -Werror -Ifirmware/bsp -Ishared firmware/drivers/is31/is31.c tests/is31/test_is31.c -o build/b/test_is31
build/b/test_is31
