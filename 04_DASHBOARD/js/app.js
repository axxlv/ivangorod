'use strict'
// На GitHub Pages и с диска используем один снимок. Локальный сервер читает файлы для проверки правок.
async function unpack(){
 const binary=atob(document.querySelector('#offline').textContent.trim())
 const bytes=Uint8Array.from(binary,ch=>ch.charCodeAt(0))
 const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
 return new Response(stream).json()
}
let snapshot
const $=s=>document.querySelector(s)
const make=(tag,text,parent)=>{
 const node=document.createElement(tag)
 node.textContent=text
 parent.append(node)
 return node
}
const json=async path=>{
 if(location.protocol==='file:'||(location.hostname?.endsWith('.github.io')&&typeof DecompressionStream==='function')){
  snapshot??=unpack()
  const data=await snapshot
  if(!Object.hasOwn(data,path))throw Error('Файл отсутствует в автономной версии: '+path)
  return data[path]
 }
 const response=await fetch(path)
 if(!response.ok)throw Error(path+' · '+response.status)
 return response.json()
}
const states=['existing','masterplan']
const titles=['Существующее положение','Мастер-план']
const format=n=>n.toLocaleString('ru-RU',{maximumFractionDigits:2})
const cache=new Map()
let settings,catalog,overview,sides,active,version=0,mode=0,category,anchor
const serviceGroup={}
const fields={name:'Название',address:'Адрес',number_of_floors:'Этажей',population:'Население',
 population_rosstat:'Население по Росстату',footprint_area:'Площадь застройки, м²',living_area:'Жилая площадь, м²',
 non_living_area:'Нежилая площадь, м²',build_floor_area:'Сумма площадей этажей, м²',FID:'Код квартала',
 highway_type:'Тип дороги',railway:'Железная дорога',service:'Назначение',usage:'Использование',
 capacity:'Вместимость',function:'Функция',CLASSID:'Код зоны',description:'Описание',water:'Тип водоёма'}
const capitalize=value=>String(value).trim().replace(/[а-яёa-z]/iu,letter=>letter.toLocaleUpperCase('ru'))
// Названия классов в исходных данных остаются ключами цветовой шкалы.
const morphotypes={
 'low-rise low-density residential':'Малоэтажная жилая застройка низкой плотности',
 'low-rise low-density mixed-use':'Малоэтажная смешанная застройка низкой плотности',
 'low-rise low-density non-residential':'Малоэтажная нежилая застройка низкой плотности',
 'mid-rise low-density residential':'Среднеэтажная жилая застройка низкой плотности',
 'mid-rise low-density mixed-use':'Среднеэтажная смешанная застройка низкой плотности',
 'high-mid-rise low-density residential':'Жилая застройка повышенной этажности и низкой плотности',
 'mid-rise non-residential':'Среднеэтажная нежилая застройка',
 'individual residential':'Индивидуальная жилая застройка',
 'low-rise model':'Малоэтажная застройка',
 'low-rise non-residential':'Малоэтажная нежилая застройка',
 'mid-rise':'Среднеэтажная застройка'
}
const accessLabels={'Нет данных':'Нет жителей','50–<70 %':'От 50 до 70 %','70–<85 %':'От 70 до 85 %','85–<95 %':'От 85 до 95 %'}
const cardLabels={
 block_id:'Код квартала',source_fid:'Исходный номер квартала',
 share_15min_pct:'Доля жителей в пределах 15 мин, %',population_15min:'Жители в пределах 15 мин, чел.',
 mean_nearest_min:'Среднее время до ближайшего объекта, мин',
 mean_count_15min:'В среднем объектов в пределах 15 мин',
 reachable_share_pct:'Доля жителей с доступом хотя бы к одному объекту, %'
}
function labelFor(key,source){
 if(source.fields?.morphotype)return morphotypes[key]||key
 if(source.fields?.share_15min_pct)return accessLabels[key]||key
 return key
}
function card(item,title,extra){
 const p=item.props
 const lines=[capitalize(p.service_name||p.srevice_name||title)]
 if(item.blockClass)lines.push('Сервисов в квартале · '+format(item.serviceCount))
 if(item.area&&item.blockClass)lines.push('Площадь · '+format(item.area/10000)+' га')
 if(p.Is_living!=null)lines.push(p.Is_living?'Жилое здание':'Нежилое здание')
 const shown=extra?.building_ref?{address:'Адрес',population:'Население',...extra}:{...fields,...extra}
 for(const [key,label] of Object.entries(shown)){
  if(key==='service_id')continue
  const value=key==='function'&&p.function?zoneName(p):key==='morphotype'?morphotypes[p[key]]||p[key]:p[key]
  if(value!=null&&value!=='')lines.push(capitalize(cardLabels[key]||label)+' · '+(typeof value==='number'?format(value):key==='address'?value:capitalize(value)))
 }
 return lines.join('\n')
}
function load(path){
 if(!cache.has(path))cache.set(path,json(path).then(parse).catch(e=>{cache.delete(path);throw e}))
 return cache.get(path)
}
function describe(spec,state){
 if(typeof spec==='object')return {...spec,id:spec.id||spec.title,path:spec.files?.[state]||spec.path}
 const base=settings.base[spec]
 const category=serviceGroup[spec]
 return {id:spec,base:!!base,title:settings.labels[spec],group:base?'Основа города':category?.title||'Сервисы',
  color:settings.serviceColors[category?.id],style:base,
  path:spec==='river'?'03_MAPS/master_plan/'+state+'/river_display.geojson':
   '01_SOURCE_DATA/'+state+'/'+(base?'base':'services')+'/'+spec+'.geojson'}
}
const blockBins=['Нет сервисов','1–2 сервиса','3–5 сервисов','6–10 сервисов','11 и более сервисов']
const blockColors=['#F2EFE8','#F2D1AE','#DD9D7E','#BD6862','#813646']
const landscape=new Set(['forest','farmland'])
const urban=id=>settings.icons[id]&&!landscape.has(id)
const changedServices=new Set()
function compareServices(before,after){
 const records=(map,id)=>(map.get(id)?.data.items||[]).map(i=>JSON.stringify([signature(i),i.props])).sort().join('|')
 for(const scheme of catalog.schemes.filter(s=>s.category==='urban_services')){
  if(scheme.layers.some(id=>records(before,id)!==records(after,id)))changedServices.add(scheme.id)
 }
}
const scales={
 building_floors:['number_of_floors',[1,2,4,6],'эт.'],
 building_footprint:['footprint_area',[50,100,250,500],'м²'],
 building_floor_area:['build_floor_area',[100,300,1000,3000],'м²']
}
const zoneName=p=>p.function?.replace('Сренеэтажные','Среднеэтажные')||'Без назначения'
function classify(scheme,source,i){
 const p=i.props,id=scheme.id
 if(id==='objectnat_provision'&&source.field==='class'&&p.demand===0)return 'Нет спроса'
 if(source.field)return String(p[source.field]??'Без значения')
 if(source.context)return ''
 if(id==='building_function')return p.Is_living==null?'Без значения':p.Is_living?'Жилые':'Нежилые'
 if(id==='building_structure')return !original.size?'Нет данных для сравнения':original.has(signature(i))?'Существующие здания':'Новые здания'
 if(id==='functional_zoning'||id==='green_network'&&source.id==='landuse')return zoneName(p)
 if(id==='block_structure')return i.blockClass
 if(id==='road_network')return ''
 if(scales[id]){
  const [field,limits,unit]=scales[id]
  if(!Number.isFinite(p[field]))return 'Без значения'
  const n=limits.filter(v=>p[field]>v).length
  if(id==='building_floors')return ['1 этаж','2 этажа','3–4 этажа','5–6 этажей','7 этажей и выше'][n]
  return (n===0?'До '+format(limits[0]):n===4?'Свыше '+format(limits[3]):'Свыше '+format(limits[n-1])+' до '+format(limits[n]))+' '+unit
 }
 return ''
}
let original=new Set()
const signature=i=>i.footprint
function layersFor(scheme,source,data,palette){
 const {id,context}=source
 const title=source.fields?.share_15min_pct?'Доля жителей, которые могут дойти за 15 минут':source.title
 // На расчётных картах одна группа может содержать разные виды сервисов.
 if(!context && source.serviceSymbols &&
    data.items.length && data.items.every(i=>i.type==='Point' && settings.icons[i.props.service_type])){
  const types=new Map()
  for(const item of data.items){
   const type=item.props.service_type
   if(!types.has(type))types.set(type,[])
   types.get(type).push(item)
  }
  return Array.from(types,([type,items])=>{
   const label=settings.labels[type]||title
   const style=serviceStyle(type)
   const ink=scheme.id.startsWith('objectnat_')?style.ink:
    ({'#45638B':'#A04668','#126E87':'#766251'})[style.ink]||style.ink||'#87604A'
   return {id,iconId:type,icon:style.icon||new Path2D(settings.icons[type]),ink,
    group:scheme.layers.filter(l=>l.serviceSymbols).length>1?title:source.group||'Городские сервисы',
    title:label,items,service:true,semantic:JSON.stringify([id,type]),on:true,point:true,order:9,
    card:i=>card(i,label,source.fields)}
  }).sort((a,b)=>a.title.localeCompare(b.title,'ru'))
 }
 const groups=new Map()
 for(const item of data.items){
  const key=classify(scheme,source,item)
  if(!groups.has(key))groups.set(key,[])
  groups.get(key).push(item)
 }
 // Сохраняем одинаковый порядок и нулевые значения на обеих сторонах сравнения.
 if((scheme.id.endsWith('_provision')||id==='objectnat_street_accessibility_ways')&&source.colors&&data.items.length){
  for(const key of Object.keys(source.colors))if(!groups.has(key))groups.set(key,[])
 }
 const entries=[...groups]
 if(scheme.library&&source.colors){
  const labels=Object.keys(source.colors)
  entries.sort((a,b)=>labels.indexOf(a[0])-labels.indexOf(b[0]))
 }
 if(scheme.id==='functional_zoning')entries.sort((a,b)=>Object.keys(settings.zoning).indexOf(a[0])-Object.keys(settings.zoning).indexOf(b[0]))
 if(scheme.id==='block_structure')entries.sort((a,b)=>blockBins.indexOf(a[0])-blockBins.indexOf(b[0]))
 if(scales[scheme.id]){
  const field=scales[scheme.id][0]
  const value=group=>Number.isFinite(group[1][0].props[field])?group[1][0].props[field]:Infinity
  entries.sort((a,b)=>value(a)-value(b))
 }
 return entries.map(([key,items])=>{
  const type=(items[0]||data.items[0]).type
  const point=type==='Point',line=type==='LineString'
  const color=source.color||'#87615b'
  const style={fill:color,stroke:color,...settings.serviceStyles[type],...source.style,...settings.layerStyles[id]}
  if(!context&&scheme.id!=='master_plan'&&settings.serviceOverrides[id]?.color){
   style.fill=settings.serviceOverrides[id].color
   if(!point)style.stroke=style.fill
  }
  if(key){
   const ramp=scales[scheme.id]
   const index=ramp?ramp[1].filter(v=>items[0].props[ramp[0]]>v).length:palette.indexOf(key)
   const paint=key==='Без значения'?'#9ca3af':source.colors?.[key]||(ramp?settings.ramp[index]:settings.theme[index%settings.theme.length])
   style.fill=style.stroke=paint;style.opacity=.94;style.width=line?2:.55
   if(paint==='#FFFFFF')Object.assign(style,{opacity:1,stroke:'#C4C4C4'})
   if(scheme.id.startsWith('blocksnet_')&&!point&&!line){
    style.stroke='#574F454D';style.width=.72
   }
  }
  if(scheme.id==='green_network')Object.assign(style,{fill:settings.green[key||id],stroke:null,opacity:1})
  if(scheme.id==='building_function'&&!context)style.fill=key==='Жилые'?'#D75433':'#297777'
  if(scheme.id==='building_structure'&&!context)style.fill=key==='Новые здания'?settings.newBuilding:'#B4B4B4'
  if(scheme.id==='functional_zoning'&&!context)Object.assign(style,{fill:settings.zoning[key]||style.fill,stroke:null,opacity:1})
  if(id==='building'&&!context&&scheme.id!=='master_plan')Object.assign(style,{stroke:null,opacity:1})
  if(id==='blocks'&&scheme.id==='block_structure')Object.assign(style,{fill:blockColors[blockBins.indexOf(key)],stroke:'#775951',width:.75,opacity:1})
  if(context)style.opacity*=settings.contextOpacity
  if(id==='blocks'&&scheme.id!=='block_structure')style.fill='transparent'
  const order=scheme.id==='master_plan'&&id==='landuse'?-29.5:scheme.id==='master_plan'&&id==='blocks'?-25.5:point?9:line?7:id==='boundary'?0:id==='landuse'?1:id==='blocks'?2:id==='building'?8:id==='river'||id==='water'?3:4
  return {...style,id,service:!!source.serviceSymbols,semantic:JSON.stringify([source.category||id,key]),items,on:true,order,point,line,context:context||['boundary','blocks','landuse'].includes(id),
   outline:id==='boundary'||(id==='blocks'&&scheme.id!=='block_structure'),
   title:labelFor(key,source)||title,group:key?title:context?'Подложка':source.group||'Результаты',
   ...(!context&&scheme.id!=='green_network'?serviceStyle(id):{}),card:i=>card(i,title,source.fields)}
 })
}
function markStatus(data){
 const rules=settings.status
 for(const [index,side] of data.entries()){
  for(const {source,data:layer} of side.results){
   const before=data[0].results.find(r=>r.source.id===source.id)?.data.items||[]
   const old=new Set(before.map(signature))
   const current=new Set(layer.items.map(signature))
   const comparable=rules.compareGeometry&&old.size&&[...old].every(key=>current.has(key))
   for(const i of layer.items){
    const value=i.props[rules.field]
    i.status=rules.values[value]??(index===0||old.has(signature(i))?'shared':comparable?'added':'')
   }
  }
 }
}
function serviceStyle(id){
 const group=serviceGroup[id]
 if(!group||!settings.icons[id])return {}
 const style=settings.serviceOverrides[id]||{}
 return {ink:active.id==='master_plan'&&summaryMode!=='services'?settings.serviceColors[group.id]:style.color||settings.serviceColors[group.id],icon:new Path2D(settings.icons[id]),group:group.title}
}
function numberAreas(after){
 const host=$('.ideas')
 host.replaceChildren()
 document.querySelectorAll('.areaNumber').forEach(el=>el.remove())
 const [west,south,east,north]=settings.planBounds
 host.style.setProperty('--rows',Math.ceil(changes.length/2))
 changes.forEach(({props,path})=>{
  const {group_id:id,name:title,area_ha}=props
  const area=settings.areas[id]
  const num=props.code||String(id).padStart(2,'0')
  const row=make('div','',host)
  make('em',num,row);make('b',title,row)
  make('p',area?.description||'',row)
  make('small',format(area_ha)+' га',row)
  if(!area)return
  const [x,y]=project(area.point,'4326')
  const pin=make('span',num,$('.overview'))
  pin.className='areaNumber'
  // Минимальный сдвиг подписи в пределах ближайшего свободного места.
  const buildings=after.get('building')?.data.items||[]
  const city=after.get('boundary')?.data.items||[]
  const ctx=overview.ctx
  ctx.save();ctx.resetTransform()
  let best=Infinity,dx=0,dy=0
  for(let n=0;n<65;n++){
   const radius=n?65+Math.floor((n-1)/16)*42:0
   const a=radius*Math.cos(n*2.4),b=radius*Math.sin(n*2.4)
   if(!city.some(i=>ctx.isPointInPath(i.path,x+a,y+b,'evenodd')))continue
   let score=radius/120
   if(!ctx.isPointInPath(path,x+a,y+b,'evenodd'))score+=1000
   for(const i of buildings){
    const dist=Math.hypot(Math.max(i.x-x-a,0,x+a-i.u),Math.max(i.y-y-b,0,y+b-i.v))
    score+=Math.max(0,175-dist)/12
   }
   if(score<best){best=score;dx=a;dy=b}
  }
  ctx.restore()
  pin.style.left=100*(x+dx+X0-west)/(east-west)+'%'
  pin.style.top=100*(north-Y0+y+dy)/(north-south)+'%'
  pin.ariaLabel=title
 })
}
function iconKey(row,l){
 const ns='http://www.w3.org/2000/svg'
 const svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path')
 svg.setAttribute('viewBox','-5 -5 34 34')
 svg.setAttribute('width',21);svg.setAttribute('height',21)
 svg.style.cssText='background:'+(row.className==='shared'?muted(l.ink):l.ink)+';border-radius:50%'
 path.setAttribute('d',settings.icons[l.iconId||l.id])
 path.setAttribute('fill','none');path.setAttribute('stroke','white')
 path.setAttribute('stroke-width',2.2);path.setAttribute('stroke-linecap','round');path.setAttribute('stroke-linejoin','round')
 svg.append(path);row.append(svg)
}
function composition(profile,results,exclude=new Set()){
 const sourceMap=new Map(results.map(r=>[r.source.id,r]))
 return settings.profiles[profile].flatMap((rule,index)=>{
  const id=Object.hasOwn(rule,'source')?rule.source:rule.id
  const entry=sourceMap.get(id)
  if(!entry||exclude.has(id)||rule.opacity===0)return []
  const {source,data}=entry
  let items=data.items
  if(rule.match&&!original.size&&rule.match==='added')return []
  if(rule.match&&original.size)items=items.filter(i=>original.has(signature(i))===(rule.match==='shared'))
  if(!items.length)return []
  return [{...rule,items,on:true,order:index-30,context:true,semantic:'base/'+id,
   group:'Основа города',title:source.title,line:items[0].type==='LineString',
   outline:rule.id==='border',internal:rule.id==='mask'||rule.id==='boundary',
   card:i=>card(i,source.title,source.fields)}]
 })
}
let changes=[]
function prepareMaps(data){
 const [before,after]=data.map(d=>new Map(d.results.map(r=>[r.source.id,r])))
 original=new Set(before.get('building')?.data.items.map(signature))
 compareServices(before,after)
 const districts=new Path2D()
 for(const item of changes)districts.addPath(item.path)
 const newPoints=[]
 for(const [id,r] of after)if(settings.icons[id]){
  for(const item of r.data.items)if(item.status==='added')newPoints.push(...item.points)
 }
 $('#outlines').disabled=$('#changes').disabled=!changes.length
 numberAreas(after)
 // Оба сценария используют одну палитру и один охват карты.
 const variants=data.map(({results})=>{
  const layers=composition('02',results).flatMap(l=>transportLayers(l,false))
  for(const l of layers)if(l.id==='mask')l.order=100
  return layers.sort((a,b)=>a.order-b.order)
 })
 const buttons=document.querySelectorAll('.planSwitch button')
 function showPlan(index){
  overview.dismiss()
  overview.layers=variants[index]
  overview.districts=index===1?districts:null
  overview.newPoints=index===1?newPoints:[]
  overview.canvas.ariaLabel=titles[index]
  $('.overview').classList.toggle('existing',index===0)
  buttons.forEach((button,j)=>button.setAttribute('aria-pressed',String(j===index)))
  overview.draw()
 }
 buttons.forEach((button,j)=>{
  button.disabled=false
  button.onclick=()=>showPlan(j)
 })
 showPlan(1)
 const [x,y,u,v]=settings.planBounds
 overview.fit([{x:x-X0,y:Y0-v,u:u-X0,v:Y0-y}])
 $('#status').textContent=data.some(d=>d.errors.length)?'Часть слоёв недоступна':''
}
let serviceRestore=null
const serviceLayers=()=>sides.flatMap(s=>s.view.layers.filter(l=>l.service))
function toggleServices(){
 const list=serviceLayers()
 if(list.some(l=>l.on)){
  serviceRestore=new Set(list.filter(l=>!l.on).map(l=>l.semantic))
  toggleLayers(list,false,true)
 }else{
  const restore=list.filter(l=>!serviceRestore?.has(l.semantic))
  serviceRestore=null
  toggleLayers(restore,true,true)
 }
}
function toggleLayers(list,on,fromServices=false){
 if(!fromServices&&list.some(l=>l.service))serviceRestore=null
 const keys=new Set(list.map(l=>l.semantic))
 for(const side of sides){
  for(const l of side.view.layers)if(keys.has(l.semantic))l.on=on
 }
 for(const side of sides){
  side.view.dismiss();side.refresh()
 }
}
function legend(side,keep=false){
 const host=side.panel.querySelector('.legend')
 host.classList.toggle('libraryLegend',!!active.library)
 const results=new Set(side.view.layers.filter(l=>!l.internal&&!l.context&&!l.service).map(l=>l.group))
 if(!keep)host.scrollTop=0
 const opened=new Set(Array.from(host.querySelectorAll('details[open]'),b=>b.dataset.group))
 host.replaceChildren()
 const summary=active.id==='master_plan'
 if(active.variants){
  const bar=make('div','',host)
  bar.className='mapVariants'
  for(const [key,title] of Object.entries(active.variants)){
   const button=make('button',title,bar)
   button.setAttribute('aria-pressed',String(key===variant))
   button.onclick=()=>{
    if(key===variant&&active.id!=='objectnat_coverage')return
    variant=key
    renderMaps(true,true)
    side.panel.querySelector('.mapVariants [aria-pressed=true]')?.focus({preventScroll:true})
   }
  }
 }
 const intro=make('div','',host)
 intro.className='legendIntro'
 const head=make('h3','',intro)
 const hasNew=l=>l.items.some(i=>i.status==='added')
 const signs=side.view.layers.filter(l=>l.icon&&l.id!=='parking'&&!l.roadStop)
 if(signs.length && (!side.view.serviceMap||signs.some(hasNew))){
  const key=make('div','',intro);key.className='statusKey'
  make('span','Существующие сервисы',key)
  if(signs.some(hasNew))make('span','Новые сервисы',key).className='new'
 }
 if(active.id!=='objectnat_provision'&&side.view.layers.some(l=>l.newOutline||l.peach)){
  const row=make('div','',intro);row.className='statusKey'
  make('span','Существующие здания',row).className='plain'
  if(side.view.layers.some(l=>(l.newOutline||l.peach)&&hasNew(l))){
   make('span','Новые здания',row).className=side.view.layers.some(l=>l.peach)?'peach':'saturated'
  }
 }
 const all=make('button','',head),groups=new Map(),rows=[]
 const services=active.library&&side.view.layers.some(l=>l.service)?make('button','',head):null
 if(services)services.onclick=toggleServices
 function refresh(){
  for(const [box,list] of groups.values()){
   box.disabled=!list.length
   box.checked=!!list.length&&list.every(l=>l.on)
   box.indeterminate=!box.checked&&list.some(l=>l.on)
  }
  for(const [input,l] of rows)input.checked=l.on
  all.textContent=rows.some(([,l])=>l.on)?'Скрыть всё':'Включить всё'
  if(services)services.textContent=serviceLayers().some(l=>l.on)?'Скрыть все сервисы':'Показать сервисы'
  side.view.draw()
 }
 all.onclick=()=>{
  const on=!rows.some(([,l])=>l.on)
  toggleLayers(sides.flatMap(s=>s.view.layers.filter(l=>!l.internal&&!l.backdrop)),on)
 }
 function group(name,parent=host){
  if(!groups.has(name)){
   const box=make('details','',parent)
   box.dataset.group=name
   box.open=keep?opened.has(name):active.library?results.has(name):
    (side.view.services&&name!=='Основа города'||side.view.serviceMap&&name==='Городские сервисы')
   const title=make('summary',name,box),toggle=make('input','',title),list=[]
   toggle.type='checkbox';toggle.ariaLabel=name
   toggle.onchange=()=>toggleLayers(list,toggle.checked)
   groups.set(name,[toggle,list,box])
  }
  return groups.get(name)
 }
 if(active.library){
  // Основная шкала первой, даже если исходный файл точек загружен раньше.
  for(const name of results)group(name)
  if(services){
   const [,list,parent]=group('Городские сервисы')
   for(const l of side.view.layers){
    if(!l.service||l.internal||l.group==='Городские сервисы')continue
    list.push(l)
    group(l.group,parent)
   }
  }
 }
 if(active.id==='functional_zoning')group('Основа города')
 if(summary){
  group('Основа города');group('Градостроительная ситуация')
  const parent=group('Городские сервисы')[2]
  for(const s of catalog.schemes.filter(s=>s.category==='urban_services'))if(side.view.layers.some(l=>l.icon&&l.group===s.title))group(s.title,parent)
 }
 for(const l of side.view.layers){
  if(l.internal)continue
  if(summary&&l.icon)group('Городские сервисы')[1].push(l)
  const [,list,box]=group(l.group)
  list.push(l)
  const row=make('label','',box);row.className='row'
  const input=make('input','',row);input.type='checkbox'
  input.onchange=()=>toggleLayers([l],input.checked)
  rows.push([input,l])
  if(l.id==='parking'&&!l.symbolOnly){
   row.title='При приближении внутри парковки появляется P'
  }else if(l.pin){
   const pin=make('i','',row)
   const size=l.roadStop?13:11
   pin.style.cssText='width:'+size+'px;height:'+size+'px;transform:rotate(-45deg);border-radius:50% 50% 50% 0;background:'+l.ink+';box-shadow:inset 0 0 0 3px '+l.ink+';background-color:white'
  }else if(l.icon){
   const marks=make('div','',row);marks.className='marks'
   for(const state of new Set(l.items.map(i=>i.status||'normal'))){
    const sign=make('span','',marks)
    sign.className=state
    sign.title=state==='added'?'Новые объекты':state==='shared'?'Существующие':l.title
    iconKey(sign,l)
   }
  }
  if(!l.icon||(!l.point&&l.fill)){
  const marker=make('i','',row)
  marker.style.background=l.line||l.outline?l.stroke:l.fill
  if(l.line||l.outline)marker.style.height=Math.max(l.width||1,1.3)+'px'
  if(l.dash)marker.style.background='repeating-linear-gradient(90deg,'+l.stroke+' 0 5px,transparent 5px 8px)'
  marker.style.opacity=l.opacity??1
  if(l.fill==='#FFFFFF')marker.style.border='1px solid #BDBDBD'
  
  if(l.newOutline){
   const states=new Set(l.items.map(i=>i.status))
   if(states.has('added')&&!states.has('shared'))marker.style.border='1.5px solid #515151'
  }
  if(l.point)marker.style.borderRadius='50%'
  }
  make('span',l.title,row)
  if(l.id==='objectnat_street_accessibility_ways'){
   // Участки одного класса объединены по набору школ. Число полигонов зависит от разбиения.
   const km2=l.items.reduce((area,i)=>area+i.props.area_m2,0)/1e6
   const value=km2.toLocaleString('ru-RU',{minimumFractionDigits:3,maximumFractionDigits:3})
   make('small',value+' км²',row).style.whiteSpace='nowrap'
  }else make('small',format(l.items.length),row)
 }
 for(const [, ,box] of groups.values())box.ontoggle=()=>{
  const other=sides.find(s=>s!==side)
  const peer=Array.from(other.panel.querySelectorAll('.legend details')).find(el=>el.dataset.group===box.dataset.group)
  if(peer&&box.isConnected&&peer.open!==box.open)peer.open=box.open
 }
 side.refresh=refresh
}
// Сохраняем единицу измерения на одной строке с числом.
function units(value){
 return value.replace(/(\d) (?=\d{3}(?!\d)|%|₽|(?:млрд|млн|тыс\.|мин|га|км²|км|м²|м|чел\.|шт\.)(?![а-яё]))/gi,'$1\u00a0')
}
function infoTitle(index){
 return phoneLayout.matches?titles[index]:(index?'По проекту':'Сейчас')
}
function info(side,data,index){
 const host=side.panel.querySelector('.info')
 host.replaceChildren()
 make('h3',infoTitle(index),host)
 if(data[index].errors.length||(index&&data[0].errors.length)){
  make('p','Часть слоёв недоступна. Проверьте файлы схемы.',host);return
 }
 const result=active.indicators?.[side.state]
 const section=active.id==='master_plan'?result?.[summaryMode]:
  active.variants && result?.[variant] ? result[variant] : result
 for(const [label,value] of Object.entries(section?.metrics||{})){
  const line=make('div','',host)
  make('span',units(label),line);make('b',units(typeof value==='number'?format(value):String(value)),line)
 }
 const sentences=section?.text?[section.text]:[]
 if(!sentences.length)return
 make('h4','Вывод',host)
 const p=make('p','',host)
 for(const part of units(sentences.join(' ')).split(/([+−]?\d(?:[\u00a0\u202f]?\d)*(?:,\d+)?(?:\u00a0%)?)/g)){
  if(/\d/.test(part))make('strong',part,p)
  else p.append(part)
 }
}
let variant,manualColor=false,currentData,summaryMode='all',colored=true,highlight=false
const summaryModes={all:'Общий вид',base:'Основа города',services:'Городские сервисы'}
function setHighlight(on){
 highlight=on
 $('#outlines').setAttribute('aria-pressed',String(on))
 for(const side of sides){
  side.view.outlines=on?changes:[]
  side.view.draw()
 }
}
function stopLayers(l){
 if(l.id!=='bus_stop')return [l]
 return ['shared','added'].map(status=>({
  ...l,roadStop:true,semantic:'stops/'+status,ink:status==='added'?'#C32435':'#181819',
  title:status==='added'?'Новые остановки':'Существующие остановки',
  items:l.items.filter(i=>status==='added'?i.status==='added':i.status!=='added')
 })).filter(group=>group.items.length)
}
function transportLayers(l,emphasis){
 if(!['roads','railways'].includes(l.id))return [l]
 if(!emphasis)return [{...l,line:true,opacity:1,round:true}]
 const groups=new Map()
 for(const item of l.items){
  const key=l.id==='railways'?'rail':item.newRoad?'new':item.props.highway_type
  if(!groups.has(key))groups.set(key,[])
  groups.get(key).push(item)
 }
 return Array.from(groups,([key,items])=>({
  ...l,...settings.transport[key],items,semantic:'transport/'+key,
  order:l.order+(key==='new' ? .4:key==='федеральная' ? .2:0),line:true,opacity:1,round:true
 }))
}
function renderMaps(keep=false,variantChanged=false){
 const scheme=active,data=currentData
 if(!scheme||!data)return
 const summary=scheme.id==='master_plan'
 const profile='01'
 const baseIds=new Set(settings.profiles[profile].flatMap(l=>[l.id,l.source||l.id]))
 const exclude=new Set(summary?[]:scheme.layers.filter(l=>typeof l==='string'))
 const keys=[...new Set(data.flatMap(d=>d.results.flatMap(r=>r.data.items.map(i=>classify(scheme,r.source,i)))))].filter(Boolean).sort()
 const palette=new Map(settings.profiles[colored?'02':'01'].map(l=>[l.id,l]))
 sides.forEach((side,i)=>{
  const {results}=data[i]
  const visible=new Map(side.view.layers.map(l=>[l.semantic,l.on]))
  const thematic=summary?results.filter(r=>urban(r.source.id)||r.source.id==='blocks'):results.filter(r=>!baseIds.has(r.source.id)||(!summary&&!r.source.context))
  const base=composition(profile,results,exclude)
  if(summary){
   const extra=composition('02',results).filter(l=>!baseIds.has(l.id)&&!['red','gray','insert'].includes(l.id))
   for(const l of extra){
    l.group='Градостроительная ситуация'
    l.semantic='plan/'+l.id
    l.order=-26.5
    l.extra=true
   }
   base.push(...extra)
  }
  side.view.summary=summary
  side.view.pointsOnly=summary&&summaryMode==='services'
  side.view.services=scheme.category==='urban_services'
  side.view.serviceMap=thematic.some(r=>r.source.serviceSymbols)
  side.view.objectServices=scheme.id.startsWith('objectnat_')
  for(const l of base){
   if(l.id==='mask')Object.assign(l,settings.profiles['01'].find(r=>r.id==='mask'))
   else if(l.extra){
    if(!colored)l.fill='#DEDEDE'
   }else if(palette.has(l.id)){
    const paint=palette.get(l.id)
    l.fill=paint.fill;l.stroke=paint.stroke
   }else if(!colored&&l.fill)l.fill='#DEDEDE'
   if(l.id==='border'){l.internal=true;l.order=20;l.fill=null}
   if(l.id==='park')l.title='Парки'
   if(l.id==='building')l.fill='#B4B4B4'
   if(side.view.pointsOnly&&!l.extra&&!l.internal)l.opacity=.52
  }
  const subjects=thematic.filter(r=>!r.source.variant||variant==='all'||r.source.variant===variant)
   .flatMap(r=>layersFor(scheme,r.source,r.data,keys))
  // Подложка города → картограмма → детали основы → пиктограммы.
  // При наведении сохраняем приоритет карточки квартала над деталями основы.
  if(scheme.library){
   const ground=base.find(l=>l.id==='boundary')
   for(const l of subjects){
    if(l.point||l.line)continue
    if(scheme.id==='objectnat_provision'){
     // Цвет относится к самому зданию. Серый контур основы остаётся снизу.
     l.order=(base.find(b=>b.id==='building')?.order??-25)+.5
     l.stroke='#49453D';l.width=.5
    }else l.order=(ground?.order??-30)+.5
   }
   for(const l of base){
    if(l.internal)continue
    l.underlayHit=true
    if(l.id==='park'||landscape.has(l.id))l.on=false
    if(l.id==='building')Object.assign(l,{stroke:'#615D59',width:.48})
    if(l.id==='roads')Object.assign(l,{stroke:'#FAF9F6',width:1.05,casing:'#49535560'})
    if(l.id==='railways')Object.assign(l,{stroke:'#524F4C',width:1.1})
    if(l.id==='park')Object.assign(l,{opacity:.67,stroke:colored?'#586E45':'#747971',width:.85})
    if(l.id==='forest'||l.id==='farmland')l.opacity=.27
   }
  }
  // Отдельные площадные слои и точечные обозначения используют одну геометрию.
  if(summary){
   const drawn=new Set(base.map(l=>l.id))
   for(const l of subjects){
    if(!l.icon||l.point||drawn.has(l.id))continue
    base.push({...l,icon:null,extra:true,context:true,semantic:'plan/'+l.id,
     fill:l.ink,stroke:null,opacity:.65,order:-25.8})
   }
  }
  let layers=[...subjects,...base]
  layers=layers.flatMap(l=>transportLayers(l,!l.context&&!summary))
  if(scheme.id==='road_network')layers=layers.flatMap(stopLayers)
  for(const l of layers){
   if(scheme.id==='road_network'&&l.icon)l.group='Транспортные объекты'
   if(!summary&&!l.context&&['roads','railways'].includes(l.id))l.group=scheme.id==='road_network'?'Транспортная сеть':'Транспортная инфраструктура'
   if(summary){
    if(l.icon){
     l.on=summaryMode!=='base'
     l.order=10
     l.symbolOnly=true
     l.fill=null;l.stroke=null
     // На общем плане парковки уже присутствуют как полигоны.
     if(l.id==='parking'&&summaryMode!=='services')l.skip=true
    }else if(l.extra||l.id==='blocks'){
     l.group='Градостроительная ситуация'
     l.on=summaryMode!=='services'
     if(l.id==='blocks')l.opacity=.44
    }else l.group='Основа города'
   }
   if(scheme.id==='green_network'){
    if(l.id==='landuse'&&!settings.green[l.title])l.skip=true
    if(!l.context||l.id==='landuse'){
     l.group='Водно-зелёный каркас'
     l.order=({landuse:-27.8,forest:-27.6,park:-27.4,water:-23,river:-23,beach:4,embankment:5})[l.id]
     if(l.id==='embankment'){l.stroke=settings.green.embankment;l.width=2}
    }
   }
   if(l.id==='parking'&&!l.symbolOnly){
    l.fill='#3978B9';l.stroke=null;l.opacity=1
    l.order=6
   }
   l.pin=l.id==='bus_stop'&&!!l.icon
   if(l.pin&&!l.roadStop)l.ink=settings.serviceOverrides.bus_stop.color
   if(scheme.id==='functional_zoning'&&l.context&&!l.internal&&l.id!=='landuse'){
    l.on=false;l.order=l.id==='building'?6:4
    if(l.id==='building')l.fill='#B4B4B4'
   if(side.view.pointsOnly&&!l.extra&&!l.internal)l.opacity=.52
    if(l.id==='roads')l.stroke='#FFFFFF'
   }
   l.newOutline=l.id==='building'&&!l.context&&scheme.id!=='building_structure'
   l.peach=l.id==='building'&&l.context
   if(scheme.id==='block_structure'&&l.id==='building')l.skip=true
   if(l.internal)l.on=true
   else if(l.service&&serviceRestore)l.on=false
   else if(variantChanged&&scheme.id==='objectnat_coverage'&&!l.service&&!l.context)l.on=true
   else if(keep&&visible.has(l.semantic))l.on=visible.get(l.semantic)
  }
  side.view.layers=layers.filter(l=>!l.skip)
  side.view.outlines=highlight?changes:[]
  if(!keep||variantChanged)side.panel.scrollTop=0
  side.notice.textContent=scheme.id==='empty'?'':results.some(r=>!r.source.context&&r.data.items.length)?'':'Нет объектов для отображения'
  side.view.dismiss()
  if(scheme.id!=='empty')info(side,data,i)
  legend(side,keep&&!variantChanged)
  side.view.layers.sort((a,b)=>a.order-b.order)
  if(!side.view.extent){side.view.initialFocus=changes;side.view.fit(anchor)}
 })
 // Обе стороны уже собраны, в том числе сервисы только в проекте.
 for(const side of sides)side.refresh()
 alignPanels()
}
async function selectScheme(scheme){
 const ticket=++version
 currentData=null
 active=scheme
 serviceRestore=null
 variant=Object.keys(scheme?.variants||{})[0]
 for(const side of sides){
  side.select.textContent=mapTitle(scheme)||'Карты пока не добавлены'
  side.select.setAttribute('aria-disabled',String(!scheme))
  side.select.onclick=scheme?null:e=>e.preventDefault()
  for(const b of side.panel.querySelectorAll('.options button'))b.setAttribute('aria-pressed',String(b.dataset.id===scheme?.id))
  side.select.title=scheme?.title||''
  side.panel.querySelector('.picker').open=false

  side.panel.scrollTop=0

  side.panel.querySelector('.choose').hidden=mode===0
  side.panel.querySelector('.key').hidden=false
  side.panel.querySelector('.key').open=!phoneLayout.matches&&(scheme?.category==='urban_services'||!!scheme?.library)
  side.panel.querySelector('.info').replaceChildren()
  side.panel.querySelector('.legend').replaceChildren()
  side.view.dismiss()
  // До загрузки новой схемы оставляем предыдущий кадр.
  side.notice.textContent=scheme?'Загрузка слоёв…':''
 }
 if(!scheme){
  for(const side of sides){
   const info=side.panel.querySelector('.info')
   make('h3',category,info);make('p','Расчётные карты пока не загружены. Показана основа города.',info)
  }
  scheme={id:'empty',layers:[]}
 }
 const specs=[...scheme.layers]
 if(scheme.id!=='master_plan'){
  for(const id of new Set([...settings.profiles['01'].map(l=>l.source||l.id),...(scheme.background||[])])){
   if(!scheme.layers.includes(id))specs.push({background:id})
  }
 }
 const data=await Promise.all(sides.map(async side=>{
  const errors=[]
  const results=await Promise.all(specs.map(async spec=>{
   try{
    const source=describe(spec.background||spec,side.state)
    source.context=!!spec.background
    if(!source.path)throw Error('Не указан файл')
    if(source.id==='recruitment'&&scheme.skipDuplicate?.includes(side.state))return
    let layer=await load(source.path)
    const result=scheme.indicators?.[side.state]
    if(source.id==='blocks'&&scheme.id==='block_structure'){
     if(result.counts.length!==layer.items.length)throw Error('Пересчитайте кварталы')
     layer={...layer,items:layer.items.map((item,j)=>{
      const serviceCount=result.counts[j]
      return {...item,serviceCount,blockClass:blockBins[[0,2,5,10].filter(x=>serviceCount>x).length]}
     })}
    }
    if(source.id==='roads'&&scheme.id==='road_network'){
     const added=new Set(result.newRoads)
     layer={...layer,items:layer.items.map((item,j)=>({...item,newRoad:added.has(j)}))}
    }
    return {source,data:layer}
   }catch(e){errors.push((spec.title||spec.background||spec)+' · '+e.message)}
  }))
  const unique=results.filter(Boolean)
  return {results:unique,errors}
 }))
 markStatus(data)
 if(scheme.id==='master_plan'&&!overview.extent)prepareMaps(data)
 if(ticket!==version)return
 if(scheme.id==='building_structure'){
  original=new Set(data[0].results.find(r=>r.source.id==='building')?.data.items.map(signature))
 }
 if(!anchor)anchor=data.flatMap(d=>d.results.filter(r=>r.source.id==='boundary').flatMap(r=>r.data.items))
 if(!anchor?.length)anchor=data.flatMap(d=>d.results.flatMap(r=>r.data.items))
 currentData=data
 if(!active)active=scheme
 renderMaps()
}
function mapTitle(scheme){
 if(!scheme?.library)return scheme?.title
 // При переносе строки точка остаётся с темой, число с единицей измерения.
 return scheme.title.replace(' · ','\u00a0· ').replace(/(\d) (?=[а-яё])/gi,'$1\u00a0')
}
// На телефоне обе карты всегда одного размера и с одинаковым центром.
// Меняем видимость и границу между ними, не пересоздавая слои.
const phoneLayout=matchMedia('(max-width:680px), (max-width:950px) and (max-height:500px) and (pointer:coarse)')
function mobileMaps(){
 const container=$('#compare'),controls=$('#phoneControls'),divider=$('#mapDivider')
 const tools=$('#mapTools'),toggle=$('#toggleTools'),expand=$('#expandMap')
 const scenes=controls.querySelectorAll('[data-scene]')
 const peers=sides.map(s=>s.view.canvas.closest('.view'))
 sides.forEach((side,i)=>{
  side.panel.dataset.side=peers[i].dataset.side=side.state
  // Если заголовок был внизу экрана, покажем начало легенды вместе с частью карты.
  const key=side.panel.querySelector('.key')
  side.panel.setAttribute('aria-label',titles[i])
  key.querySelector('summary').setAttribute('aria-label','Экспликация · '+titles[i])
  key.querySelector('summary').addEventListener('click',()=>{
   if(!phoneLayout.matches||key.open)return
   requestAnimationFrame(()=>{
    if(!key.open||!key.offsetHeight)return
    const box=key.getBoundingClientRect()
    const delta=Math.min(box.bottom-innerHeight+12,box.top-innerHeight*.32)
    if(delta>0)window.scrollBy({top:delta,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'})
   })
  })
 })
 // В режиме сравнения касания с обеих сторон идут на одно полотно.
 // Карточку объекта берём из сценария под пальцем.
 const [current,project]=sides.map(side=>side.view)
 let boundary=50
 current.viewAt=x=>container.dataset.scene==='both'&&x>current.w*boundary/100?project:current
 container.append(controls,divider)
 function drawer(open){
  controls.classList.toggle('openTools',open)
  toggle.setAttribute('aria-expanded',String(open))
 }
 function enlarge(on){
  drawer(false)
  container.classList.toggle('expanded',on)
  expand.setAttribute('aria-pressed',String(on))
  expand.setAttribute('aria-label',on?'Свернуть карту':'Развернуть карту')
  for(const node of document.querySelectorAll('#maps header,#maps nav,#groups'))node.inert=on
 }
 function split(value){
  const n=Math.max(10,Math.min(90,Math.round(value)))
  boundary=n
  container.style.setProperty('--split',n+'%')
  divider.setAttribute('aria-valuenow',n)
  divider.setAttribute('aria-valuetext',titles[0]+' '+n+' %, '+titles[1]+' '+(100-n)+' %')
 }
 function scenario(name){
  drawer(false)
  container.dataset.scene=name
  for(const b of scenes)b.setAttribute('aria-pressed',String(b.dataset.scene===name))
  for(const side of sides)side.view.dismiss()
  if(name==='both')split(50)
  alignPanels()
 }
 function layout(){
  enlarge(false)
  sides.forEach((side,i)=>{
   if(phoneLayout.matches)side.panel.querySelector('.key').open=false
   const heading=side.panel.querySelector('.info>h3')
   if(heading)heading.textContent=infoTitle(i)
  })
  if(phoneLayout.matches){
   controls.append(tools)
   scenario('pair')
  }else{
   container.before(tools)
   container.removeAttribute('data-scene')
  }
  alignPanels()
 }
 for(const b of scenes)b.onclick=()=>scenario(b.dataset.scene)
 toggle.onclick=()=>drawer(!controls.classList.contains('openTools'))
 expand.onclick=()=>enlarge(!container.classList.contains('expanded'))
 document.addEventListener('pointerdown',e=>{
  if(controls.classList.contains('openTools')&&!controls.contains(e.target))drawer(false)
 })
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape')return
  if(controls.classList.contains('openTools')){drawer(false);toggle.focus()}
  else if(container.classList.contains('expanded'))enlarge(false)
 })
 tools.addEventListener('click',e=>{
  if(e.target.closest('#changes,#fit'))drawer(false)
 })
 divider.onpointerdown=e=>{
  if(!e.isPrimary||e.button!==0)return
  divider.setPointerCapture(e.pointerId)
  for(const side of sides)side.view.dismiss()
 }
 divider.onpointermove=e=>{
  if(!divider.hasPointerCapture(e.pointerId))return
  const rect=container.querySelector('.frame').getBoundingClientRect()
  split((e.clientX-rect.left)*100/rect.width)
 }
 divider.onkeydown=e=>{
  const n=Number(divider.getAttribute('aria-valuenow'))
  const next={ArrowLeft:n-5,ArrowRight:n+5,Home:10,End:90}[e.key]
  if(next!=null){e.preventDefault();split(next)}
 }
 window.addEventListener('hashchange',()=>enlarge(false))
 phoneLayout.addEventListener('change',layout)
 layout()
}

function menu(branch,key,schemeId){
 if(mode!==branch&&!manualColor){
  colored=branch===0
  $('#colorBase').setAttribute('aria-pressed',String(colored))
 }
 mode=branch
 const groups=$('#groups')
 groups.replaceChildren()
 showIndicators(location.hash==='#tep')
 const options=[summaryModes,catalog.categories,Object.fromEntries(['BlocksNet','IduEdu','ObjectNat','Urbanomy'].map(id=>[id,id]))][branch]
 const ids=Object.keys(options)
 make('span',['Содержание','Тематика','Библиотека'][branch],groups).className='navLabel'
 category=key||ids[0]
 groups.hidden=location.hash==='#tep'||!ids.length
 for(const id of ids){
  const label=options[id]
  const short={'Городские сервисы':'Сервисы','Планировочная структура':'Планировка','Сервисная инфраструктура':'Сервисы'}[label]
  const btn=make('button',short?'':label,groups)
  if(short){
   btn.setAttribute('aria-label',label)
   make('span',label,btn).className='fullLabel'
   make('span',short,btn).className='shortLabel'
  }
  btn.classList.toggle('active',id===category)
  btn.setAttribute('aria-pressed',String(id===category))
  btn.onclick=()=>menu(branch,id)
 }
 summaryMode=branch===0?category:'all'
 const list=branch===0?catalog.schemes.filter(s=>s.id==='master_plan'):branch===2?catalog.libraries[category]||[]:catalog.schemes.filter(s=>s.category===category)
 if(category==='urban_services')list.sort((a,b)=>Number(changedServices.has(b.id))-Number(changedServices.has(a.id)))
 if(!branch&&active?.id==='master_plan'&&currentData){renderMaps();return}
 for(const side of sides){
  const box=side.panel.querySelector('.picker')
  box.open=false
  const options=box.querySelector('.options')
  options.replaceChildren()
  for(const s of list){
   const b=make('button',mapTitle(s),options)
   b.dataset.id=s.id
   b.onclick=()=>{box.open=false;selectScheme(s);side.select.focus({preventScroll:phoneLayout.matches})}
  }
  box.ontoggle=()=>{
   if(!box.open)return
   for(const el of document.querySelectorAll('.picker'))if(el!==box)el.open=false
  }
  box.onkeydown=e=>{
   if(e.key==='Escape'){box.open=false;side.select.focus()}
   if(options.children.length&&['ArrowDown','ArrowUp'].includes(e.key)){
    e.preventDefault();box.open=true
    const buttons=[...options.children],i=buttons.indexOf(document.activeElement)
    buttons[(i<0?0:(i+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length)]?.focus()
   }
  }
 }
 return selectScheme(list.find(s=>s.id===schemeId)||list[0])
}
document.addEventListener('pointerdown',e=>{
 for(const box of document.querySelectorAll('.picker[open]'))if(!box.contains(e.target))box.open=false
})
function pick(p){
 for(const {view} of sides){view.selection=p;view.draw()}

}
const mapTabs=[...document.querySelectorAll('#maps nav button')]
const mapsTitle=$('#maps header h1').textContent
function showIndicators(on){
 for(const el of document.querySelectorAll('#groups,#maps .tools,#compare'))el.hidden=on
 $('#tep').hidden=!on
 $('#maps').classList.toggle('show-tep',on)
 $('#maps header h1').textContent=on?'Мастер-план Ивангорода':mapsTitle
 mapTabs.forEach((btn,i)=>{
  const selected=i===(on?3:mode)
  btn.classList.toggle('active',selected)
  btn.setAttribute('aria-pressed',String(selected))
 })
}
function page(){
 const [target,library,id]=location.hash.split('/')
 const key=target==='#tep'?'#maps':['#plan','#maps'].includes(target)?target:'#home'
 showIndicators(target==='#tep')
 if(target==='#maps'&&sides&&Object.hasOwn(catalog.libraries,library))menu(2,library,id)
 for(const el of document.querySelectorAll('section'))el.hidden=el!==$(key)
 window.scrollTo(0,0)
 overview?.resize()
 sides?.forEach(side=>side.view.resize())
}
function pairScrolling(nodes){
 const expected=new WeakMap()
 nodes.forEach((node,i)=>node.addEventListener('scroll',()=>{
  if(phoneLayout.matches||expected.get(node)===node.scrollTop)return
  const other=nodes[1-i]
  const top=Math.min(node.scrollTop,Math.max(0,other.scrollHeight-other.clientHeight))
  if(other.scrollTop!==top){
   other.scrollTop=top
   expected.set(other,other.scrollTop)
  }
  expected.delete(node)
 },{passive:true}))
}
function alignPanels(){
 const panels=sides.map(s=>s.panel)
 const pairs=['.choose>h3','.picker>summary','.key>summary','.info>h3',...Array.from(panels[0].querySelectorAll('.info>div'),(_,i)=>'.info>div:nth-of-type('+(i+1)+')')]
 if(phoneLayout.matches)pairs.push('.legend>.legendIntro')
 const rows=pairs.map(selector=>panels.map(p=>p.querySelector(selector))).filter(pair=>pair.every(Boolean))
 const titles=sides.map(side=>side.heading)
 if(titles.every(Boolean))rows.push(titles)
 for(const row of rows)for(const e of row)e.style.removeProperty('--pair-height')
 // На телефоне экспликации и показатели стоят на общих строках сетки.
 const heights=rows.map(row=>Math.max(...row.map(e=>e.offsetHeight)))
 rows.forEach((row,i)=>row.forEach(e=>e.style.setProperty('--pair-height',heights[i]+'px')))
 if(phoneLayout.matches){
  for(const panel of panels)panel.querySelector('.info').style.removeProperty('margin-top')
  return
 }
 // Высоты легенд различаются, если в проекте добавляются классы или обозначения.
 const legends=panels.map(p=>p.querySelector('.key').getBoundingClientRect().height)
 const maxHeight=Math.max(...legends)
 panels.forEach((p,i)=>p.querySelector('.info').style.marginTop=(maxHeight-legends[i])+'px')
}
async function loadCatalog(){
 const root='03_MAPS/'
 async function scheme(folder,library=false){
  const cfg=await json(folder+'/config.json')
  const indicators=cfg.indicators===false?{}:await json(folder+'/indicators.json')
  const layers=cfg.layers.map(layer=>{
   if(typeof layer==='string'&&!library)return layer
   const spec=typeof layer==='string'?{id:layer,title:layer}:layer
   const local=p=>p.startsWith(root)||p.startsWith('01_SOURCE_DATA/')?p:folder+'/'+p
   if(spec.path)return {...spec,path:local(spec.path)}
   const files={}
   for(const state of states)files[state]=local(spec.files?.[state]||state+'/'+(cfg.files?.[spec.id]||spec.id+'.geojson'))
   return {...spec,files}
  })
  return {...cfg,folder,layers,indicators,library}
 }
 const proposal=await json(root+'proposal/catalog.json')
 const schemes=await Promise.all([scheme(root+'master_plan'),...proposal.maps.map(p=>scheme(root+'proposal/'+p))])
 const libraries={}
 for(const id of ['BlocksNet','IduEdu','ObjectNat','Urbanomy']){
  const dir=root+'libraries/'+id+'/'
  libraries[id]=[]
  try{
   const index=await json(dir+'catalog.json')
   for(const path of index.maps){
    try{libraries[id].push(await scheme(dir+path,true))}
    catch(e){failure(new Error(id+' / '+path+' · '+e.message))}
   }
  }catch(e){failure(new Error(id+' · '+e.message))}
 }
 return {categories:proposal.categories,schemes,libraries}
}
async function start(){
 page()
 window.onhashchange=page
 settings=await json('04_DASHBOARD/config/dashboard.json')
 json('03_MAPS/indicators.json').then(data=>renderIndicators($('#tep'),data,settings.icons)).catch(failure)
 document.documentElement.style.setProperty('--new-building',settings.newBuilding)
 catalog=await loadCatalog()
 for(const s of catalog.schemes.filter(s=>s.category==='urban_services'))
  for(const id of s.layers)serviceGroup[id]=s
 overview=new MapView($('#plan canvas'),settings,false)
 sides=states.map((state,i)=>{
  const fragment=$('#side').content.cloneNode(true)
  const panel=fragment.querySelector('aside'),select=panel.querySelector('.picker summary')
  const canvas=fragment.querySelector('canvas'),notice=fragment.querySelector('.notice')
  const heading=fragment.querySelector('h2')
  heading.textContent=titles[i]
  canvas.ariaLabel=titles[i]
  $('#compare').append(fragment)
  const view=new MapView(canvas,settings)
  view.pick=pick
  view.move=c=>{

   const other=sides[1-i].view
   other.dismiss();other.camera={...c};other.draw()
  }
  return {state,view,select,panel,notice,heading}
 })
 mobileMaps()
 pairScrolling(sides.map(s=>s.panel))
 pairScrolling(sides.map(s=>s.panel.querySelector('.legend')))
 const syncLayout=new ResizeObserver(()=>alignPanels())
 for(const side of sides){
  syncLayout.observe(side.panel)
  const key=side.panel.querySelector('.key')
  syncLayout.observe(key)
  key.ontoggle=()=>{sides.find(s=>s!==side).panel.querySelector('.key').open=key.open}
 }
 $('#fit').onclick=()=>{if(anchor)sides.forEach(s=>s.view.fit(anchor))}
 $('#changes').onclick=()=>{if(changes.length){sides.forEach(s=>s.view.focus(changes))}}
 $('#outlines').onclick=()=>setHighlight(!highlight)
 $('#colorBase').onclick=()=>{
  manualColor=true;colored=!colored
  $('#colorBase').setAttribute('aria-pressed',String(colored))
  renderMaps(true)
 }

 const radius=$('#radius'),button=$('#circle')
 radius.value=settings.radiusMeters
 radius.oninput=()=>{
  if(radius.valueAsNumber>=10&&radius.valueAsNumber<=5000){
   settings.radiusMeters=radius.valueAsNumber
   sides.forEach(s=>s.view.draw())
  }
 }
 radius.onchange=()=>radius.value=settings.radiusMeters
 function circle(on){
  button.setAttribute('aria-pressed',String(on))
  $('#radiusBox').hidden=!on
  for(const {view} of sides){view.circle=on;view.dismiss();view.follow()}
  if(!on)pick(null)

 }
 button.onclick=()=>circle(!sides[0].view.circle)
 circle(false)
 window.onkeydown=e=>{
  if(e.key==='Escape'){circle(false);overview.dismiss()}
 }
 window.addEventListener('online',()=>{tiles.clear();[overview,...sides.map(s=>s.view)].forEach(v=>v.draw())})
 changes=(await load(settings.districts.path)).items
 mapTabs.forEach((btn,i)=>{
  btn.onclick=()=>{
   if(i===3){location.hash='tep';return}
   if(location.hash!=='#maps')history.pushState(null,'','#maps')
   menu(i)
   window.scrollTo(0,0)
   sides.forEach(s=>s.view.resize())
  }
 })
 await menu(0)
 if(location.hash.startsWith('#maps/'))page()
}

function failure(e){
 $('#error').hidden=false
 $('#error').textContent='Не удалось открыть данные. '+e.message
}
window.onunhandledrejection=e=>failure(e.reason)
start().catch(failure)

