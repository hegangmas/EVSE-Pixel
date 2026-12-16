"""Regenerate RevA references from EPRO2 and a release.json placement capture."""
import csv, json, sys, zipfile, hashlib
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from PIL import Image, ImageDraw

root = Path("docs/hardware/RevA")
def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

data = json.loads(Path(sys.argv[1]).read_text())
parts = {c['designator']: c for c in data['components'] if not c['designator'].startswith('FID')}
bom = {}
for row in csv.DictReader((root/'BOM.csv').open(encoding='utf-8-sig')):
    for ref in row['Designator'].split(','):
        bom[ref] = row['Comment']
assert parts.keys() == bom.keys()
pads, attrs, pages = {}, {}, []
with zipfile.ZipFile(root/'RevA.epro2') as z:
    for line in z.read(next(n for n in z.namelist() if n.endswith('.epru'))).decode().splitlines():
        if line.endswith('|||') or '||' not in line: continue
        h,b = map(json.loads,line[:-1].split('||',1))
        if h['type']=='DOCHEAD':
            doc=b['docType']
            if doc=='SCH_PAGE': pages.append(b['uuid'])
            if doc=='CONFIG': break
        if doc=='PCB' and h['type']=='PAD_NET':
            _,cid,num,_=json.loads(h['id'])
            pads[cid,str(num)]=b['padNet']
        if doc=='SCH_PAGE' and h['type']=='ATTR':
            attrs.setdefault(b['parentId'],{})[b['key']]=b.get('value')
schematic={a['Designator']:a for a in attrs.values() if a.get('Designator') in parts}
assert len(pages)==2 and schematic.keys()==parts.keys()
for ref in ['R9','R11','R12','R13','Y1']:
    assert bom[ref] in schematic[ref].values(), (ref,schematic[ref].get('Value'))
nets={}
for ref,c in parts.items():
    nets[ref]={}
    for pad in c['pads']:
        n=pad['padNumber']
        net=pads.get((c['primitiveId'],n)) or ''
        assert net==pad['net'], (ref,n,net,pad['net'])
        nets[ref][n]=net
def save(name,obj):
    (root/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n')
save('pinout.json',nets)
gpio={5:'PD0',6:'PD1',26:'PB0',28:'PB2',42:'PA9',44:'PA11',45:'PA12',46:'PA13',49:'PA14',58:'PB6',59:'PB7'}
(root/'pinout.md').write_text('# RevA • U1 LQFP64\n\n|脚号|端口|PCB 网络|\n|---|---|---|\n'+''.join(
    f"|{i}|{gpio.get(i,'—')}|{nets['U1'][str(i)] or 'NC'}|\n" for i in range(1,65)))
idx=[]
with (root/'pixel-map.csv').open('w') as f:
    w=csv.writer(f,lineterminator='\n')
    w.writerow('x y ref CS R_SW G_SW B_SW R_PWM G_PWM B_PWM'.split())
    for i in range(64):
        ref='D'+str(i+1)
        x,y=i%8,i//8
        assert abs(parts[ref]['x']-393.8-157.48*x)<.2 and abs(parts[ref]['y']-2330+157.48*y)<.2
        a,r,g,b=[nets[ref][k] for k in '4123']
        cs=int(a[1:])
        sw=[int(n[1:]) for n in (r,g,b)]
        offsets=[16*(s-1)+cs-1 for s in sw]
        idx.extend(offsets)
        w.writerow([x,y,ref,a,r,g,b,*offsets])
assert sorted(idx)==list(range(192))
Path('shared/pixel_map.inc').write_text(''.join(', '.join(map(str,idx[i:i+12]))+',\n' for i in range(0,192,12)))
pdf=Canvas(str(root/'schematic.pdf'),pagesize=(1200,900),invariant=1)
for title,refs,cols,rows in [('Controller and driver',['U1','U2'],2,1),
 ('Power, USB and passives',[k for k in parts if not k.startswith('D') and k not in ('U1','U2')],5,8),
 ('Pixel matrix',['D'+str(i+1) for i in range(64)],8,8)]:
    pdf.setFillColorRGB(.05,.2,.33)
    pdf.setFont('Helvetica-Bold',22)
    pdf.drawString(25,857,'EVSE Pixel   /   RevA     '+title)
    pdf.setFont('Helvetica',11)
    pdf.drawString(25,835,'PCB-derived connectivity schematic   |   identical net labels are connected   |   dash = NC   |   see RevA.epro2 for native sheets')
    for i,ref in enumerate(refs):
        w,h=1150/cols,800/rows
        x,y=25+i%cols*w,814-i//cols*h
        pdf.setFillColorRGB(.92,.96,.98)
        pdf.roundRect(x,y-h+6,w-6,h-6,5,fill=1,stroke=0)
        pdf.setFillColorRGB(.06,.2,.33)
        pdf.setFont('Helvetica-Bold',10)
        pdf.drawString(x+6,y-15,ref+'   '+bom[ref].replace('Ω','R'))
        count=(len(nets[ref])+1)//2
        for j,(n,v) in enumerate(nets[ref].items()):
            xx=x+6+j//count*(w-6)/2
            yy=y-31-j%count*min(21,(h-31)/count)
            pdf.setFont('Courier',9 if cols>2 else 14)
            pdf.drawString(xx,yy,n+' -- '+(v or '-'))
    pdf.showPage()
pdf.save()
im=Image.new('RGB',(1512,1953),'#103440')
draw=ImageDraw.Draw(im)
for k,c in parts.items():
    x,y=c['x']*.8,1953-c['y']*.8
    for p in c['pads']:
        u,v=p['x']*.8,1953-p['y']*.8
        draw.ellipse((u-3,v-3,u+3,v+3),fill='#e6be79')
    draw.text((x,y),k,anchor='mm',fill='white',font_size=16)
im.save(root/'placement.png')
save('manifest.json',dict(sheets=pages,release_sha256=digest(sys.argv[1]),components=len(parts),
 hashes={p.name:digest(p) for p in sorted(root.iterdir()) if p.name!='manifest.json'}))
print('Verified',len(parts),'references and',sum(map(len,nets.values())),'pads')
