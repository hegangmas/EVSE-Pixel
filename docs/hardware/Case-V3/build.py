import manifold3d as m, trimesh as tr, numpy as np, csv, glob
from pathlib import Path
M=m.Manifold
p=Path('STL');p.mkdir(exist_ok=True)
def box(x,y,z,X,Y,Z):return M.cube((X-x,Y-y,Z-z)).translate((x,y,z))
def cyl(x,y,z,r,H):return M.cylinder(H-z,r,quality=48).translate((x,y,z))
def rounded(x,y,w,h,r,z,Z):
 return M.batch_hull([cyl(i,j,z,r,Z) for i in (x+r,x+w-r) for j in (y+r,y+h-r)])
def save(name,g,n=1):
 g=g.simplify(0.001)
 assert g.status()==m.Error.NoError
 a=g.to_mesh();t=tr.Trimesh(a.vert_properties[:,:3],a.tri_verts)
 t.apply_translation(-t.bounds[0]);f=p/(name+'.stl');t.export(f)
 t=tr.load(f)
 print(name,t.extents.round(2),round(t.volume/1000,2),len(g.decompose()),flush=True)
 assert t.is_volume and len(g.decompose())==n
holes=[(x,y) for x in [2.921,45.085] for y in [2.921,59.0804]]
cx=24.003;cy=45.182
with open('led.csv',encoding='utf-8-sig') as f:
 leds=[(float(a[:-2]),float(b[:-2])) for d,a,b,*_ in list(csv.reader(f)) if d.startswith('D')]
assert len(leds)==64
for i,(x,y) in enumerate(leds):assert abs(x-(cx-14+i%8*4))<.003 and abs(y-(cy+14-i//8*4))<.003
def grid(z):
 g=box(cx-16.6,cy-16.6,z,cx+16.6,cy+16.6,4.6)
 cuts=[]
 for i in range(-14,15,4):
  for j in range(-14,15,4):
   def opening(r,a,b):return box(cx+i-r,cy+j-r,a,cx+i+r,cy+j+r,b)
   cuts.append(opening(1.4,-1,4.2)+M.batch_hull([opening(1.4,4.19,4.2),opening(1.6,4.6,4.61)]))
 return g-M.batch_boolean(cuts,m.OpType.Add)
# Front view in board coordinates. PCB z 4.8..6.4
def pair(a):return a+a.mirror((1,0,0)).translate((48,0,0))
front=rounded(-5,-3,58,74,5.5,0,12.8)-rounded(-3,-1,54,70,3.5,1.6,14)
front-=box(cx-16,cy-16,.6,cx+16,cy+16,3)
ribs=grid(.3)-box(12.6,27,3.2,22.3,30,7)-box(25.9,27,3.2,29.2,30.65,7)
front+=ribs
# rounded USB opening in XZ
def usb(w,h,r,y,Y,z=3.5):
 return rounded(18.542-w/2,z-h/2,w,h,r,0,Y-y).rotate((90,0,0)).translate((0,Y,0))
front-=usb(11.5,5.8,1.45,-5,1)
front-=box(11,-1,.6,26,10,4)
for x,y in holes:
 front+=cyl(x,y,1,2.35,4.8)
 if y>50:
  pin=cyl(x,y,4.6,1.075,5.6)+M.cylinder(.4,1.075,.75,quality=40).translate((x,y,5.6))
  if x>40:pin=pin^box(x-.85,55,4,x+.85,62,7)
  front+=pin
bx,by=41.021,21.361
front-=cyl(bx,by,-1,3.45,3)
for y in (5,53):front+=pair(box(48.8,y,1,51.2,y+10,10))
lid=rounded(-2.8,-.8,53.6,69.6,3.3,10,12.6)
# blind top receivers, lower release windows
front-=pair(box(6.5,68,9.4,15,70.35,11.6))
front-=pair(box(12.3,-4,9.5,18.7,0,11.6))
lid+=pair(box(7,68,10,14.5,70,11.4))
# two in-plane spring tongues
lid-=pair(box(1,0.8,9,19,2.25,14)+box(18,-2,9,19,2.25,14)+cyl(1.1,1.525,9,.8,14))
def lug():
 def sl(y,z,Z):return box(13,y,z,18,.35,Z)
 return M.batch_hull([sl(-.79,10,10.02),sl(-1.85,11.1,11.4),sl(-.79,11.56,11.58)])
lid+=pair(lug())
for x,y in holes+[(bx,by)]:
 lid+=cyl(x,y,6.6,2.25,10.2)
def check(a,b,label):
 v=(a^b).volume()
 assert v<.00001,(label,v)
check(front,lid,'assembled')
for x,y in leds:check(front,box(x-1.1,y-1.3,3,x+1.1,y+1.3,4.8),'LED')
pcb=box(0,0,4.8,48.006,62.0014,6.4)
for x,y in holes:pcb-=cyl(x,y,4,1.206,7)
check(front,pcb,'board');check(lid,pcb,'back')
check(front,usb(10.5,4.8,1.1,-20,-.1,3.2),'plug')
check(front,box(14,-.5,1.1,23,8,4.8),'socket')
save('01_front',front.mirror((1,0,0)))
save('02_back',lid.mirror((0,0,1)))
caps=M()
for i,r in enumerate([3.25,3.30,3.35]):
 shoulder=1.6-(3.45-r)
 cap=cyl(0,0,0,r,shoulder)+M.cylinder(2.2-shoulder,r,4.05,quality=48).translate((0,0,shoulder))+cyl(0,0,2.19,4.05,2.4)+cyl(0,0,2.3,1.45,3.2)
 for dz in [0,.2,.4]:check(front,cap.translate((bx,by,dz)),'key')
 caps+=cap.translate((13*i,0,0))
save('03_keys_65_66_67',caps,3)
from math import sin,cos,radians
a=radians(12);c=cos(a);s=sin(a)
def local(u,v,U,V):return box(u,v,0,U,V,10).rotate((0,0,-12)).translate((16,44,0))
foot=box(0,0,0,62,5,10)+M.batch_hull([local(-4,-6,17,0),box(4,3,0,55,5,10)])+local(-4,-3,0,10)+local(13.5,-3,17.5,31)
save('04_feet_pair',foot+foot.translate((68,0,0)),2)
# Packed for A1, all parts already bed-oriented
parts=[]
for f,(x,y) in zip(sorted(p.glob('0*.stl')),[(2,80),(70,80),(80,158),(0,0)]):
 t=tr.load(f)
 assert t.is_volume and abs(t.bounds[0,2])<.001
 t.apply_translation([x,y,0]);parts.append(t)
for i,t in enumerate(parts):
 for b in parts[:i]:assert np.any(t.bounds[0]>=b.bounds[1]+3) or np.any(b.bounds[0]>=t.bounds[1]+3)
plate=tr.util.concatenate(parts)
plate.export('A1_Case3_All.stl')
assert tr.load('A1_Case3_All.stl').is_volume
print(plate.extents)
# Check tilt with lower spring heads retracted (rigid clearance only)
def tilt(obj,deg,dy=0):
 return obj.translate((0,-69,-12.6)).rotate((-deg,0,0)).translate((0,69+dy,12.6))
body=lid-box(-5,-4,9,55,-.8,14)
for d in [0,.25,.5,.75,1,1.5,2,3,4,5,6,7,8,9,10]:
 a=tilt(body,d)
 check(front,a,('tilt',d))
 check(pcb,a,('pcb',d))
for dy in np.arange(-2,0,.1):
 a=tilt(body,10,dy)
 check(front,a,('slide',dy))
 check(pcb,a,('pcb slide',dy))
tr.util.concatenate(parts[:3]).export('Case3_Core.stl')
assert tr.load('Case3_Core.stl').is_volume
for name in ['01_front','02_back','03_keys_65_66_67','04_feet_pair']:
 print(name,tr.load(p/(name+'.stl')).is_watertight)
