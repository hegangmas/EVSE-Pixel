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
	@set -e; python tests/app_ota/check_release.py

.PHONY: board-check probe
board-check:
	@set -e; sh tests/bsp/run.sh
probe:
	@set -e; python tools/flash/swd.py
check: board-check

.PHONY: bc-check
bc-check:
	@set -e; sh tests/is31/run.sh
	@set -e; sh tests/usb/run.sh
check: bc-check

.PHONY: ota-check
ota-check:
	@set -e; mkdir -p build/ota
	@set -e; cc -std=c11 -Wall -Wextra -Werror -DOTA_MOCK_HW -Ishared -Ifirmware/services/ota firmware/services/ota/ota.c tests/app_ota/test_ota.c -o build/ota/test_ota
	@set -e; build/ota/test_ota
	@set -e; cc -std=c11 -Wall -Wextra -Werror -DBOOT_MOCK_HW -Ishared tests/app_ota/test_boot.c -o build/ota/test_boot
	@set -e; build/ota/test_boot
	@set -e; cc -std=c11 -Wall -Wextra -Werror -Ishared -Ifirmware/effects firmware/effects/matrix.c tests/effects/test_matrix.c -o build/ota/test_matrix
	@set -e; build/ota/test_matrix
	@set -e; cc -std=c11 -Wall -Wextra -Werror -Ifirmware/services/scheduler tests/app_ota/rgb3_vectors.c -o build/ota/rgb3_vectors
	@set -e; python tests/app_ota/check_rgb3.py
	@set -e; cc -std=c11 -Wall -Wextra -Werror -DPIXEL_MULTI_EFFECT -Ishared -Ifirmware/bsp -Ifirmware/effects -Ifirmware/services/scheduler firmware/services/scheduler/app.c firmware/graphics/frame.c firmware/effects/charge_v2.c firmware/effects/fx_util.c tests/app_ota/test_abl.c -o build/ota/test_abl
	@set -e; build/ota/test_abl
check: ota-check release

.PHONY: release
release: build
	@set -e; python -m tools.release build/arm

.PHONY: bench-gpio
bench-gpio:
	@set -e; cmake -S . -B build/gpio -G Ninja -DCMAKE_TOOLCHAIN_FILE=$(CURDIR)/tools/arm.cmake -DPIXEL_GPIO_VBUS=ON
	@set -e; cmake --build build/gpio --target bench.elf
check: bench-gpio
