#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
out=ColdReach.app/Contents
mkdir -p "$out/MacOS" "$out/Resources"
cp desktop/Info.plist "$out/"
xcrun clang -fobjc-arc -Os -mmacosx-version-min=14.0 -framework Cocoa -framework WebKit desktop/main.m -o "$out/MacOS/ColdReach"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/ColdReach.iconset"
xcrun clang desktop/icon.c -framework CoreFoundation -framework CoreGraphics -framework ImageIO -o "$work/icon"
for n in 16 32 128 256 512; do
  "$work/icon" "$n" "$work/ColdReach.iconset/icon_${n}x${n}.png"
  "$work/icon" "$((n*2))" "$work/ColdReach.iconset/icon_${n}x${n}@2x.png"
done
python3 - "$work/ColdReach.iconset" "$out/Resources/ColdReach.icns" <<'PYICON'
import struct,sys
from pathlib import Path
def entry(kind,data):
    return struct.pack(">4sI",kind.encode(),8+len(data))+data
items=[]
for n, normal, retina in [(16,'icp4','ic11'),(32,'icp5','ic12'),(128,'ic07','ic13'),(256,'ic08','ic14'),(512,'ic09','ic10')]:
    for code,suffix in [(normal,''),(retina,'@2x')]:
        image=(Path(sys.argv[1])/f'icon_{n}x{n}{suffix}.png').read_bytes()
        assert image.startswith(b'\x89PNG')
        items.append(entry(code,image))
Path(sys.argv[2]).write_bytes(entry('icns',b''.join(items)))
PYICON
codesign --force --sign - ColdReach.app
codesign --verify ColdReach.app
