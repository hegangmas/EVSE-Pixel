#!/usr/bin/env python3
"""Ambient 3-column macOS status dashboard for EVSE-Pixel (8x8 RGB over USB CDC).

Layout (cols left -> right, separated by dark gaps at x=2 and x=5):
  - Cols 0, 1: CPU utilization   (emerald -> amber -> crimson)
  - Cols 3, 4: Memory usage      (cyan    -> violet -> magenta)
  - Cols 6, 7: Thermal / heat    (cool blue -> amber -> crimson, pulses when hot)

Uses zero external packages (pure stdlib + macOS vm_stat / ps / sysctl / pmset).
Press Ctrl+C to exit cleanly.
"""
import argparse
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.lib.serial_v1 import connection, find_port


def _read_total_mem_bytes() -> int:
    out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
    return int(out)


def read_cpu_pct() -> float:
    """Estimate total CPU utilization (0..100) using ps without sudo."""
    ncpu = os.cpu_count() or 1
    out = subprocess.check_output(["ps", "-A", "-o", "%cpu"], text=True)
    total = 0.0
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        try:
            total += float(line)
        except ValueError:
            pass
    return max(0.0, min(100.0, total / ncpu))


def read_mem_pct(total_bytes: int) -> float:
    """Compute active + wired + compressed memory fraction (0..100) from vm_stat."""
    out = subprocess.check_output(["vm_stat"], text=True)
    m_page = re.search(r"page size of (\d+) bytes", out)
    page_size = int(m_page.group(1)) if m_page else 16384

    def pages(key: str) -> int:
        m = re.search(rf"{re.escape(key)}:\s+(\d+)\.", out)
        return int(m.group(1)) if m else 0

    used_pages = (
        pages("Pages active")
        + pages("Pages wired down")
        + pages("Pages occupied by compressor")
    )
    used_bytes = used_pages * page_size
    return max(0.0, min(100.0, (used_bytes / total_bytes) * 100.0))


def read_thermal_raw() -> float:
    """Return thermal level (0..100) using pmset warning floor when available."""
    try:
        out = subprocess.check_output(["pmset", "-g", "therm"], text=True)
    except Exception:
        return 0.0
    # Apple Silicon Macs often report "No thermal warning level" when nominal.
    m = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", out)
    if m:
        limit = int(m.group(1))
        # Lower speed limit implies higher thermal throttling.
        return max(0.0, min(100.0, (100 - limit) * 2.0 + 35.0))
    return 0.0


def lerp_rgb(a, b, t: float):
    t = max(0.0, min(1.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def ramp3(c_low, c_mid, c_high, frac: float):
    if frac < 0.5:
        return lerp_rgb(c_low, c_mid, frac * 2.0)
    return lerp_rgb(c_mid, c_high, (frac - 0.5) * 2.0)


def draw_bar(buf, cols, level_pct: float, c_low, c_mid, c_high, pulse: float = 1.0):
    """Draw a smooth sub-pixel vertical bar (bottom y=7 -> top y=0)."""
    height = max(0.0, min(8.0, (level_pct / 100.0) * 8.0))
    for y_from_bottom in range(8):
        y = 7 - y_from_bottom
        fill = max(0.0, min(1.0, height - y_from_bottom))
        if fill <= 0.0:
            continue
        # Color smoothly progresses with bar height (cool at bottom -> hot at top).
        col_frac = y_from_bottom / 7.0
        r, g, b = ramp3(c_low, c_mid, c_high, col_frac)
        scale = fill * pulse
        px = (
            max(0, min(255, int(round(r * scale)))),
            max(0, min(255, int(round(g * scale)))),
            max(0, min(255, int(round(b * scale)))),
        )
        for x in cols:
            idx = (y * 8 + x) * 3
            buf[idx] = px[0]
            buf[idx + 1] = px[1]
            buf[idx + 2] = px[2]


def map_cpu_display(cpu_pct: float, vivid: bool) -> float:
    """Apply power curve in vivid mode so everyday 10-30% swings move 2-3 rows."""
    x = max(0.0, min(1.0, cpu_pct / 100.0))
    return (x ** 0.55) * 100.0 if vivid else cpu_pct


def map_mem_display(mem_pct: float, vivid: bool) -> float:
    """Zoom into macOS's typical 45-95% active range so changes stand out clearly."""
    if not vivid:
        return mem_pct
    return max(0.0, min(100.0, (mem_pct - 45.0) * (100.0 / 50.0)))


def map_therm_display(therm_pct: float, vivid: bool) -> float:
    x = max(0.0, min(1.0, therm_pct / 100.0))
    return (x ** 0.65) * 100.0 if vivid else therm_pct


def render_dashboard(cpu: float, mem: float, therm: float, t_sec: float) -> bytes:
    buf = bytearray(192)

    # Cols 0,1: CPU (emerald -> amber -> crimson)
    draw_bar(buf, (0, 1), cpu, (0, 220, 75), (255, 165, 0), (255, 25, 15))

    # Cols 3,4: Memory (cyan -> violet -> magenta)
    draw_bar(buf, (3, 4), mem, (0, 195, 240), (145, 55, 255), (255, 20, 145))

    # Cols 6,7: Thermal (cool blue -> amber orange -> crimson, pulses when >= 75%)
    pulse = 1.0
    if therm >= 75.0:
        pulse = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(t_sec * 6.0))
    draw_bar(buf, (6, 7), therm, (20, 115, 255), (255, 130, 0), (255, 15, 10), pulse=pulse)

    return bytes(buf)


def ascii_preview(frame: bytes) -> str:
    lines = []
    for y in range(8):
        row = []
        for x in range(8):
            i = (y * 8 + x) * 3
            lum = frame[i] + frame[i + 1] + frame[i + 2]
            if lum == 0:
                row.append("·")
            elif lum < 180:
                row.append("░")
            elif lum < 360:
                row.append("▒")
            else:
                row.append("█")
        lines.append(" ".join(row))
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", help="Explicit serial port (/dev/cu.usbmodem*)")
    p.add_argument("--brightness", type=int, default=80, help="LED brightness 0..100 (default 80)")
    p.add_argument("--fps", type=float, default=10.0, help="Stream FPS (default 10)")
    p.add_argument("--dry-run", action="store_true", help="Print telemetry & ASCII preview without serial")
    p.add_argument("--seconds", type=float, default=0.0, help="Run for N seconds then exit (0=forever)")
    p.add_argument("--linear", action="store_true", help="Use raw 0-100%% linear mapping instead of vivid curve")
    p.add_argument("--sample", type=float, default=0.25, help="Telemetry sample interval in seconds (default 0.25)")
    args = p.parse_args()
    vivid = not args.linear

    total_mem = _read_total_mem_bytes()
    cpu_s = read_cpu_pct()
    mem_s = read_mem_pct(total_mem)
    therm_s = max(read_thermal_raw(), 15.0 + cpu_s * 1.1)

    sample_interval = max(0.1, args.sample)
    frame_interval = 1.0 / max(1.0, min(30.0, args.fps))
    next_sample = 0.0
    t0 = time.monotonic()

    def run_loop(send_fn):
        nonlocal cpu_s, mem_s, therm_s, next_sample
        cpu_t, mem_t, therm_t = cpu_s, mem_s, therm_s
        while True:
            now = time.monotonic()
            elapsed = now - t0
            if args.seconds > 0 and elapsed >= args.seconds:
                break
            if now >= next_sample:
                cpu_t = read_cpu_pct()
                mem_t = read_mem_pct(total_mem)
                raw_th = read_thermal_raw()
                # Faster thermal proxy so sustained bursts visibly climb.
                heat_proxy = max(raw_th, min(100.0, 15.0 + cpu_t * 1.15))
                therm_t = therm_t * 0.65 + heat_proxy * 0.35
                next_sample = now + sample_interval
                print(
                    f"\rCPU {cpu_t:5.1f}% | MEM {mem_t:5.1f}% | THERM {therm_t:5.1f}%   ",
                    end="",
                    flush=True,
                )

            # Snappier visual damping so jumps feel lively yet smooth.
            cpu_s += (cpu_t - cpu_s) * 0.38
            mem_s += (mem_t - mem_s) * 0.32
            therm_s += (therm_t - therm_s) * 0.22

            frame = render_dashboard(
                map_cpu_display(cpu_s, vivid),
                map_mem_display(mem_s, vivid),
                map_therm_display(therm_s, vivid),
                elapsed,
            )
            send_fn(frame)
            time.sleep(frame_interval)

    try:
        if args.dry_run:
            last_frame = None

            def preview(f: bytes):
                nonlocal last_frame
                last_frame = f

            run_loop(preview)
            if last_frame is not None:
                print("\n" + ascii_preview(last_frame))
            return

        connected_once = False
        while True:
            if args.seconds > 0 and (time.monotonic() - t0) >= args.seconds:
                break
            try:
                port = find_port(args.port)
                action = "Reconnected" if connected_once else "Mac status dashboard"
                print(f"\n{action} -> {port} (Ctrl+C to stop)", flush=True)
                with connection(port) as dev:
                    connected_once = True
                    # Balanced white-shell calibration + comfortable brightness.
                    dev.request(0x13, bytes([22, 72, 72, 78, 1]))
                    dev.request(0x11, bytes([max(0, min(100, args.brightness))]))
                    run_loop(lambda f: dev.request(0x10, f))
                if args.seconds > 0 and (time.monotonic() - t0) >= args.seconds:
                    break
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                print(f"\rWaiting for EVSE-Pixel ({msg})...   ", end="", flush=True)
                time.sleep(0.8)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
