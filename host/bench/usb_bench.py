#!/usr/bin/env python3
"""USB CDC latency and throughput benchmark for EVSE-Pixel RevA.

Supports both standard v1 protocol benchmarks (PING/STATUS/FRAME, works on any
v1 firmware) and raw USB link benchmarks (SINK/SOURCE/ECHO via opcodes 0x30/0x31
when firmware is built with PIXEL_USB_BENCH).
"""
import argparse
import math
import os
import select
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from host.lib.serial_v1 import (
    drain_input,
    find_port,
    raw_serial,
    read_frame_keep_tail,
    write_all,
)
from shared.wire import encode


def send_cmd(fd: int, op: int, seq: int, payload: bytes = b""):
    write_all(fd, encode(op, seq & 0xFFFF, payload))
    rop, rseq, rpay, tail = read_frame_keep_tail(fd)
    if rop != (op | 0x80) or rseq != (seq & 0xFFFF):
        raise RuntimeError(f"unexpected reply op=0x{rop:02x} seq={rseq} pay={rpay.hex()}")
    return rpay, tail


def percentile(vals, p: float) -> float:
    if not vals:
        return 0.0
    k = (len(vals) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return vals[int(k)]
    return vals[f] * (c - k) + vals[c] * (k - f)


def bench_proto_cmd(fd: int, name: str, op: int, payload: bytes, count: int, seq: int):
    rtts = []
    t_start = time.perf_counter_ns()
    rx_len = 0
    for _ in range(count):
        t0 = time.perf_counter_ns()
        rpay, _ = send_cmd(fd, op, seq, payload)
        t1 = time.perf_counter_ns()
        rtts.append((t1 - t0) / 1e6)
        rx_len = len(rpay) + 10
        seq += 1
    dt_s = (time.perf_counter_ns() - t_start) / 1e9
    rtts.sort()
    avg = sum(rtts) / len(rtts)
    rate = count / dt_s
    tx_kibs = count * (len(payload) + 10) / dt_s / 1024.0
    rx_kibs = count * rx_len / dt_s / 1024.0
    print(
        f"{name:22s}: min={rtts[0]:.3f} p50={percentile(rtts,0.5):.3f} avg={avg:.3f} "
        f"p99={percentile(rtts,0.99):.3f} max={rtts[-1]:.3f} ms | "
        f"{rate:7.1f} req/s | TX={tx_kibs:6.2f} RX={rx_kibs:6.2f} KiB/s"
    )
    return seq


def bench_sink(fd: int, seq: int, duration_ms: int, keep_sched: bool):
    flags = 1 if keep_sched else 0
    send_cmd(fd, 0x30, seq, struct.pack("<BBHI", 1, flags, 0, duration_ms))
    seq += 1
    chunk = b"\x5A" * 4096
    sent_mac = 0
    deadline = time.perf_counter_ns() + (duration_ms - 30) * 1_000_000
    while time.perf_counter_ns() < deadline:
        _, w, _ = select.select([], [fd], [], 0.05)
        if not w:
            continue
        try:
            n = os.write(fd, chunk)
            if n > 0:
                sent_mac += n
        except BlockingIOError:
            pass
    time.sleep(0.12)
    drain_input(fd, 0.05)
    rpay, _ = send_cmd(fd, 0x31, seq)
    seq += 1
    _, ems, rx_dev, _ = struct.unpack("<IIII", rpay)
    dt_s = ems / 1000.0 if ems else 1.0
    kibs = rx_dev / dt_s / 1024.0
    mbps = rx_dev * 8.0 / dt_s / 1e6
    tag = "keep_sched=1" if keep_sched else "pure(no_sched)"
    print(f"SINK   [{tag:14s}]: dev_rx={rx_dev:8d}B ({ems}ms) -> {kibs:7.2f} KiB/s ({mbps:.2f} Mbps) | mac_tx={sent_mac}B")
    return seq


def bench_source(fd: int, seq: int, duration_ms: int, keep_sched: bool):
    flags = 1 if keep_sched else 0
    _, tail = send_cmd(fd, 0x30, seq, struct.pack("<BBHI", 2, flags, 0, duration_ms))
    seq += 1
    rx_mac = len(tail)
    last_rx = time.perf_counter_ns()
    deadline = last_rx + (duration_ms + 150) * 1_000_000
    while time.perf_counter_ns() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 16384)
                if data:
                    rx_mac += len(data)
                    last_rx = time.perf_counter_ns()
            except BlockingIOError:
                pass
        elif (time.perf_counter_ns() - last_rx) > 80_000_000 and rx_mac > 0:
            break
    rpay, _ = send_cmd(fd, 0x31, seq)
    seq += 1
    _, ems, _, tx_dev = struct.unpack("<IIII", rpay)
    dt_s = ems / 1000.0 if ems else 1.0
    kibs = tx_dev / dt_s / 1024.0
    mbps = tx_dev * 8.0 / dt_s / 1e6
    tag = "keep_sched=1" if keep_sched else "pure(no_sched)"
    print(f"SOURCE [{tag:14s}]: dev_tx={tx_dev:8d}B ({ems}ms) -> {kibs:7.2f} KiB/s ({mbps:.2f} Mbps) | mac_rx={rx_mac}B")
    return seq


def bench_echo(fd: int, seq: int, pkt_size: int, count: int, keep_sched: bool):
    dur_ms = 2000
    flags = 1 if keep_sched else 0
    send_cmd(fd, 0x30, seq, struct.pack("<BBHI", 3, flags, 0, dur_ms))
    seq += 1
    time.sleep(0.01)
    payload = bytes([(i * 37 + 13) & 0xFF for i in range(pkt_size)])
    rtts = []
    errors = 0
    for _ in range(count):
        t0 = time.perf_counter_ns()
        write_all(fd, payload, 0.25)
        got = bytearray()
        dl = time.perf_counter() + 0.25
        while len(got) < pkt_size:
            rem = dl - time.perf_counter()
            if rem <= 0:
                break
            r, _, _ = select.select([fd], [], [], rem)
            if r:
                got.extend(os.read(fd, max(1024, pkt_size - len(got))))
        t1 = time.perf_counter_ns()
        if bytes(got) == payload:
            rtts.append((t1 - t0) / 1e6)
        else:
            errors += 1
            break
    rem_s = max(0.0, (dur_ms + 150) / 1000.0 - sum(rtts) / 1000.0)
    if rem_s > 0:
        time.sleep(rem_s)
    drain_input(fd, 0.05)
    rtts.sort()
    avg = sum(rtts) / len(rtts) if rtts else 0.0
    mn = rtts[0] if rtts else 0.0
    mx = rtts[-1] if rtts else 0.0
    print(
        f"ECHO   [{pkt_size:3d}B, ok={len(rtts):4d}/{count}, err={errors}]: "
        f"min={mn:.3f} p50={percentile(rtts,0.5):.3f} avg={avg:.3f} "
        f"p99={percentile(rtts,0.99):.3f} max={mx:.3f} ms"
    )
    return seq


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", help="Explicit serial port (/dev/cu.usbmodem*)")
    p.add_argument("--mode", choices=("proto", "raw", "all"), default="all",
                   help="proto=v1 commands only, raw=0x30/0x31 link bench, all=both")
    p.add_argument("--duration", type=int, default=2000, help="Raw sink/source duration in ms (100..10000)")
    p.add_argument("--keep-sched", action="store_true",
                   help="Keep 60 Hz LED scheduler running during raw bench")
    p.add_argument("--include-frame", action="store_true",
                   help="Include 0x10 FRAME test in proto mode (switches LED to STREAM for 500 ms)")
    args = p.parse_args()

    port = find_port(args.port)
    print(f"Opening {port}")
    with raw_serial(port, lock_device=True, flush=True) as fd:
        seq = 1
        st0 = struct.unpack("<IIII", send_cmd(fd, 0x02, seq)[0])
        seq += 1
        print(f"STATUS before: uptime={st0[0]}ms submitted={st0[1]} dropped={st0[2]} errors={st0[3]}")

        if args.mode in ("proto", "all"):
            print("\n--- Protocol v1 ---")
            seq = bench_proto_cmd(fd, "PING (10B->10B)", 0x01, b"", 500, seq)
            seq = bench_proto_cmd(fd, "STATUS (10B->26B)", 0x02, b"", 500, seq)
            if args.include_frame:
                seq = bench_proto_cmd(fd, "FRAME zero (202B->10B)", 0x10, bytes(192), 300, seq)

        if args.mode in ("raw", "all"):
            print(f"\n--- Raw USB CDC ({args.duration} ms, keep_sched={int(args.keep_sched)}) ---")
            seq = bench_sink(fd, seq, args.duration, args.keep_sched)
            seq = bench_source(fd, seq, args.duration, args.keep_sched)
            for sz, cnt in [(1, 400), (16, 400), (63, 400), (64, 400)]:
                seq = bench_echo(fd, seq, sz, cnt, args.keep_sched)

        st1 = struct.unpack("<IIII", send_cmd(fd, 0x02, seq)[0])
        print(
            f"\nSTATUS after : uptime={st1[0]}ms submitted={st1[1]} dropped={st1[2]} errors={st1[3]} "
            f"(+{st1[1]-st0[1]} frames, +{st1[2]-st0[2]} dropped, +{st1[3]-st0[3]} errors)"
        )


if __name__ == "__main__":
    main()
