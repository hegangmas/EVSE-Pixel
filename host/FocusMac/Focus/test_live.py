from live import Focus,frame,time,Path
import tempfile,json
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)/'sessions/2026/12/19/rollout-test.jsonl'
    p.parent.mkdir(parents=True)
    src=Focus(tmp)
    for event,mode in zip('task_started function_call custom_tool_call approval_request approval_resolved task_complete task_failed turn_aborted'.split(),[1,2,3,4,1,5,6,0]):
        with p.open('a') as f:
            print(json.dumps(dict(type='response_item',payload=dict(type=event,name='apply_patch' if mode==3 else 'exec_command'))),file=f)
        now=time.time()
        assert src.effect(now)==mode,event
        assert len(frame(mode,0))==192
        if mode==5:assert src.effect(now+7)==0
print('OK')

# Ten full cycles at 60 fps.
rings=[frame(1,j/60) for j in range(2281)]
assert rings[0]==rings[228]==rings[-1]
assert all(min(f[2::3][j] for f in rings)>0 for j in (3,11,19,27))
for a,b in zip(rings,rings[1:]):
    assert max(abs(x-y) for x,y in zip(a,b))<=7
    assert sum(a[2::3])<6400
    assert all(a[3*(8*y+x):3*(8*y+x)+3]==a[3*(8*x+y):3*(8*x+y)+3]
               for x in range(8) for y in range(8))
print('ring OK')

from demo import Output,SOFT_LIGHT
class Recorder:
    def __init__(self):
        self.commands=[]
        self.light=100
    def command(self,cmd):
        self.commands.append(cmd)
        if cmd.startswith('light '):
            self.light=int(cmd.split()[1])
            if self.light==100:assert max(self.data)<=143
    def request(self,op,data):
        assert op==16 and len(data)==192
        if self.light!=SOFT_LIGHT:assert max(data)<=143
        self.data=data
dev=Recorder()
out=Output(dev)
for mode in (1,1,2,1,0,1,4,3,5,6,1):
    out.send(mode,2.8)
    assert dev.light==SOFT_LIGHT
    assert dev.data==frame(mode,2.8)
expected=['light 45','tune 22 72 72 78 1']
assert dev.commands==expected
# Reopen after a firmware reset, without changing the animation data.
Output(dev).send(0,0)
assert dev.commands==expected*2
assert dev.data==frame(0,0)
out.restore()
assert dev.light==100
lut=list(map(int,(Path(__file__).resolve().parents[3]/'firmware/services/scheduler/gamma.inc').read_text().splitlines()[12].strip('{},').split(',')))
def pwm(v):
    i=v//8
    return lut[i]+((lut[i+1]-lut[i])*(v%8)+4)//8
idle=[frame(0,j/60) for j in range(300)]
assert idle[0]==frame(0,5)
assert max(abs(x-y) for a,b in zip(idle,idle[1:]) for x,y in zip(a,b))<=2
for fs,index in [(idle,107),(rings[:228],11)]:
    vals=[f[index] for f in fs]
    print(min(vals),max(vals),len(set(map(pwm,vals))))
    assert len(set(map(pwm,vals)))>30
    assert max(sum(map(pwm,f))*115 for f in fs)<5000000

from demo import duration
for i,d in enumerate(duration):
    for j in range(round(d*60)):
        f=frame(i,j/60)
        assert sum(map(pwm,f))*115<5000000
        if i==1:
            assert not any(f[::3])
            assert all(abs(g-b*166/255)<1 for g,b in zip(f[1::3],f[2::3]))
print('all modes OK')
