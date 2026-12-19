"""Generate 33-point piecewise-linear gamma tables for 1.0 to 3.0 in tenths."""
from pathlib import Path
knots = list(range(0, 256, 8)) + [255]  # 0, 8, ..., 248, 255 (33 points)
tables = []
for gamma in range(10, 31):
    values = [round(255 * (i / 255) ** (gamma / 10)) for i in knots]
    tables.append("{" + ",".join(map(str, values)) + "},")
Path("firmware/services/scheduler/gamma.inc").write_text("\n".join(tables) + "\n")
