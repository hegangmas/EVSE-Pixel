#!/usr/bin/env python3
"""Ambient 3-column macOS status dashboard for EVSE-Pixel (8x8 RGB over USB CDC).

Layout (cols left -> right, separated by dark gaps at x=2 and x=5):
  - Cols 0, 1: CPU utilization   (emerald -> amber -> crimson)
  - Cols 3, 4: Memory usage      (cyan    -> violet -> magenta)
  - Cols 6, 7: Thermal / heat    (cool blue -> amber -> crimson, pulses when hot)

Uses zero external packages (pure stdlib + macOS Mach/sysctl via ctypes, with
subprocess fallback). Press Ctrl+C to exit cleanly.
"""
import argparse
import ctypes
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.lib.serial_v1 import connection, find_port

# ---- macOS native Mach / sysctl bindings (zero-subprocess hot path) ----

_PROCESSOR_CPU_LOAD_INFO = 2
_CPU_STATE_MAX = 4
_HOST_VM_INFO64 = 4
_THERM_CACHE_TTL_S = 2.0


class _VmStat64(ctypes.Structure):
    _fields_ = [
        ("free_count", ctypes.c_uint32),
        ("active_count", ctypes.c_uint32),
        ("inactive_count", ctypes.c_uint32),
        ("wire_count", ctypes.c_uint32),
        ("zero_fill_count", ctypes.c_uint64),
        ("reactivations", ctypes.c_uint64),
        ("pageins", ctypes.c_uint64),
        ("pageouts", ctypes.c_uint64),
        ("faults", ctypes.c_uint64),
        ("cow_faults", ctypes.c_uint64),
        ("lookups", ctypes.c_uint64),
        ("hits", ctypes.c_uint64),
        ("purges", ctypes.c_uint64),
        ("purgeable_count", ctypes.c_uint32),
        ("speculative_count", ctypes.c_uint32),
        ("decompressions", ctypes.c_uint64),
        ("compressions", ctypes.c_uint64),
        ("swapins", ctypes.c_uint64),
        ("swapouts", ctypes.c_uint64),
        ("compressor_page_count", ctypes.c_uint32),
        ("throttled_count", ctypes.c_uint32),
        ("external_page_count", ctypes.c_uint32),
        ("internal_page_count", ctypes.c_uint32),
        ("total_uncompressed_pages_in_compressor", ctypes.c_uint64),
    ]


def _load_darwin_libc():
    if sys.platform != "darwin":
        return None, 0, 0
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        libc.mach_host_self.restype = ctypes.c_uint32
        libc.mach_task_self.restype = ctypes.c_uint32
        return libc, int(libc.mach_host_self()), int(libc.mach_task_self())
    except Exception:
        return None, 0, 0


_LIBC, _MACH_HOST, _MACH_TASK = _load_darwin_libc()
_SAMPLER_LOCK = threading.Lock()
_PREV_CPU_TICKS = None
_LAST_CPU_PCT = 0.0
_THERM_CACHE_VAL = 0.0
_THERM_CACHE_AT = 0.0


def _read_total_mem_bytes() -> int:
    if _LIBC is not None:
        try:
            mem_sz = ctypes.c_uint64(0)
            sz = ctypes.c_size_t(ctypes.sizeof(mem_sz))
            if _LIBC.sysctlbyname(b"hw.memsize", ctypes.byref(mem_sz), ctypes.byref(sz), None, 0) == 0:
                if mem_sz.value > 0:
                    return int(mem_sz.value)
        except Exception:
            pass
    out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
    return int(out)


def _read_cpu_ticks_mach():
    if _LIBC is None:
        return None
    num_cpus = ctypes.c_uint32(0)
    info_ptr = ctypes.POINTER(ctypes.c_int32)()
    info_cnt = ctypes.c_uint32(0)
    kr = _LIBC.host_processor_info(
        _MACH_HOST,
        _PROCESSOR_CPU_LOAD_INFO,
        ctypes.byref(num_cpus),
        ctypes.byref(info_ptr),
        ctypes.byref(info_cnt),
    )
    if kr != 0 or not info_ptr or num_cpus.value == 0:
        return None
    try:
        totals = [0, 0, 0, 0]
        for i in range(num_cpus.value):
            base = i * _CPU_STATE_MAX
            for s in range(_CPU_STATE_MAX):
                totals[s] += int(info_ptr[base + s]) & 0xFFFFFFFF
        return tuple(totals)
    finally:
        _LIBC.vm_deallocate(_MACH_TASK, ctypes.cast(info_ptr, ctypes.c_void_p), info_cnt.value * 4)


def _read_cpu_pct_ps() -> float:
    """Fallback CPU utilization estimate (0..100) using ps without sudo."""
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


def read_cpu_pct() -> float:
    """Read instantaneous CPU utilization (0..100) via Mach host_processor_info."""
    global _PREV_CPU_TICKS, _LAST_CPU_PCT
    ticks = _read_cpu_ticks_mach()
    if ticks is not None:
        with _SAMPLER_LOCK:
            prev = _PREV_CPU_TICKS
            _PREV_CPU_TICKS = ticks
            if prev is None:
                try:
                    _LAST_CPU_PCT = _read_cpu_pct_ps()
                except Exception:
                    _LAST_CPU_PCT = 0.0
                return _LAST_CPU_PCT
            d = [(b - a) & 0xFFFFFFFF for a, b in zip(prev, ticks)]
            total = sum(d)
            if total > 0:
                active = d[0] + d[1] + d[3]  # user + system + nice
                _LAST_CPU_PCT = max(0.0, min(100.0, 100.0 * active / total))
            return _LAST_CPU_PCT
    return _read_cpu_pct_ps()


def read_mem_pct(total_bytes: int) -> float:
    """Compute active + wired + compressed memory fraction (0..100) via Mach vm_statistics64."""
    if total_bytes <= 0:
        return 0.0
    if _LIBC is not None:
        try:
            vm = _VmStat64()
            cnt = ctypes.c_uint32(ctypes.sizeof(vm) // 4)
            if _LIBC.host_statistics64(_MACH_HOST, _HOST_VM_INFO64, ctypes.byref(vm), ctypes.byref(cnt)) == 0:
                page_size = os.sysconf("SC_PAGE_SIZE")
                used_pages = vm.active_count + vm.wire_count + vm.compressor_page_count
                return max(0.0, min(100.0, (used_pages * page_size / total_bytes) * 100.0))
        except Exception:
            pass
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
    """Return thermal level (0..100) using TTL-cached pmset warning floor."""
    global _THERM_CACHE_VAL, _THERM_CACHE_AT
    now = time.monotonic()
    with _SAMPLER_LOCK:
        if _THERM_CACHE_AT > 0.0 and (now - _THERM_CACHE_AT) < _THERM_CACHE_TTL_S:
            return _THERM_CACHE_VAL
    val = 0.0
    try:
        out = subprocess.check_output(["pmset", "-g", "therm"], text=True)
        m = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", out)
        if m:
            limit = int(m.group(1))
            val = max(0.0, min(100.0, (100 - limit) * 2.0 + 35.0))
    except Exception:
        val = 0.0
    with _SAMPLER_LOCK:
        _THERM_CACHE_VAL = val
        _THERM_CACHE_AT = now
    return val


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
