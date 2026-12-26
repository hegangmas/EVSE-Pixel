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
   cuts.append(opening(1.6,-1,5))
 return g-M.batch_boolean(cuts,m.OpType.Add)
# Front view in board coordinates. PCB z 4.8..6.4
def pair(a):return a+a.mirror((1,0,0)).translate((48,0,0))
front=rounded(-5,-3,58,74,5.5,-.2,12.8)-rounded(-3,-1,54,70,3.5,1.6,14)
# Flat sheet on existing ledge
def window(a,r,z,Z):return rounded(cx-a,cy-a,2*a,2*a,r,z,Z)
front-=window(17.2,2.15,-1,3)+window(18.1,3.05,.6,3)
white=window(17.85,2.8,.6,1.2)
# Separate black grid. Bottom side relief follows Case 3.
ribs=grid(.6)-box(12.6,27,3.2,22.3,30,7)-box(25.9,27,3.2,29.2,30.65,7)
# side wings resting at the PCB margins, 0.1 nominal float
wing=M.batch_hull([box(7.45,35,1.2,8,54,1.3),box(5.45,35,4.4,8,54,4.6)])
ribs+=pair(wing+box(5.6,36,4.4,7.95,53,4.7))
# rounded USB opening in XZ
# Low profile ears on the far edge. Both print flat with the grid.
for x,slot in [(12,0),(33,.5)]:
 y=65.4
 front-=box(x-3.55,62,.6,x+3.55,68.65,2)

 ear=rounded(x-3,61.25,6,6.85,1.2,.6,3.2)
 hole=M.batch_hull([cyl(x+i,y,0,1.4,4) for i in [-slot,slot]])
 ribs+=(ear-hole)
 front+=cyl(x,y,.4,1.2,3.4)+M.cylinder(.6,1.2,.7,quality=48).translate((x,y,3.4))
ribs-=box(0,20,-1,50,70,1.2)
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
# Front coordinates mapped from landscape (u,v), origin upper left.
def stamp():
 bars=[]
 for line,word in enumerate(['PIXEL','LAB']):
  for j,ch in enumerate(word):
   def rect(l,t,r,b):
    x=53-34.6-5.6*line;y=71-47-3.7*j
    return box(x-b,y-r,-.3,x-t,y-l,.2)
   top=rect(0,0,2.9,.8); mid=rect(0,1.5,2.9,2.3);bottom=rect(0,3,2.9,3.8)
   left=rect(0,0,.8,3.8);right=rect(2.1,0,2.9,3.8)
   if ch=='X':
    for flip in [1,-1]:
     for k,offset in enumerate([0,.52,1.04,.52,0]):
      a=offset if flip==1 else 2.1-offset
      bars.append(rect(a,k*.72,a+.8,k*.72+.92))
   else:
    bars.extend({'P':[left,top,mid,rect(2.1,0,2.9,2.3)],'I':[top,bottom,rect(1.05,0,1.85,3.8)],'E':[left,top,mid,bottom],'L':[left,bottom],'A':[left,right,top,mid],'B':[left,right,top,mid,bottom]}[ch])
 return M.batch_boolean(bars,m.OpType.Add)
logo=stamp()
assert len(logo.decompose())==8
front-=logo
coupon=rounded(6,3,17,24,2,-.2,1.4)-logo
save('07_paint_test',coupon.mirror((1,0,0)))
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
 return M.batch_hull([sl(-.79,10,10.02),sl(-1.85,11.1,11.4),sl(-.79,11.47,11.49)])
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
for a,b in [(white,front),(white,ribs),(ribs,front),(pcb,ribs),(pcb,white),(lid,ribs)]:
 check(a,b,'insert')
for x,y in leds:check(ribs,box(x-1.1,y-1.3,3,x+1.1,y+1.3,4.8),'grid')
save('01_front',front.mirror((1,0,0)))
save('02_back',lid.mirror((0,0,1)))
caps=M()
for i,r in enumerate([3.25,3.30,3.35]):
 shoulder=1.6-(3.45-r)
 cap=cyl(0,0,-.2,r,shoulder)+M.cylinder(2.2-shoulder,r,4.05,quality=48).translate((0,0,shoulder))+cyl(0,0,2.19,4.05,2.4)+cyl(0,0,2.3,1.45,3.2)
 for dz in [0,.2,.4]:check(front,cap.translate((bx,by,dz)),'key')
 caps+=cap.translate((13*i,0,0))
save('03_keys_65_66_67',caps,3)
save('04_grid',ribs.mirror((1,0,0)))
save('05_white',white.mirror((1,0,0)))
# Disposable rails: 0.35 lateral clearance and one empty layer
rails=pair(box(6.7,69.15,11.6,14.8,70.65,12.6)+box(12.7,-2.65,11.6,18.3,-1.15,12.6))
check(lid,rails,'rails')
save('02_back_supported',(lid+rails).mirror((0,0,1)),5)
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
parts=[]
for name,x,y in [('01_front',0,0),('02_back_supported',66,0),('03_keys_65_66_67',0,82),('04_grid',50,82)]:
 f=p/(name+'.stl')
 t=tr.load(f);t.apply_translation([x,y,0]);parts.append(t)
for i,t in enumerate(parts):
 for b in parts[:i]:assert np.any(t.bounds[0]>=b.bounds[1]+3) or np.any(b.bounds[0]>=t.bounds[1]+3)
plate=tr.util.concatenate(parts)
plate.export('Black.stl')
assert tr.load('Black.stl').is_volume
print(plate.extents)
# Rotate about optical centre. Flipped grid reflects X and reverses Z.
for k in range(4):
 for flip in [False,True]:
  if not k and not flip: continue
  g=ribs.translate((-cx,-cy,-2.95)).rotate((0,180 if flip else 0,90*k)).translate((cx,cy,2.95))
  vol=((front+white)^g).volume()
  print('wrong orientation',k,flip,round(vol,2))
  assert vol>.1
for dz in np.arange(.1,5,.1):
 check(front,white.translate((0,0,dz)),'window insertion')
 check(front+white,ribs.translate((0,0,dz)),'grid insertion')

assert abs(white.volume()-.6*white.slice(.9).area())<.001
for k in [90,180,270]:
 w=white.translate((-cx,-cy,0)).rotate((0,0,k)).translate((cx,cy,0))
 check(w,ribs,'flat')
 check(w,front,'flat')
# One lower spring and one upper hook, print orientation and clearances unchanged.
test=(lid+rails)^box(-4,-4,10,20,5,13)
test+=((lid+rails)^box(5,64,10,16,72,13)).translate((0,-55,0))
save('08_snap_test',test.mirror((0,0,1)),4)
