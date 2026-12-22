#!/usr/bin/env bash
set -euo pipefail

# One-shot workflow: pull latest main -> build effects -> run tests -> OTA.
# Usage:
#   sh tools/flash_effects.sh              # full flow
#   sh tools/flash_effects.sh --no-pull    # skip git pull
#   sh tools/flash_effects.sh --skip-tests # skip pytest / ota-check / board-check
#   sh tools/flash_effects.sh --no-ota     # build and test only

DO_PULL=1
DO_TESTS=1
DO_OTA=1

for arg in "$@"; do
  case "$arg" in
    --no-pull)    DO_PULL=0 ;;
    --skip-tests) DO_TESTS=0 ;;
    --no-ota)     DO_OTA=0 ;;
    -h|--help)
      sed -n '3,9p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export PATH="$ROOT/.venv/bin:$ROOT/.tools/arm-gnu-toolchain-13.3.rel1-darwin-arm64-arm-none-eabi/bin:$PATH"

if [[ "$DO_PULL" -eq 1 ]]; then
  echo "==> Pulling latest origin/main..."
  git pull --ff-only origin main
fi

if [[ ! -f build/arm/build.ninja ]]; then
  echo "==> Configuring build/arm..."
  cmake -S . -B build/arm -G Ninja -DCMAKE_TOOLCHAIN_FILE="$ROOT/tools/arm.cmake"
fi

echo "==> Building effects.elf..."
cmake --build build/arm --target effects.elf
arm-none-eabi-objcopy -O binary build/arm/effects.elf build/arm/effects.bin
arm-none-eabi-size build/arm/effects.elf

if [[ "$DO_TESTS" -eq 1 ]]; then
  echo "==> Running tests..."
  python -m pytest -q tests
  make ota-check
  make board-check
fi

echo "==> Generating build/arm/effects.manifest.json..."
python -c '
import hashlib, json, struct, zlib
data = open("build/arm/effects.bin", "rb").read()
sp, pc = struct.unpack_from("<II", data, 0)
m = {
    "board": "RevA",
    "type": "ota-app",
    "base": "0x08004000",
    "size": len(data),
    "crc32": f"0x{zlib.crc32(data) & 0xFFFFFFFF:08X}",
    "sha256": hashlib.sha256(data).hexdigest(),
    "sp": f"0x{sp:08X}",
    "pc": f"0x{pc:08X}",
}
with open("build/arm/effects.manifest.json", "w") as f:
    json.dump(m, f, indent=2)
print(json.dumps(m))
'

if [[ "$DO_OTA" -eq 1 ]]; then
  echo "==> Uploading OTA image..."
  python tools/ota.py build/arm/effects.bin --manifest build/arm/effects.manifest.json
fi

echo "==> Done."
