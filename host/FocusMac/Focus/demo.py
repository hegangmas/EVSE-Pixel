import math, sys, time, signal
from pathlib import Path
names='待命 思考 执行 灯雨 等回复 完成 失败'.split()
RING_SECONDS=3.8
duration=[5,2*RING_SECONDS,8,7,8,6,6]
SOFT_LIGHT=45
# Gamma 2.2, RGB gains, deghost. Match host.ambient instead of inheriting
# the last on-board effect's calibration after reset or USB reconnect.
FOCUS_TUNE='tune 22 72 72 78 1'
def frame(i,t):
    scale=1 if i in (0,1) else .90
    buf=bytearray(192)
    color=[(60,166,255),(0,166,255),(0,150,255),(0,150,255),(255,109,0),(0,240,130),(255,41,24)][i]
    def dot(x,y,v):
        j=3*(8*y+x)
        for k,c in enumerate(color):
            buf[j+k]=max(buf[j+k],round(scale*c*min(1,max(0,v))))
    def pulse(u):return .5-.5*math.cos(2*math.pi*u)
    if i==0:
        for x in (3,4):dot(x,4,.42+.48*pulse(t/5))
    if i==1:
        # Same 5:7 smoothstep timing as the fast-in, slow-out trial.
        u=(t%RING_SECONDS)/RING_SECONDS
        split=5/12
        x=u/split if u<split else (1-u)/(1-split)
        inward=x*x*(3-2*x)
        radius=3.48-2.72*inward
        for x in range(8):
            for y in range(8):
                r=math.hypot(x-3.5,y-3.5)
                edge=1-pulse(.5*min(1,max(0,(r-3.25)/.88)))
                wave=1-pulse(.5*min(1,abs(r-radius)/1.70))
                peak=.64+.26*max(0,1-r/3.5)**2
                dot(x,y,edge*(.28+(peak-.28)*wave))
    if i==2:
        for k,p in enumerate([21,31,41,51,62,63,64,65,56,46,36,26,15,14,13,12]):
            d=(4*t-k)%16
            dot(p//10,p%10,max(0,1-d/6,1-(16-d)))
    if i==3:
        for x,s,b in [(2,4,0),(5,3.4,6)]:
            for y in range(8):
                d=(s*t+b-y)%12
                dot(x,y,max(0,1-d/3.5,d-11))
    if i==4:
        for x in (2,5):
            for y in range(1,7):dot(x,y,.54+(.46*pulse(t/1.35) if t<2.7 else 0))
    if i==5:
        if t<4.4:
            for k,p in enumerate([14,25,36,45,54,63,72]):dot(p//10,p%10,min(1,(t-.095*k)*10+.2)*(1-pulse(max(0,t-4)/.8)))
        if t>=4:dot(4,4,.62*pulse(min(.5,(t-4)/.8)))
    if i==6:
        for x in range(1,7):
            for y in (x,7-x):dot(x,y,.64+.36*max(0,1-t))
    return bytes(buf)

class Output:
    """Use the same global current throughout Focus."""
    def __init__(self,dev):
        self.dev=dev
        self.ready=False

    def send(self,mode,t):
        if not self.ready:
            self.dev.command(f'light {SOFT_LIGHT}')
            self.dev.command(FOCUS_TUNE)
            self.ready=True
        self.dev.request(16,frame(mode,t))

    def restore(self):
        self.dev.request(16,bytes(192))
        time.sleep(.04)
        self.dev.command('light 100')
        self.dev.command('pattern 1')

def run(dev,loops):
    output=Output(dev)
    start=dev.command('status')
    print(start,flush=True)
    for cycle in range(loops):
        for i,d in enumerate(duration):
            print(time.strftime('%T'),cycle+1,names[i],flush=True)
            base=time.monotonic()
            fps=60
            for j in range(round(d*fps)):
                time.sleep(max(0,base+j/fps-time.monotonic()))
                output.send(i,j/fps)
            s=dev.command('status')
            print(s,flush=True)
            if any(s[k]!=start[k] for k in ('errors','dropped')):raise RuntimeError(s)

if __name__=='__main__':
    for i,d in enumerate(duration):
        for j in range(round(60*d)):
            f=frame(i,j/60)
            assert len(f)==192 and 0<max(f)<=230 and sum(any(f[x:x+3]) for x in range(0,192,3))<=(60 if i in (0,1) else 16)
            if i==1:assert sum(f[2::3])<6400
    if len(sys.argv)==1:print(round(sum(duration)*60),'frames OK');sys.exit()
    if sys.argv[1] != '--play':raise SystemExit('use --play [loops]')
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    from host.lib.serial_v1 import connection,find_port
    loops=int(sys.argv[2]) if len(sys.argv)>2 else 12
    if not 1<=loops<=100:raise ValueError('loops')
    def stop(*_):raise SystemExit
    for sig in (signal.SIGTERM,signal.SIGHUP):signal.signal(sig,stop)
    with connection(find_port()) as dev:
        try:run(dev,loops)
        finally:Output(dev).restore()
