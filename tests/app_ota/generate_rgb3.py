"""Generate RevA board-specific Q14 table from exported seven-level Y.npy."""
import sys
from pathlib import Path
import numpy as np
y = np.load(sys.argv[1], allow_pickle=False)
assert y.shape == (7,64,3) and np.all((y >= .8) & (y <= 1.2))
anchors = y[[1,3,5]]
w = np.clip(np.log(np.maximum(np.arange(101),3)/np.where(np.arange(101)<10,3,10))/np.log(np.where(np.arange(101)<10,10/3,5)),0,1)
def fmt(a):
    return ', '.join(map(str,np.rint(a*16384).astype(int)))
with Path('firmware/services/scheduler/rgb3.inc').open('w') as file:
    print('// RevA measured board. D1..D64, RGB, 3/10/50%, Q14.',file=file)
    print('static const uint16_t gain_rgb[3][64][3] = {',file=file)
    for level in anchors:
        print('    {',file=file)
        for row in level:
            print('        {'+fmt(row)+'},',file=file)
        print('    },',file=file)
    print('};\nstatic const uint16_t log_weight[101] = {'+fmt(w)+'};',file=file)
