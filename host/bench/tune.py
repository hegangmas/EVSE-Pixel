"""POSIX live calibration console for bench.bin. No third-party packages."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from host.lib.serial_v1 import Bench, connection, decode_map  # noqa: F401


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="explicit serial port, e.g. /dev/cu.usbmodem...")
    args = parser.parse_args()
    with connection(args.port) as link:
        try:
            print("status | light 10 | pattern 1..4 | tune 22 100 95 90 1 | scan | off | quit")
            for line in sys.stdin:
                if line.strip() == "quit":
                    break
                if not line.strip():
                    continue
                try:
                    print(json.dumps(link.command(line)), flush=True)
                except ValueError as exc:
                    print(exc, file=sys.stderr)
        finally:
            link.command("off")


if __name__ == "__main__":
    main()
