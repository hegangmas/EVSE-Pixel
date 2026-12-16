"""Generate 8-bit gamma curves for 1.0 to 3.0 in tenths."""
from pathlib import Path
tables=[]
for gamma in range(10,31):
    values=[round(255*(i/255)**(gamma/10)) for i in range(256)]
    tables.append("{"+",".join(map(str,values))+"},")
Path("firmware/services/scheduler/gamma.inc").write_text("\n".join(tables)+"\n")
