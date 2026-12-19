"""RevA bench control. Run python3 -m host.bench.pixel --help."""
import argparse
import json
import time
from pathlib import Path
from .tune import connection

CONFIG = json.loads(Path(__file__).with_name("white-balance.json").read_text())
RGB = {"red": b"\xff\0\0", "green": b"\0\xff\0", "blue": b"\0\0\xff"}
WHITE = b"\xff" * 3
TESTS = ("single", "rgbw", "waterfall", "matrix", "deghost", "white-balance")


def steps(name, profile, pixel):
    """Yield label, gain key, deghost, RGB frame and default dwell seconds."""
    if name == "single":
        for color, value in dict(RGB, white=WHITE).items():
            yield color, profile, 1, value.rjust(pixel*3, b'\0').ljust(192, b'\0'), 1
    elif name == "rgbw":
        for color, value in dict(RGB, white=WHITE).items():
            yield color, profile, 1, value*64, 5
    elif name == "waterfall":
        for color, value in RGB.items():
            for i in range(1, 65):
                yield f"{color}-D{i}", profile, 1, (value*i).ljust(192, b'\0'), .13
    elif name == "matrix":
        for axis, stride in (("row", 8), ("column", 1)):
            for i in range(8):
                frame = b"".join(WHITE if j//stride%8 == i else bytes(3) for j in range(64))
                yield f"{axis}-{i+1}", profile, 1, frame, .5
    elif name == "deghost":
        for enabled in (1, 0):
            yield f"deghost-{enabled}", profile, enabled, RGB["red"]*64, 5
    elif name == "white-balance":
        for key in CONFIG["profiles"]:
            yield key, key, 1, WHITE*64, 5
    elif name == "profile":
        yield profile, profile, 1, WHITE*64, 5
    else:
        raise ValueError(name)


def tune(link, key, enabled):
    gains = CONFIG["profiles"][CONFIG["aliases"].get(key, key)]
    link.command("tune 10 %d %d %d %d" % (*gains, enabled))


def execute(link, args):
    name = args.action
    if name == "info":
        link.request(1)
        return {"port": args.port, "protocol": 1, "status": link.command("status")}
    if name in ("status", "off"):
        return link.command(name)
    if name == "brightness":
        return link.command(f"light {args.percent}")
    if name == "open-short":
        result = link.command("scan")
        if result["state"] != "done":
            raise RuntimeError("invalid scan: " + result["state"])
        return result
    before = link.command("status")
    try:
        link.command("off")
        link.command(f"light {args.brightness}")
        previous = None
        for n in range(args.repeat):
            for label, key, enabled, dwell_frame, dwell in steps(name, args.profile, args.pixel):
                if previous != (key, enabled):
                    tune(link, key, enabled)
                    time.sleep(.05)
                    previous = key, enabled
                print(json.dumps({"round": n+1, "step": label}), flush=True)
                end = time.monotonic() + (args.duration or dwell)
                while True:
                    link.request(0x10, dwell_frame)
                    left = end-time.monotonic()
                    if left <= 0:
                        break
                    time.sleep(min(.1, left))
                    if time.monotonic() >= end:
                        break
        after = link.command("status")
        return {"delta": {k: (after[k]-v) % 2**32 for k, v in before.items()}}
    finally:
        link.command("off")
        link.command("light 5")
        tune(link, "raw", 1)


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True)
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("info", "status", "off", "open-short"):
        sub.add_parser(name)
    sub.add_parser("brightness").add_argument("percent", type=int, choices=range(101))
    for name in (*TESTS, "profile"):
        cmd = sub.add_parser(name)
        if name != "white-balance":
            cmd.add_argument("--profile", choices=[*CONFIG["profiles"], *CONFIG["aliases"]],
                             default=CONFIG["recommended"] if name == "profile" else "raw")
        cmd.add_argument("--brightness", type=int, choices=range(1, 101), default=5)
        cmd.add_argument("--duration", type=float, help="seconds per step")
        cmd.add_argument("--repeat", type=int, choices=range(1, 11), default=1)
        if name == "single":
            cmd.add_argument("--pixel", type=int, choices=range(1, 65), default=1)
    p.set_defaults(pixel=1, profile="raw")
    args = p.parse_args(argv)
    if getattr(args, "duration", None) is not None and not .02 <= args.duration <= 60:
        p.error("duration must be 0.02..60 seconds")
    return args


if __name__ == "__main__":
    options = parse()
    with connection(options.port) as device:
        print(json.dumps(execute(device, options)))
