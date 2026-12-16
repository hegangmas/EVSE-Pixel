import json, zipfile, hashlib, csv
from pathlib import Path

root=Path("docs/hardware/RevA")
nets=json.loads((root/"pinout.json").read_text())

def test_manifest():
    for name,sha in json.loads((root/'manifest.json').read_text())['hashes'].items():
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==sha

def test_order():
    path=root/'gd32-rgb8x8-reva-thermal-out-gerber.zip'
    assert hashlib.sha256(path.read_bytes()).hexdigest()=='a9c44fc5b669d43409a5540b936f7d1e8bfe7357a35b4f76668131d3e6273ff7'
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        probe=json.loads(z.read('FlyingProbeTesting.json'))
    pins=next(v['rows'] for v in probe.values() if isinstance(v,dict) and 'PIN_NAME' in v['fields'])
    import gzip
    parts=json.loads(gzip.decompress((root/'release.json.gz').read_bytes()))['components']
    coords={c['designator']:(round(c['x'],6),round(c['y'],6)) for c in parts}
    assert coords=={row[1]:tuple(row[3:5]) for row in probe['components']['rows']}
    actual={}
    for p in pins:
        assert actual.setdefault(p[1],p[6])==p[6]
    assert set(actual)=={r+'_'+n for r,p in nets.items() for n in p} | {'FID1_1','FID2_1','FID3_1'}
    for ref, pads in nets.items():
        for n,net in pads.items():
            value=actual[ref+'_'+n]
            if net:
                assert value==net
            else:
                assert value.startswith('NET_') and list(actual.values()).count(value)==1

def test_map():
    rows=list(csv.DictReader((root/'pixel-map.csv').open()))
    assert len(rows)==64
    assert [int(r[c+'_PWM']) for r in rows for c in 'RGB']==[int(v) for v in Path('shared/pixel_map.inc').read_text().split(',')[:-1]]

