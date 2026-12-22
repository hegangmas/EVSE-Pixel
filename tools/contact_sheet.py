#!/usr/bin/env python3
"""Offline effect contact sheet: render all 7 effects with host cc, emit PNG.

Stdlib only. Each effect gets a row of frames at fixed times; left half is
raw pixels (nearest-neighbour upscale), right half applies a small Gaussian
blur to approximate the frosted enclosure diffusion. Prints mean brightness
per effect so parameter changes can be checked for overall darkening/blowout.

Usage: python3 tools/contact_sheet.py [output.png]
"""
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EFFECTS = ["matrix", "fireplace", "aurora", "plasma", "lava", "fireworks", "flow"]
TIMES_MS = [500, 2000, 5000, 9000, 14000, 20000]
SCALE = 12
GAP = 4

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include "matrix.h"
#include "fireplace.h"
#include "aurora.h"
#include "plasma.h"
#include "lava.h"
#include "fireworks.h"
#include "flow.h"
typedef void (*Render)(Frame *, uint32_t);
static Render renders[7] = {matrix_render, fireplace_render, aurora_render,
                            plasma_render, lava_render, fireworks_render,
                            flow_render};
int main(void) {
    static const unsigned times[] = {500, 2000, 5000, 9000, 14000, 20000};
    for (int e = 0; e < 7; e++) {
        /* Step in 16 ms increments so stateful effects (fireworks trail,
           flow sim) evolve as they would on device. */
        unsigned next = 0;
        for (unsigned t = 0; t <= 20000; t += 16) {
            Frame f;
            memset(&f, 0, sizeof f);
            renders[e](&f, t);
            if (next < 6 && t >= times[next]) {
                printf("%d %u ", e, times[next]);
                for (int i = 0; i < 192; i++)
                    printf("%02x", ((unsigned char *)f.rgb)[i]);
                printf("\n");
                next++;
            }
        }
    }
    return 0;
}
"""


def render_frames():
    srcs = [ROOT / "firmware/effects" / f"{n}.c" for n in EFFECTS]
    srcs += [ROOT / "firmware/effects/fx_util.c",
             ROOT / "firmware/effects/charge_v2.c"]
    with tempfile.TemporaryDirectory() as td:
        harness = Path(td) / "harness.c"
        harness.write_text(HARNESS)
        exe = Path(td) / "harness"
        cmd = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra",
               "-I", str(ROOT / "firmware/effects"),
               "-I", str(ROOT / "shared"),
               "-I", str(ROOT / "firmware/graphics"),
               str(harness)] + [str(s) for s in srcs] + ["-o", str(exe)]
        subprocess.run(cmd, check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True,
                             text=True).stdout
    frames = {}
    for line in out.splitlines():
        e, t, hexs = line.split()
        frames[(int(e), int(t))] = bytes.fromhex(hexs)
    return frames


def blur(frame):
    """3x3 Gaussian on the 8x8 frame, edge-clamped (diffuser approximation)."""
    kernel = [(0, 0, 4), (1, 0, 2), (-1, 0, 2), (0, 1, 2), (0, -1, 2),
              (1, 1, 1), (1, -1, 1), (-1, 1, 1), (-1, -1, 1)]
    out = bytearray(192)
    for y in range(8):
        for x in range(8):
            for c in range(3):
                s = 0
                for dx, dy, w in kernel:
                    xx = min(7, max(0, x + dx))
                    yy = min(7, max(0, y + dy))
                    s += frame[(yy * 8 + xx) * 3 + c] * w
                out[(y * 8 + x) * 3 + c] = s // 16
    return bytes(out)


def write_png(path, width, height, rows):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + row for row in rows)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw))
           + chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/contact_sheet.png"
    frames = render_frames()
    tile = 8 * SCALE
    cols = len(TIMES_MS) * 2
    width = cols * tile + (cols + 1) * GAP
    height = len(EFFECTS) * tile + (len(EFFECTS) + 1) * GAP
    canvas = [bytearray(width * 3) for _ in range(height)]
    for e, name in enumerate(EFFECTS):
        total = 0
        for i, t in enumerate(TIMES_MS):
            frame = frames[(e, t)]
            total += sum(frame) / 192.0
            for variant, img in enumerate((frame, blur(frame))):
                ox = GAP + (variant * len(TIMES_MS) + i) * (tile + GAP)
                oy = GAP + e * (tile + GAP)
                for y in range(8):
                    for x in range(8):
                        px = img[(y * 8 + x) * 3:(y * 8 + x) * 3 + 3]
                        for dy in range(SCALE):
                            row = canvas[oy + y * SCALE + dy]
                            start = (ox + x * SCALE) * 3
                            row[start:start + SCALE * 3] = px * SCALE
        print(f"{name:10s} mean brightness {total / len(TIMES_MS):6.2f}")
    write_png(out_path, width, height, [bytes(r) for r in canvas])
    print(f"wrote {out_path} ({width}x{height})")


if __name__ == "__main__":
    main()
