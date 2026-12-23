'use strict'
// Локальное начало Web Mercator для точности Canvas. Исходные координаты не меняются.
const X0=3140000,Y0=8260000,R=6378137,halfWorld=Math.PI*R
function project([x,y],crs){
 if(!Number.isFinite(x)||!Number.isFinite(y))throw Error('Некорректная координата')
 if(crs.endsWith('3857'))return [x-X0,Y0-y]
 const rad=Math.PI/180
 let lon=x*rad,lat=y*rad
 if(crs.endsWith('32635')){
  // Обратная проекция UTM 35N, WGS84
  const e=.00669437999014,f=e/(1-e),q=(1-Math.sqrt(1-e))/(1+Math.sqrt(1-e))
  const m=y/(.9996*R*(1-e/4-3*e**2/64-5*e**3/256))
  const b=m+(1.5*q-27*q**3/32)*Math.sin(2*m)+(21*q*q/16-55*q**4/32)*Math.sin(4*m)
    +151*q**3/96*Math.sin(6*m)+1097*q**4/512*Math.sin(8*m)
  const t=Math.tan(b),T=t*t,C=f*Math.cos(b)**2,N=R/Math.sqrt(1-e*Math.sin(b)**2)
  const D=(x-500000)/(.9996*N)
  lat=b-(1+C)*t*(D*D/2-(5+3*T+10*C-4*C*C-9*f)*D**4/24+
    (61+90*T+298*C+45*T*T-252*f-3*C*C)*D**6/720)
  lon=27*rad+(D-(1+2*T+C)*D**3/6+(5-2*C+28*T-3*C*C+8*f+24*T*T)*D**5/120)/Math.cos(b)
 }else if(!/CRS84$|4326$/.test(crs))throw Error('Неизвестная CRS '+crs)
 return [lon*R-X0,Y0-R*Math.asinh(Math.tan(lat))]
}
const metersAt=y=>Math.cosh((Y0-y)/R)
const tiles=new Map()
function basemap(view,g,k){
 const {style:{tiles:s},camera:c,w,h}=view
 if(!s||!navigator.onLine)return
 const z=Math.max(0,Math.min(s.maxZoom,Math.round(Math.log2(k*2*halfWorld/256))))
 const size=2*halfWorld/2**z,step=size*k
 const a=(halfWorld+X0+c.x-w/(2*k))/size,b=(halfWorld-Y0+c.y-h/(2*k))/size
 g.save();g.globalAlpha=s.opacity;g.filter='grayscale(100%)';g.imageSmoothingEnabled=false
 for(let x=Math.floor(a);x<a+w/step;x++)for(let y=Math.floor(b);y<b+h/step;y++){
  const url=s.url.replace('{x}',x).replace('{y}',y).replace('{z}',z)
  let tile=tiles.get(url)
  if(!tile){
   const image=new Image()
   tile={image,views:new Set()}
   image.onload=()=>{for(const v of tile.views)v.draw();tile.views.clear()}
   image.onerror=()=>{tile.views.clear();tile.failed=Date.now()}
   image.src=url
   tiles.set(url,tile)
   if(tiles.size>220)tiles.delete(tiles.keys().next().value)
  }
  if(tile.failed){if(Date.now()-tile.failed>60000)tiles.delete(url);continue}
  if(!tile.image.naturalWidth){tile.views.add(view);continue}
  const left=Math.round((x-a)*step),top=Math.round((y-b)*step)
  g.drawImage(tile.image,left,top,Math.round((x+1-a)*step)-left,Math.round((y+1-b)*step)-top)
 }
 g.restore()
}
function bounds(items){
 return items.reduce((b,i)=>({x:Math.min(b.x,i.x),y:Math.min(b.y,i.y),u:Math.max(b.u,i.u),v:Math.max(b.v,i.v)}),
  {x:Infinity,y:Infinity,u:-Infinity,v:-Infinity})
}
function muted(color){
 const rgb=color.slice(1).match(/../g).map(x=>Math.round(parseInt(x,16)*settings.status.muted+255*(1-settings.status.muted)))
 return 'rgb('+rgb.join(',')+')'
}
// Середина самого широкого внутреннего отрезка на поперечнике полигона.
function interiorPoint(parts,crs){
 let best=0,result
 for(const rings of parts){
  const ys=rings.flatMap(r=>r.map(p=>p[1]))
  let low=Math.min(...ys),high=Math.max(...ys)
  const middle=(low+high)/2
  for(const y of ys){
   if(y<=middle)low=Math.max(low,y)
   else high=Math.min(high,y)
  }
  const y=(low+high)/2,xs=[]
  for(const ring of rings)for(let j=1;j<ring.length;j++){
   const [x1,y1]=ring[j-1],[x2,y2]=ring[j]
   if((y1>y)!==(y2>y))xs.push(x1+(y-y1)*(x2-x1)/(y2-y1))
  }
  xs.sort((a,b)=>a-b)
  for(let i=1;i<xs.length;i+=2)if(xs[i]-xs[i-1]>best){
   best=xs[i]-xs[i-1];result=project([(xs[i]+xs[i-1])/2,y],crs)
  }
 }
 return result
}
function parse(data){
 const crs=data.crs?.properties?.name||'CRS84'
 if(data.type!=='FeatureCollection'||!Array.isArray(data.features)) throw Error('Ожидается FeatureCollection')
 const items=[]
 let missing=0
 for(const {geometry:g,properties} of data.features){
  if(!g){missing++;continue}
  const type=g.type.replace('Multi','')
  const parts=g.type.startsWith('Multi')?g.coordinates:[g.coordinates]
  const props={...properties}
  for(const [key,alias] of Object.entries(settings.attributeAliases||{}))if(alias in props)props[key]=props[alias]
  const item={type,props,path:new Path2D(),points:[],x:Infinity,y:Infinity,u:-Infinity,v:-Infinity}
  if(type==='Polygon'&&('service_name' in props||'srevice_name' in props))item.symbolPoint=interiorPoint(parts,crs)
  item.footprint=crs+JSON.stringify(g.coordinates)
  function point(p){
   const [x,y]=project(p,crs)
   item.x=Math.min(item.x,x);item.y=Math.min(item.y,y)
   item.u=Math.max(item.u,x);item.v=Math.max(item.v,y)
   return [x,y]
  }
  for(const part of parts){
   if(type==='Point'){item.points.push(point(part));continue}
   if(!['Polygon','LineString'].includes(type)) throw Error('Геометрия '+type)
   if(type==='Polygon'&&crs.endsWith('32635')){
    item.area??=0
    part.forEach((ring,index)=>{
     const twice=ring.slice(1).reduce((a,[x,y],j)=>a+ring[j][0]*y-ring[j][1]*x,0)
     item.area+=(index?-1:1)*Math.abs(twice)/2
    })
   }
   for(const ring of type==='Polygon'?part:[part]){
    ring.forEach((p,i)=>{
     const xy=point(p)
     item.path[i?'lineTo':'moveTo'](...xy)
    })
    if(type==='Polygon')item.path.closePath()
   }
  }
  if(!Number.isFinite(item.x))throw Error('Пустая геометрия')
  items.push(item)
 }
 return {items,missing}
}

// Векторные знаки используют те же SVG-пути, что и экспликация.
function drawSymbols(view,symbols,k){
 const {ctx:g,w,h,camera:c,style:s}=view
 const serviceMap=view.serviceMap
 const dense=serviceMap&&symbols.length>45
 // На насыщенной схеме ObjectNat оставляем точки на месте объектов до приближения.
 const compact=view.objectServices&&dense&&k<.09
 const size=serviceMap?Math.max(dense?16:21,Math.min(26,(dense?18:22)+Math.log2(c.k))):view.services?Math.min(26,20+Math.log2(c.k)):Math.min(19,12+Math.log2(c.k))
 const detailed=c.k>=(view.pointsOnly?1.8:view.summary?4.1:5)
 const pins=[]
 view.signs=[]
 symbols.sort((a,b)=>Number(!!b.l.pin)-Number(!!a.l.pin)||Number(b.i.status==='added')-Number(a.i.status==='added'))
 for(const {i,l,p} of symbols){
  const x=w/2+(p[0]-c.x)*k,y=h/2+(p[1]-c.y)*k
  if(x<0||y<0||x>w||y>h)continue
  const added=i.status==='added'
  if(l.id==='parking'&&!l.symbolOnly){
   if(Math.min(i.u-i.x,i.v-i.y)*k<10)continue
   g.save();g.font='bold '+Math.min(16,Math.max(9,Math.floor(Math.min(i.u-i.x,i.v-i.y)*k*.6)))+'px Arial';g.textAlign='center';g.textBaseline='middle'
   g.fillStyle='#fff';g.fillText('P',x,y);g.restore()
   continue
  }
  if(l.pin){
   const r=l.roadStop?(detailed?8:6):(detailed?6.5:4.5)
   pins.push({x,y,r,l,added})
   view.signs.push({a:x,b:y-r*1.85,i,l,r:r+1});continue
  }
  if(compact||(!detailed&&!view.services&&!serviceMap)){
   const r=compact?3:view.summary?4.25:3.25
   g.save();g.beginPath();g.arc(x,y,r,0,Math.PI*2)
   g.fillStyle=i.status==='shared'?muted(l.ink):l.ink;g.fill()
   g.lineWidth=added?1:.85;g.strokeStyle=added?s.status.ring:'white';g.stroke();g.restore()
   view.signs.push({a:x,b:y,i,l,r:r+1});continue
  }
  let a=x,b=y,free=false
  for(let n=0;n<=(serviceMap?(dense?8:32):view.services?96:view.pointsOnly?40:view.summary&&c.k<5?8:30);n++){
   const r=n===0?0:size*(n<=8?1.12:1.12+Math.floor((n-1)/8)*.72)
   a=x+r*Math.cos(n*2.4);b=y+r*Math.sin(n*2.4)
   const pad=serviceMap?size/2:0
   if(a<pad||a>w-pad||b<pad||b>h-pad)continue
   if(!view.signs.some(m=>Math.hypot(m.a-a,m.b-b)<size+1)){free=true;break}
  }
  if(!free){
   if(serviceMap)continue
   if(view.signs.some(m=>Math.hypot(m.a-x,m.b-y)<m.r+2))continue
   g.save();g.fillStyle=l.ink;g.beginPath();g.arc(x,y,3,0,Math.PI*2);g.fill();g.restore()
   view.signs.push({a:x,b:y,i,l,r:4});continue
  }

  view.signs.push({a,b,i,l,r:size/2})
  g.save()
  if(a!==x||b!==y){
   g.beginPath();g.moveTo(x,y);g.lineTo(a,b);g.strokeStyle=l.ink;g.lineWidth=.85;g.stroke()
  }
  g.translate(a,b)
  g.beginPath();g.arc(0,0,size/2,0,Math.PI*2)
  g.fillStyle='white';g.fill()
  g.strokeStyle='white';g.lineWidth=1;g.stroke()
  g.beginPath();g.arc(0,0,size/2-1.6,0,Math.PI*2)
  g.fillStyle=i.status==='shared'?muted(l.ink):l.ink;g.globalAlpha=1;g.fill()
  if(i.status==='added'){
   g.beginPath();g.arc(0,0,size/2+.25,0,Math.PI*2)
   g.strokeStyle=s.status.ring;g.lineWidth=1.65;g.stroke()
  }
  g.globalAlpha=1;g.scale(size/34,size/34);g.translate(-12,-12)
  g.strokeStyle='white';g.lineJoin=g.lineCap='round';g.lineWidth=2.2;g.stroke(l.icon)
  g.restore()
 }
 // Точная привязка остановок имеет приоритет над остальными знаками.
 for(const {x,y,r,l,added} of pins){
   g.save();g.translate(x,y)
   g.beginPath();g.moveTo(0,0)
   g.lineTo(-r*.86,-r*1.35);g.arc(0,-r*1.85,r,Math.PI*5/6,Math.PI*13/6)
   g.closePath();g.fillStyle=l.ink;g.fill()
   g.lineWidth=l.roadStop?1.15:.85;g.strokeStyle=added&&!l.roadStop?'#103F56':'white';g.stroke()
   g.beginPath();g.arc(0,-r*1.85,r*.42,0,Math.PI*2);g.fillStyle='white';g.fill()
   g.restore()
 }
}
class MapView{
 constructor(canvas,settings,interactive=true){
  this.canvas=canvas
  this.ctx=canvas.getContext('2d')
  this.style=settings
  this.layers=[]
  this.camera={x:0,y:0,k:1}
  new ResizeObserver(()=>this.resize()).observe(canvas)
  this.interactive=interactive;this.controls(interactive)
 }
 resize(){
  const {clientWidth:w,clientHeight:h}=this.canvas
  if(!w||!h)return
  this.w=w;this.h=h;this.d=Math.min(devicePixelRatio,2)
  this.canvas.width=w*this.d;this.canvas.height=h*this.d
  if(this.initialFocus?.length&&this.extent){const items=this.initialFocus;this.initialFocus=null;this.focus(items);return}
  this.dismiss();this.limit();this.draw()
 }
 fit(items){
  if(!items.length)return
  const {x,y,u,v}=bounds(items)
  this.center={x:(x+u)/2,y:(y+v)/2}
  this.camera={...this.center,k:1}
  this.extent=[Math.max(1,u-x),Math.max(1,v-y)]
  this.resize();this.follow()
 }
 focus(items){
  const {x,y,u,v}=bounds(items),[a,b]=this.extent
  const k=Math.min(this.w/Math.max(1,u-x),this.h/Math.max(1,v-y))/Math.min(this.w/a,this.h/b)
  this.camera={x:(x+u)/2,y:(y+v)/2,k:Math.min(this.style.navigation.maxZoom,Math.max(1,k))}
  this.dismiss();this.limit();this.draw();this.follow()
 }
 limit(){
  if(!this.extent||!this.interactive||!this.w)return
  const c=this.camera
  for(const [i,key] of ['x','y'].entries()){
   const span=this.extent[i]
   const m=Math.max(0,span*(.5+this.style.navigation.margin)-(i?this.h:this.w)/this.scale()/2)
   c[key]=this.center[key]+Math.max(-m,Math.min(m,c[key]-this.center[key]))
  }
 }
 scale(){
  const [a,b]=this.extent
  return (this.interactive?this.style.navigation.padding:1)*Math.min(this.w/a,this.h/b)*this.camera.k
 }
 world(x,y){
  const c=this.camera,k=this.scale()
  return [c.x+(x-this.w/2)/k,c.y+(y-this.h/2)/k]
 }
 draw(){
  if(!this.w||!this.extent||this.pending)return
  this.pending=requestAnimationFrame(()=>{
   this.pending=0
   const {ctx:g,w,h,d,camera:c,style:s}=this,k=this.scale()
   g.setTransform(d,0,0,d,0,0)
   g.fillStyle=s.background;g.fillRect(0,0,w,h)
   if(this.interactive)basemap(this,g,k)
   g.save();g.translate(w/2,h/2);g.scale(k,k);g.translate(-c.x,-c.y)
   const [x,y]=this.world(-10,-10),[u,v]=this.world(w+10,h+10)
   this.visible=[]
   const context=[]
   const symbols=[]
   for(const l of this.layers){
    if(!l.on)continue
    if(l.id==='mask'){
     const p=new Path2D()
     p.rect(x,y,u-x,v-y)
     for(const i of l.items)p.addPath(i.path)
     g.save();g.globalCompositeOperation=l.blend;g.fillStyle=l.fill;g.globalAlpha=l.opacity
     g.fill(p,'evenodd');g.restore();continue
    }
    g.lineJoin=l.round?'round':'bevel';g.lineCap=l.round?'round':'square'
    g.fillStyle=l.fill||'transparent';g.strokeStyle=l.stroke||'transparent'
    g.globalAlpha=l.opacity??1;g.lineWidth=(l.width||1)/k
    g.setLineDash((l.dash||[]).map(n=>n/k))
    for(const i of l.items){
     if(i.x>u||i.y>v||i.u<x||i.v<y)continue
     if(l.id!=='boundary'&&!l.backdrop&&!l.symbolOnly){
      const target=l.underlayHit?context:this.visible
      target.push([i,l])
     }
     if(l.icon&&l.point){
      g.fillStyle=i.status==='shared'?muted(l.ink):l.ink
      g.strokeStyle=i.status==='added'?s.status.ring:'#fff'
     }

     if(l.icon||l.id==='parking'){
      let origins=i.points
      if(!origins.length){
       if(!i.symbolPoint){
        g.save();g.resetTransform()
        for(let n=1;n<80;n++){
         const a=i.x+(i.u-i.x)*((n*.618034+.882)%1),b=i.y+(i.v-i.y)*((n*.414214+.086)%1)
         if(g.isPointInPath(i.path,a,b,'evenodd')){i.symbolPoint=[a,b];break}
        }
        g.restore()
       }
       origins=i.symbolPoint?[i.symbolPoint]:[]
      }
      for(const p of origins)symbols.push({i,l,p})
      if(l.point||l.symbolOnly)continue
     }
     if(i.points.length){
      for(const p of i.points){
       g.beginPath();g.arc(...p,(l.radius||s.pointRadius)/k,0,Math.PI*2);g.fill();g.stroke()
      }
     }else{
      if(l.fill&&i.type==='Polygon'){
       if(l.peach)g.fillStyle=i.status==='added'?s.newBuilding:l.fill
       g.fill(i.path,'evenodd')
      }
      if(l.casing){
       g.save();g.strokeStyle=l.casing;g.lineWidth=(l.width+.9)/k;g.stroke(i.path);g.restore()
      }
      if(l.stroke)g.stroke(i.path)
      if(l.newOutline&&i.status==='added'){
       g.save();g.globalAlpha=1;g.strokeStyle='#70422D';g.lineWidth=1.55/k;g.stroke(i.path);g.restore()
      }
     }
    }
   }
   if(context.length)this.visible=context.concat(this.visible)
   if(!this.interactive&&this.districts){
    g.save();g.globalAlpha=1;g.lineJoin='round';g.strokeStyle=s.districts.color;g.lineWidth=s.districts.overviewWidth/k
    g.setLineDash([]);g.stroke(this.districts)
    g.setLineDash([]);g.fillStyle=s.districts.color;g.lineWidth=.85/k;g.strokeStyle='white'
    for(const p of this.newPoints){g.beginPath();g.arc(...p,2.4/k,0,Math.PI*2);g.fill();g.stroke()}
    g.restore()
   }
   if(this.selection){
    g.setLineDash([]);g.beginPath();g.arc(...this.selection,s.radiusMeters*metersAt(this.selection[1]),0,Math.PI*2)
    g.fillStyle=g.strokeStyle=s.selection;g.globalAlpha=.09;g.fill()
    g.globalAlpha=1;g.lineWidth=2/k;g.stroke()
   }
   g.restore()
   drawSymbols(this,symbols,k)
   if(!this.interactive)return
   if(this.outlines?.length){
    // Затемняем окружение вместе со знаками, оставляя исходные цвета внутри границ.
    g.save();g.translate(w/2,h/2);g.scale(k,k);g.translate(-c.x,-c.y)
    const path=new Path2D()
    for(const b of this.outlines)path.addPath(b.path)
    const outside=new Path2D(path)
    outside.rect(x,y,u-x,v-y)
    g.fillStyle='rgba(30,33,36,.46)';g.fill(outside,'evenodd')
    g.lineJoin='round';g.setLineDash([])
    g.lineWidth=2.2/k;g.strokeStyle='#ffffffde';g.stroke(path)
    g.lineWidth=s.districts.width/k;g.strokeStyle=s.districts.color;g.stroke(path)
    g.restore()
   }
   const px=k*metersAt(c.y)
   const max=Math.min(116,w*.39)/px
   const power=10**Math.floor(Math.log10(max))
   const length=([10,7.5,5,4,3,2,1.5,1].find(n=>n*power<=max)||1)*power
   const span=length*px
   g.save();g.translate(16,h-15)
   g.fillStyle='rgba(255,255,255,.82)'
   g.beginPath();g.roundRect(-9,-25,span+25,32,5);g.fill()
   g.strokeStyle=g.fillStyle='#393939';g.lineWidth=1
   g.font='10px "Segoe UI",sans-serif'
   g.beginPath();g.moveTo(0,0);g.lineTo(span,0)
   for(let j=0;j<=4;j++){g.moveTo(span*j/4,0);g.lineTo(span*j/4,j%2?-3:-5)}
   g.stroke()
   g.fillText('0',-2,-9)
   g.textAlign='right';g.fillText(format(length)+' м',span+6,-9)
   g.restore()
  })
 }
 hit(x,y){
  const sign=this.signs?.find(m=>Math.hypot(m.a-x,m.b-y)<=m.r)
  if(sign)return [sign.i,sign.l]
  const [a,b]=this.world(x,y),g=this.ctx,r=6/this.scale()
  g.save();g.resetTransform();g.lineWidth=r*1.5
  const result=this.visible?.findLast(([i,l])=>{
   if(i.x>a+r||i.u<a-r||i.y>b+r||i.v<b-r)return false
   if(i.points.length)return i.points.some(([u,v])=>Math.hypot(u-a,v-b)<=r)
   if(i.type==='LineString'||l.outline)return g.isPointInStroke(i.path,a,b)
   return g.isPointInPath(i.path,a,b,'evenodd')
  })
  g.restore();return result
 }
 controls(interactive){
  const el=this.canvas,tip=el.parentElement.querySelector('.tip')
  let drag,pinch
  const fingers=new Map()
  // Пересчитываем масштаб вокруг точки между пальцами, сохраняя её на карте.
  function gesture(){
   const [[x,y],[u,v]]=fingers.values()
   return {x:(x+u)/2,y:(y+v)/2,distance:Math.max(1,Math.hypot(u-x,v-y))}
  }
  const lift=e=>{
   if(!fingers.delete(e.pointerId)||!pinch)return false
   pinch=null
   const last=fingers.values().next().value
   drag=last?{x:last[0],y:last[1],c:{...this.camera},moved:true}:null
   return true
  }
  this.dismiss=()=>{tip.hidden=true;tip.classList.remove('fixed')}
  tip.onclick=this.dismiss
  this.follow=()=>{
   if(this.circle&&this.pointer&&this.extent)this.pick(this.world(...this.pointer))
  }
  const change=()=>{this.dismiss();this.limit();this.draw();this.move?.(this.camera);this.follow()}
  el.onpointerenter=e=>{this.pointer=[e.offsetX,e.offsetY];this.follow()}
  const zoom=(factor,x=this.w/2,y=this.h/2)=>{
   if(!this.extent||!interactive)return
   const [a,b]=this.world(x,y),c=this.camera
   c.k=Math.min(this.style.navigation.maxZoom,Math.max(1,c.k*factor))
   const [u,v]=this.world(x,y);c.x+=a-u;c.y+=b-v;change()
  }
  el.parentElement.querySelectorAll('.zoom button').forEach((btn,i)=>btn.onclick=()=>zoom(i ? 1/1.5 : 1.5))
  if(interactive)el.onwheel=e=>{e.preventDefault();this.pointer=[e.offsetX,e.offsetY];zoom(Math.exp(-Math.sign(e.deltaY)*.24),e.offsetX,e.offsetY)}
  el.onkeydown=e=>{
   if(['+','=','-'].includes(e.key))zoom(e.key==='-' ? 1/1.4 : 1.4)
  }
  el.onpointerdown=e=>{
   if(!this.extent||e.button!==0)return
   if(interactive&&e.pointerType==='touch'){
    if(fingers.size>=2)return
    fingers.set(e.pointerId,[e.offsetX,e.offsetY])
   }else if(!e.isPrimary)return
   el.setPointerCapture(e.pointerId)
   if(fingers.size===2){
    pinch=gesture();drag=null
    this.dismiss()
    return
   }
   drag={x:e.offsetX,y:e.offsetY,c:{...this.camera}}
  }
  const hitAt=(x,y)=>(this.viewAt?.(x)||this).hit(x,y)
  function show(x,y,result,fixed=false){
   tip.hidden=!result
   tip.classList.toggle('fixed',fixed&&!!result)
   if(!result)return
   tip.textContent=result[1].card(result[0])
   tip.title=fixed?'Нажмите, чтобы закрыть':''
   tip.scrollTop=0
   tip.style.left=Math.max(2,Math.min(x+12,el.clientWidth-tip.offsetWidth-4))+'px'
   tip.style.top=Math.max(2,Math.min(y+12,el.clientHeight-tip.offsetHeight-4))+'px'
  }
  el.onpointermove=e=>{
   if(!this.extent)return
   const x=e.offsetX,y=e.offsetY
   if(fingers.has(e.pointerId)){
    fingers.set(e.pointerId,[x,y])
    if(pinch){
     const next=gesture(),c=this.camera
     const [a,b]=this.world(pinch.x,pinch.y)
     c.k=Math.min(this.style.navigation.maxZoom,Math.max(1,c.k*next.distance/pinch.distance))
     const [u,v]=this.world(next.x,next.y)
     c.x+=a-u;c.y+=b-v
     this.pointer=[next.x,next.y];pinch=next;change()
     return
    }
   }else if(!e.isPrimary||fingers.size)return
   this.pointer=[x,y]
   if(!drag)this.follow()
   if(drag){
    if(Math.hypot(x-drag.x,y-drag.y)>=5)drag.moved=true
    if(!interactive||!drag.moved)return
    this.camera.x=drag.c.x+(drag.x-x)/this.scale()
    this.camera.y=drag.c.y+(drag.y-y)/this.scale()
    change()
   }else if(!this.circle&&!tip.classList.contains('fixed')&&e.pointerType==='mouse')show(x,y,hitAt(x,y))
  }
  el.onpointerup=e=>{
   if(fingers.size&&!fingers.has(e.pointerId))return
   if(lift(e)||!drag)return
   const x=e.offsetX,y=e.offsetY,click=!drag.moved&&Math.hypot(x-drag.x,y-drag.y)<5
   drag=null
   if(click){
    const hit=hitAt(x,y)
    show(x,y,hit,true)
    if(this.circle)this.pick(this.world(x,y))
   }
  }
  el.onpointercancel=e=>{if(!lift(e))drag=null}
  el.onlostpointercapture=e=>{if(fingers.has(e.pointerId)&&!lift(e))drag=null}
  el.onpointerleave=()=>{this.pointer=null;if(!tip.classList.contains('fixed'))this.dismiss()}
 }
}
