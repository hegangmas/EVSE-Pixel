#!/bin/sh
set -eu
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
if command -v arm-none-eabi-gcc >/dev/null; then exit 0; fi
if [ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]; then
 echo "Install Arm GNU Toolchain arm-none-eabi 13.3.Rel1 on PATH"; exit 1
fi
mkdir -p .tools
cd .tools
name=arm-gnu-toolchain-13.3.rel1-darwin-arm64-arm-none-eabi
if [ ! -x "$name/bin/arm-none-eabi-gcc" ]; then
 curl -fSL "https://developer.arm.com/-/media/Files/downloads/gnu/13.3.rel1/binrel/$name.tar.xz" -o "$name.tar.xz"
 echo "fb6921db95d345dc7e5e487dd43b745e3a5b4d5c0c7ca4f707347148760317b4  $name.tar.xz" | shasum -a 256 -c -
 tar xf "$name.tar.xz"
fi
