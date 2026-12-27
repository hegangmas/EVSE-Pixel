"""Local metadata only. Keep session names in memory, never in logs."""
import json,os,sys,threading,subprocess,termios,signal,select,time,re
from pathlib import Path
from live import Focus,Output,names,duration,wait_frame,connection,extract_event_types
from datetime import datetime
rank=[0,1,1,1,5,2,4]
def choose(rows,pin=''):
    return max((r for r in rows if r['mode'] and (not pin or r['id']==pin)),
               key=lambda r:(rank[r['mode']],r['at']),default=None)

class Track(Focus):
    hold=0
    def state(self,path,now):
        if self._path is None:self._switch_to(path)
        for line in self._read_new_lines():
            stamp=re.search(rb'"timestamp"\s*:\s*"([^"]+)"',line[:100])
            try:at=datetime.fromisoformat(stamp[1].decode().replace('Z','+00:00')).timestamp()
            except (ValueError,TypeError,UnicodeError):at=path.stat().st_mtime
            event=extract_event_types(line)
            if not event:continue
            before=self._state
            self._apply_line(line,at)
            if event[-1] in ('function_call_output','custom_tool_call_output') and before=='waiting_input':
                self._state='thinking'
                self.mode=1
            if self._state=='thinking' and self.mode in (2,3):
                self.hold=at+1.6
                self.last_mode=self.mode
            if self._state!='thinking':self.hold=0
        age=now-self._last_event_at
        if self._state=='thinking' and age<120:return self.last_mode if now<self.hold else self.mode
        if self._state=='waiting_input' and age<7200:return 4
        if self._state=='error' and now-self._state_since<60:return 6
        if self._state=='done' and now-self._state_since<6:return 5
        return 0

class Pool:
    def __init__(self,home):
        self.home=home
        self.tracks={}
        self.titles={}
        self.modified=None
    def scan(self,now):
        index=self.home/'session_index.jsonl'
        if index.exists() and index.stat().st_mtime_ns!=self.modified:
            self.modified=index.stat().st_mtime_ns
            with index.open() as f:
                for line in f:
                    try:
                        d=json.loads(line)
                        self.titles[d['id']]=' '.join(d['thread_name'].split())[:48]
                    except (ValueError,KeyError,TypeError,AttributeError):continue
        files=[]
        for p in (self.home/'sessions').glob('*/*/*/rollout-*.jsonl'):
            try:files.append((p.stat().st_mtime,p))
            except OSError:continue
        rows=[]
        for j,(mtime,p) in enumerate(sorted(files,reverse=True)):
            if j>=10 and now-mtime>7200 and p.stem[-36:]!=pin:continue
            uid=p.stem[-36:]
            if now-mtime<=7200:
                if p not in self.tracks:self.tracks[p]=Track()
                mode=self.tracks[p].state(p,now)
            else:mode=0
            rows.append(dict(id=uid,name=self.titles.get(uid) or 'Codex · '+uid[-6:],mode=mode,at=mtime))
        self.tracks={p:t for p,t in self.tracks.items() if p.exists() and now-t._last_event_at<7300}
        return sorted(rows,key=lambda r:(rank[r['mode']],r['at']),reverse=True)

rows=[]
running=True
pin=''
muted=False
preview=0
issue=''
def watch():
    global rows,issue
    pool=Pool(Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')))
    while running:
        try:
            rows=pool.scan(time.time())
            issue='' if rows else '未找到会话'
        except Exception as e:issue=type(e).__name__
        time.sleep(.5)

def commands():
    global running,pin,muted,preview
    for line in sys.stdin:
        op=line.strip()
        if op.startswith('pin:'):pin=op[4:];preview=0
        if op=='mute':muted=not muted;preview=0
        if op=='preview':preview=time.monotonic();muted=False
        if op=='auto':preview=0;pin='';muted=False
        if op=='quit':break
    running=False

def port():
    info=subprocess.check_output(['/usr/sbin/ioreg','-r','-n','EVSE-Pixel CDC','-l','-w0'],timeout=2)
    paths=re.findall(rb'"IOCalloutDevice" = "(/dev/cu.usbmodem[\w.-]+)"',info)
    if len(paths)!=1 or b'"idVendor" = 4617' not in info or b'"idProduct" = 1\n' not in info:raise OSError('USB')
    device=paths[0].decode()
    owners=subprocess.run(['/usr/sbin/lsof','-t',device],capture_output=True,timeout=3)
    if owners.stdout.strip():raise BlockingIOError('serial busy')
    return device

def current(now):
    snapshot=rows
    task=choose(snapshot,pin)
    mode=task['mode'] if task else 0
    elapsed=now-preview
    demo=bool(preview and 0<=elapsed<sum(duration))
    if demo:mode=next(i for i in range(7) if elapsed<sum(duration[:i+1]))
    return (-1 if muted else mode),demo,task,snapshot

def publish(device,fps,errors):
    mode,demo,task,snapshot=current(time.monotonic())
    print(json.dumps(dict(rows=snapshot,pin=pin,mode=mode,demo=demo,device=device,
        issue=issue,fps=fps,errors=errors,winner=task['id'] if task and not demo else '')),flush=True)

def stream(dev):
    output=Output(dev)
    previous=None
    base=deadline=report=time.monotonic()
    count=fps=0
    stats=dev.command('status')
    initial=stats
    try:
        while running:
            now=time.monotonic()
            mode,demo,task,_=current(now)
            key=(mode,demo,task['id'] if task and not demo and mode in (4,5,6) else '')
            if key!=previous:start=now;previous=key
            t=now-start
            if mode<0:dev.request(16,bytes(192))
            else:output.send(mode,t%8 if mode==4 else t)
            count+=1
            if now>=report:
                if now-base>=2:
                    stats=dev.command('status')
                    fps=round(count/(now-base),1)
                    base=now
                    count=0
                publish('已连接',fps,sum(stats[k]-initial[k] for k in ('errors','dropped')))
                report=now+.5
            deadline+=1/60
            if deadline<time.monotonic():deadline=time.monotonic()+1/60
            wait_frame(deadline-time.monotonic())
    finally:
        try:output.restore()
        except (ValueError,OSError):pass

def main():
    def stop(*_):
        global running
        running=False
    signal.signal(signal.SIGTERM,stop)
    for f in (watch,commands):threading.Thread(target=f,daemon=True).start()
    while running:
        try:
            with connection(port()) as dev:stream(dev)
        except BrokenPipeError:break
        except (OSError,ValueError,termios.error,subprocess.SubprocessError) as e:
            publish('串口占用' if isinstance(e,BlockingIOError) else '等待连接',0,0)
            time.sleep(1)
if __name__=='__main__':main()
