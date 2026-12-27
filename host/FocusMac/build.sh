#!/bin/bash
set -eu
cd "$(dirname "$0")"
app="Pixel Lab.app/Contents"
mkdir -p "$app/MacOS" "$app/Resources/Focus"
cp Focus/{manager,live,demo}.py "$app/Resources/Focus/"
deps="$app/Resources/EVSE-Pixel"
for file in host/ambient/core.py host/ambient/codex.py host/lib/serial_v1.py shared/wire.py; do
    mkdir -p "$deps/$(dirname "$file")"
    cp "../../$file" "$deps/$file"
done
icons="Assets/PixelLab.iconset"
mkdir -p "$icons"
for n in 16 32 128 256 512; do
    sips -z "$n" "$n" Assets/PixelLab.png --out "$icons/icon_${n}x${n}.png" >/dev/null
    sips -z "$((2*n))" "$((2*n))" Assets/PixelLab.png --out "$icons/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$app/Resources/PixelLab.icns"
swiftc -module-cache-path "$TMPDIR/pixellab-swift" Menu.swift -o "$app/MacOS/PixelLab"
python3 - <<'PY'
import plistlib,pathlib
app=pathlib.Path('Pixel Lab.app/Contents')
with (app/'Info.plist').open('wb') as f:
    plistlib.dump(dict(CFBundleName='Pixel Lab',CFBundleIdentifier='local.pixellab.menu',CFBundleExecutable='PixelLab',CFBundlePackageType='APPL',CFBundleIconFile='PixelLab.icns',CFBundleVersion='4',CFBundleShortVersionString='0.2.2',LSUIElement=True,LSMultipleInstancesProhibited=True,NSHighResolutionCapable=True),f)
with open('local.pixellab.menu.plist','wb') as f:
    plistlib.dump(dict(Label='local.pixellab.menu',ProgramArguments=[str(pathlib.Path.home()/'Applications/Pixel Lab.app/Contents/MacOS/PixelLab')],RunAtLoad=True,LimitLoadToSessionType='Aqua',ProcessType='Interactive',KeepAlive={'SuccessfulExit':False}),f)
PY
codesign --force -s - "Pixel Lab.app"
codesign --verify --strict "Pixel Lab.app"
plutil -lint local.pixellab.menu.plist
