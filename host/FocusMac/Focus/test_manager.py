import manager as m
from manager import Pool,choose,time,json,Path
from tempfile import TemporaryDirectory
from datetime import datetime,timezone
with TemporaryDirectory() as d:
    base=Path(d)
    folder=base/'sessions/2026/01/01'
    folder.mkdir(parents=True)
    pool=Pool(base)
    now=time.time()
    def emit(n,event,age=0):
        p=folder/('rollout-'+str(n)*36+'.jsonl')
        with p.open('a') as f:
            print(json.dumps(dict(timestamp=datetime.fromtimestamp(now-age,timezone.utc).isoformat(),type='event_msg',payload=dict(type=event))),file=f)
    emit(1,'approval_request')
    emit(2,'task_started')
    emit(3,'task_failed')
    emit(4,'task_complete',30)
    a=pool.scan(now)
    assert choose(a)['mode']==4 and choose(a,'2'*36)['mode']==1
    assert choose(a,'4'*36)==None
    emit(2,'task_complete')
    assert choose(pool.scan(now))['mode']==4
    emit(1,'approval_resolved')
    assert choose(pool.scan(now))['mode']==6
    emit(3,'turn_aborted')
    assert choose(pool.scan(now))['mode']==5
    assert choose(pool.scan(now+7))['mode']==1
    assert choose(pool.scan(now+130)) is None
    emit(1,'approval_request')
    assert choose(pool.scan(now+130))['mode']==4
    m.rows=pool.scan(now)
    import io,sys
    for cmd,expected in [('mute',-1),('auto',4),('pin:'+'2'*36,5),('preview',0),('auto',4)]:
        sys.stdin=io.StringIO(cmd+'\n')
        m.commands()
        assert m.current(time.monotonic())[0]==expected
    print('4 sessions, priority, expiry, pin, mute, preview OK')
