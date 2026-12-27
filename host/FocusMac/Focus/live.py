"""Local Focus display. No uploads or session content logging."""
import sys,time,re,signal,fcntl,termios
from pathlib import Path
from demo import frame,names,RING_SECONDS,Output,duration
root=Path(__file__).resolve().parent
sys.path.insert(0,str((root.parent/'EVSE-Pixel' if (root.parent/'EVSE-Pixel').exists() else root.parents[2])))
from host.ambient.codex import CodexRolloutSource,extract_event_types,CLEAR_EVENTS,EVENT_STATE_MAP
from host.lib.serial_v1 import connection,find_port

class Focus(CodexRolloutSource):
    mode=1
    def _switch_to(self,path):
        self.mode=1
        super()._switch_to(path)
    def _apply_line(self,line,now):
        super()._apply_line(line,now)
        types=extract_event_types(line)
        if not types:return
        e=types[-1]
        if e in ('function_call','custom_tool_call','tool_call'):
            name=re.search(rb'"name"\s*:\s*"([\w.]+)"',line[:512])
            tool=name.group(1) if name else b''
            if tool.endswith((b'request_user_input',b'request_user_input_async')):
                self._state='waiting_input'
            else:self.mode=3 if tool.endswith(b'apply_patch') else 2
        elif e in ('patch_apply_begin',):self.mode=3
        elif e in ('local_shell_call','exec_command_begin','web_search_call','mcp_tool_call_begin','web_search_begin'):self.mode=2
        elif e in ('function_call_output','custom_tool_call_output','exec_command_end','patch_apply_end','mcp_tool_call_end','web_search_end'):
            if self._state=='thinking':
                self.mode=1
                self._last_event_at=now
        elif e in CLEAR_EVENTS or e in EVENT_STATE_MAP:self.mode=1
    def effect(self,now):
        s=self.poll(now)
        if not s:return 0
        if s.state=='done':return 5 if now-s.timestamp<6 else 0
        if s.expired(now):return 0
        return dict(thinking=self.mode,waiting_input=4,error=6).get(s.state,0)

# Avoid macOS background timer coalescing for display deadlines.
import select
timer=select.kqueue() if sys.platform=="darwin" else None
def wait_frame(seconds):
    if seconds<=0:return
    if timer is None:return time.sleep(seconds)
    event=select.kevent(1,filter=select.KQ_FILTER_TIMER,
        flags=select.KQ_EV_ADD|select.KQ_EV_ONESHOT,
        fflags=0x02|0x20,data=max(1,int(seconds*1000000)))
    timer.control([event],1,None)

def display(dev,source):
    output=Output(dev)
    prev=None
    poll=report=hold=0
    preview=root/'preview-ring'
    pair=root/'preview-pair'
    paired=pair.exists()
    until=0
    full=root/'preview-all'
    cycling=full.exists()
    if cycling:
        full.unlink()
        begin=time.monotonic()
        span=sum(duration)
        until=begin+span*6
        print("全部灯效循环 6 轮",flush=True)
    elif paired:
        pair.unlink()
        begin=time.monotonic()
        span=10+2*RING_SECONDS
        until=begin+span*6
        print("待命与光环交替预览",flush=True)
    elif preview.exists():
        preview.unlink()
        until=time.monotonic()+RING_SECONDS*24
        print("光环预览 24 周期",flush=True)
    print(dev.command('status'),flush=True)
    usb=[]
    deadline=time.monotonic()
    last=None
    intervals=[]
    try:
        while True:
            now=time.monotonic()
            if now>=poll:
                if now>=until:
                    mode=source.effect(time.time())
                elif cycling:
                    phase=(now-begin)%span
                    mode=next(i for i in range(len(duration)) if phase<sum(duration[:i+1]))
                elif paired:
                    mode=int((now-begin)%span>=10)
                else:mode=1
                poll=now if cycling and now<until else now+.2
                if mode!=prev and (mode!=1 or now>=hold):
                    start=now
                    hold=now+1.6 if mode in (2,3) else now
                    prev=mode
                    print(time.strftime('%T'),names[prev],flush=True)
            elapsed=now-start
            sent=time.monotonic()
            output.send(prev,elapsed%8 if prev==4 else elapsed)
            if last is not None:
                intervals.append((sent-last)*1000)
                usb.append((time.monotonic()-sent)*1000)
            last=sent
            if len(intervals)>=100:
                a=sorted(intervals)
                if now<until or now>=report:print('send ms avg/p95/max',*(round(x,2) for x in (sum(a)/len(a),a[94],a[-1])), "usb ms", round(sum(usb)/len(usb),2),flush=True)
                intervals.clear();usb.clear()
            if now>=report:
                print(dev.command('status'),flush=True)
                report=now+30
            # Absolute deadlines avoid accumulating sleep and USB timing errors.
            period=1/60
            deadline+=period
            current=time.monotonic()
            if deadline<=current:
                deadline=current+period
            wait_frame(deadline-current)
    finally:
        try:output.restore()
        except (ValueError,OSError):pass

def main():
    lock=open(root/'live.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    def stop(*_):raise SystemExit
    for sig in (signal.SIGTERM,signal.SIGHUP):signal.signal(sig,stop)
    source=Focus()
    last=None
    while True:
        try:
            port=find_port()
            with connection(port) as dev:
                last=None
                display(dev,source)
        except (RuntimeError,OSError,ValueError,termios.error) as ex:
            if type(ex)!=last:print('waiting',type(ex).__name__,flush=True)
            last=type(ex)
            time.sleep(3)
if __name__=='__main__':main()
