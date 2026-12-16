SHELL := /bin/sh
export PATH := $(CURDIR)/.venv/bin:$(CURDIR)/.tools/arm-gnu-toolchain-13.3.rel1-darwin-arm64-arm-none-eabi/bin:$(PATH)
.PHONY: all setup doctor build sim test check
all: check
setup:
	@set -e; sh tools/setup.sh
doctor:
	@set -e; cmake --version
	@set -e; ninja --version
	@set -e; arm-none-eabi-gcc --version
	@set -e; python -m pytest --version
build:
	@set -e; cmake -S . -B build/arm -G Ninja -DCMAKE_TOOLCHAIN_FILE=$(CURDIR)/tools/arm.cmake
	@set -e; cmake --build build/arm
	@set -e; arm-none-eabi-size build/arm/pixel.elf
sim:
	@set -e; cmake -S . -B build/host -G Ninja
	@set -e; cmake --build build/host
	@set -e; build/host/sim > build/preview.html
test: sim
	@set -e; ctest --test-dir build/host --output-on-failure
	@set -e; python -m pytest -q tests
check: doctor build test
	@set -e; python tools/verify.py

.PHONY: board-check probe
board-check:
	@set -e; sh tests/A/run.sh
probe:
	@set -e; python tools/flash/swd.py
check: board-check

.PHONY: bc-check
bc-check:
	@set -e; sh tests/B/run.sh
	@set -e; sh tests/C/run.sh
check: bc-check

.PHONY: bench-gpio
bench-gpio:
	@set -e; cmake -S . -B build/gpio -G Ninja -DCMAKE_TOOLCHAIN_FILE=$(CURDIR)/tools/arm.cmake -DPIXEL_GPIO_VBUS=ON
	@set -e; cmake --build build/gpio --target bench.elf
check: bench-gpio
