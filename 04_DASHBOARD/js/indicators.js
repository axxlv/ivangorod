'use strict'
// Строка данных содержит ключ, название, единицу, два значения, разность и относительное изменение.
function renderIndicators(root,{groups,history,need},icons){
 const el=sel=>root.querySelector(sel)
 const number=s=>Number(s.replace(',','.'))
 const format=(n,d=0)=>n.toLocaleString('ru-RU',{useGrouping:'always',maximumFractionDigits:d})
 const cell=(s,sign=false)=>{
  if(s==='')return '—'
  const n=number(s),digits=s.split(',')[1]?.length||0
  return (sign&&n>0?'+':'')+n.toLocaleString('ru-RU',{useGrouping:'always',maximumFractionDigits:digits,minimumFractionDigits:digits}).replace('-','−')
 }
 const byId=new Map(groups.flatMap(g=>g.rows.map(r=>[r[0],r])))
 const pair=id=>byId.get(id).slice(3,5).map(number)
 const change=id=>number(byId.get(id)[5])
 const node=(tag,parent,text,cls)=>{
  const e=document.createElement(tag)
  if(text!==undefined)e.textContent=text
  if(cls)e.className=cls
  parent.append(e)
  return e
 }
 function symbol(parent,id){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  svg.setAttribute('viewBox','-4 -4 32 32')
  svg.setAttribute('aria-hidden','true')
  const path=document.createElementNS(svg.namespaceURI,'path')
  path.setAttribute('d',icons[id])
  svg.append(path)
  parent.append(svg)
 }
 const map=(parent,lib,id,cls)=>{
  const a=node('a',parent,undefined,cls)
  a.href='#maps/'+lib+'/'+id
  return a
 }
 const arrow=parent=>node('span',parent,'→','tepArrow').setAttribute('aria-hidden','true')
 function selector(container,draw){
  const buttons=[...container.children]
  buttons.forEach((b,i)=>b.onclick=()=>{
   buttons.forEach(btn=>btn.setAttribute('aria-pressed',String(btn===b)))
   draw(i)
  })
 }
 // Сводка и таблица используют один и тот же набор значений.
 for(const [id,label,unit] of [[10,'новых зданий',''],[8,'городских сервиса',''],[21,'жилой площади','тыс. м²']]){
  const item=node('div',el('.tepFigures'))
  const n=node('strong',item,'+'+(unit?format(change(id)/1000,1):format(change(id))))
  if(unit)node('small',n,' '+unit)
  node('span',item,label)
 }
 el('.tepJump').onclick=()=>{
  el('.tepFull h3').focus({preventScroll:true})
  el('.tepFull').scrollIntoView({block:'start'})
 }
 const services=[
  ['medical','hospital',null],['pharmacy','pharmacy',4],['kindergarten','kindergarten',1],
  ['park','park',6],['school','school',0],['supermarket','supermarket',5],['bus_stop','bus_stop',7]
 ]
 const questions=[
  'Какая доля жителей может дойти от дома за 15 минут?',
  'Сколько жителей могут дойти от дома за 15 минут?',
  'Сколько минут в среднем занимает путь от дома до ближайшего объекта?'
 ]
 function plot(mode){
  el('.tepQuestion').textContent=questions[mode]
  const start=[66,75,84][mode],unit=[' %','',' мин'][mode]
  const limit=[100,pair(2)[1],Math.max(...services.flatMap(([, ,offset])=>pair(offset===null?'m86':84+offset)))][mode]
  const chart=el('.tepPlot')
  chart.replaceChildren()
  const labels=node('div',chart,undefined,'tepLine tepLabels')
  node('span',labels,'Объекты')
  node('span',labels,'Сейчас','tepNow')
  node('span',labels,'По проекту','tepThen')
  for(const [key,icon,offset] of services){
   const id=offset===null?'m'+(start+2):start+offset
   const title=byId.get(id)[1],values=pair(id)
   const row=map(chart,'IduEdu','iduedu_walk_'+key,'tepLine')
   row.title='Открыть карту · '+title
   const name=node('div',row,undefined,'tepName')
   symbol(name,icon)
   node('span',name,title)
   const bars=node('div',row,undefined,'tepBars')
   bars.setAttribute('aria-hidden','true')
   values.forEach((value,i)=>{
    const text=format(value,2)+unit
    node('i',bars).style.width=Math.min(100,value/limit*100)+'%'
    node('span',row,text,i?'tepThen':'tepNow')
   })
   row.setAttribute('aria-label',title+'. Сейчас '+format(values[0],2)+unit+', по проекту '+format(values[1],2)+unit+'. Открыть карту')
   arrow(row)
  }
 }
 selector(el('.tepChart .tepTabs'),plot)
 plot(0)
 for(const [key,id,minutes,capacity] of [['school',106,15,122],['kindergarten',113,7,115]]){
  const a=map(el('.tepSchools'),'BlocksNet','blocksnet_'+key+'_provision','tepSchool')
  const name=node('div',a,undefined,'tepName')
  symbol(name,key)
  node('strong',name,(key==='school'?'Школы':'Детские сады')+' · '+minutes+' минут')
  arrow(name)
  const [before,after]=pair(id)
  const result=node('div',a,undefined,'tepResult')
  node('span',result,format(before,1)+' %')
  node('span',result,'→')
  node('strong',result,format(after,1)+' %')
  const track=node('div',a,undefined,'tepTrack')
  track.setAttribute('aria-hidden','true')
  node('i',track).style.width=before+'%'
  node('i',track).style.width=after+'%'
  const seats=node('div',a,undefined,'tepSeats')
  node('span',seats,'Мест по проекту ')
  node('b',seats,format(pair(capacity)[1]))
  node('span',seats,'Потребность по городу ')
  node('b',seats,format(need[key]))
  a.title='Открыть расчёт обеспеченности · BlocksNet'
 }
 for(const [cls,scope,id] of [['.tepLandCity','Весь город',130],['.tepLandArea','65 кварталов с проектными изменениями',135]]){
  const block=el(cls)
  node('span',block,scope)
  const [a,b]=pair(id)
  const value=node('div',block)
  node('span',value,format(a,2)+' → ')
  node('strong',value,format(b,2)+' млрд ₽')
  node('b',value,cell(byId.get(id)[6],true)+' %')
 }
 const headings=['Показатель','Ед. изм.','Сейчас','По проекту','Разница','Изм., %']
 const oldHeadings=['Показатель','Ед. изм.','Ранее','Уточнено','Разница','Изм., %']
 const columns=[[0,1,2,3,4,5],[0,1,2],[0,1,3]]
 // Для одного сценария единицы стоят рядом с числами. Обе шкалы фиксированы при смене режима.
 function singleScenario(box,g,mode){
  const column=mode+2
  const values=node('dl',box,undefined,'tepValues')
  values.setAttribute('aria-label',g.title+' · '+headings[column-1])
  if(g.rows.length>1){
   values.classList.add('tepSplit')
   values.style.setProperty('--rows',Math.ceil(g.rows.length/2))
  }
  if(g.scale)values.classList.add('tepScaled')
  for(const record of g.rows){
   const item=node('div',values)
   node('dt',item,record[1])
   const val=node('dd',item)
   if(g.scale){
    const track=node('div',val,undefined,'tepMeter')
    track.setAttribute('aria-hidden','true')
    node('i',track).style.width=(100*number(record[column])/g.scale)+'%'
   }
   const text=node('span',val,cell(record[column]))
   node('small',text,' '+record[2])
  }
 }
 function group(parent,g,mode,open,old=false){
  const box=node('details',parent)
  box.open=open
  const head=node('summary',box)
  node('span',head,g.title)
  node('span',head,g.rows.length)
  if(mode){
   node('span',head,headings[mode+1],'tepMode')
   singleScenario(box,g,mode)
  }else{
   const wrap=node('div',box,undefined,'tepTable')
   const table=node('table',wrap)
   table.setAttribute('aria-label',g.title)
   const header=table.createTHead().insertRow()
   const cols=[0,2,3,4,5]
   const labels=old?oldHeadings:headings
   for(const col of cols)node('th',header,labels[col]).scope='col'
   const body=table.createTBody()
   for(const [,name,unit,a,b,d,r] of g.rows){
    const row=body.insertRow()
    const title=node('th',row,name)
    title.scope='row'
    node('small',title,'\u00a0· '+unit)
    const cells=[cell(a),cell(b),cell(d,true)+(unit==='%'?' п. п.':''),cell(r,true)]
    cells.forEach((value,i)=>{
     const td=node('td',row,value,i===1?'tepValue':'')
     td.setAttribute('data-label',labels[i+2])
    })
   }
  }
  if(g.note)node('p',box,g.note,'tepNote')
 }
 const picker=el('.tepPicker'),filter=picker.querySelector('button'),options=el('#tepOptions')
 const query=el('.tepSearch input')
 const normalize=s=>s.toLowerCase().replaceAll('ё','е')
 const expand=el('.tepExpand'),reset=el('.tepReset')
 const list=el('.tepGroups')
 const sections=['Все разделы',...groups.map(g=>g.title)]
 let cursor=0,prefix='',lastKey=0
 const choices=sections.map((name,i)=>{
  const item=node('div',options,name)
  item.id='tepOption'+i
  item.setAttribute('role','option')
  item.setAttribute('aria-selected',String(i===0))
  item.onclick=()=>choose(i)
  return item
 })
 function closeOptions(){
  options.hidden=true
  filter.setAttribute('aria-expanded','false')
  filter.removeAttribute('aria-activedescendant')
  prefix=''
 }
 function choose(i){
  filter.value=i?String(i-1):''
  filter.firstElementChild.textContent=sections[i]
  filter.title=sections[i]
  choices.forEach((item,k)=>item.setAttribute('aria-selected',String(i===k)))
  closeOptions()
  refresh()
 }
 function moveTo(i){
  cursor=Math.min(Math.max(0,i),choices.length-1)
  const item=choices[cursor]
  choices.forEach(option=>option.classList.toggle('is-current',option===item))
  filter.setAttribute('aria-activedescendant',item.id)
  const top=item.offsetTop
  if(top<options.scrollTop)options.scrollTop=top-4
  else if(top+item.offsetHeight>options.scrollTop+options.clientHeight)options.scrollTop=top+item.offsetHeight-options.clientHeight+4
 }
 function positionOptions(){
  if(options.hidden)return
  const rect=filter.getBoundingClientRect()
  const above=rect.top,below=window.innerHeight-rect.bottom
  const up=below<340&&above>below
  options.classList.toggle('opens-up',up)
  options.style.maxHeight=Math.min(480,Math.max(100,(up?above:below)-18))+'px'
 }
 function openOptions(){
  options.hidden=false
  filter.setAttribute('aria-expanded','true')
  positionOptions()
  moveTo(filter.value===''?0:Number(filter.value)+1)
 }
 filter.onclick=()=>options.hidden?openOptions():closeOptions()
 filter.onkeydown=e=>{
  if(e.key==='Escape'||e.key==='Tab'){
   if(!options.hidden&&e.key==='Escape'){e.preventDefault();e.stopPropagation()}
   closeOptions()
   return
  }
  if(e.key==='Enter'||e.key===' '){
   e.preventDefault()
   if(options.hidden)openOptions()
   else choose(cursor)
   return
  }
  const jump={ArrowDown:cursor+1,ArrowUp:cursor-1,Home:0,End:choices.length-1}
  if(Object.hasOwn(jump,e.key)){
   e.preventDefault()
   if(options.hidden)openOptions()
   else moveTo(jump[e.key])
  }else if(e.key.length===1&&!e.ctrlKey&&!e.metaKey&&!e.altKey){
   e.preventDefault()
   if(options.hidden)openOptions()
   const now=Date.now()
   prefix=(now-lastKey>850?'':prefix)+normalize(e.key)
   lastKey=now
   const found=sections.findIndex(s=>normalize(s).startsWith(prefix))
   if(found>=0)moveTo(found)
  }
 }
 options.onmousedown=e=>e.preventDefault()
 document.addEventListener('pointerdown',e=>{if(!picker.contains(e.target))closeOptions()})
 document.addEventListener('focusin',e=>{if(!picker.contains(e.target))closeOptions()})
 window.addEventListener('resize',positionOptions)
 window.addEventListener('hashchange',closeOptions)
 let visible=[],tableMode=0
 function updateExpand(){
  const open=[...list.children].every(d=>d.open)
  expand.textContent=open?'Свернуть всё':'Развернуть всё'
 }
 function refresh(){
  const words=normalize(query.value.trim()).split(/\s+/).filter(Boolean)
  el('.tepFull>.tepCaption').hidden=tableMode!==0
  const filtered=!!words.length||filter.value!==''
  visible=[]
  list.replaceChildren()
  for(const [i,g] of groups.entries()){
   if(filter.value!==''&&i!==Number(filter.value))continue
   const entries=g.rows.filter(row=>{
    const term=normalize(g.title+' '+row[1]+' '+row[2])
    return words.every(w=>term.includes(w))
   })
   if(entries.length){
    const scale=g.rows.every(r=>r[2]==='%')?100:
     g.rows.every(r=>r[2]==='мин'||r[2]==='чел.')?Math.max(...g.rows.flatMap(r=>[number(r[3]),number(r[4])])):0
    const part={...g,rows:entries,scale}
    visible.push(part)
    group(list,part,tableMode,filtered||openGroups.has(g.title))
   }
  }
  const count=visible.reduce((n,g)=>n+g.rows.length,0)
  el('.tepTools [role="status"]').textContent=count?'Показателей · '+count+'     Разделов · '+visible.length:'Показателей по этому запросу нет'
  expand.hidden=!count
  reset.hidden=!filtered
  el('.tepFull>.tepHeading .tepDownload').disabled=!count
  updateExpand()
 }
 const openGroups=new Set([groups[0].title])
 list.addEventListener('toggle',e=>{
  if(!query.value.trim()&&!filter.value){
   const name=e.target.querySelector('summary span').textContent
   if(e.target.open)openGroups.add(name)
   else openGroups.delete(name)
  }
  updateExpand()
 },true)
 expand.onclick=()=>{
  const all=[...list.children]
  const on=all.some(d=>!d.open)
  all.forEach(d=>d.open=on)
  updateExpand()
 }
 reset.onclick=()=>{query.value='';choose(0);query.focus()}
 query.oninput=refresh
 selector(el('.tepFilters .tepTabs'),mode=>{tableMode=mode;refresh()})
 refresh()
 const archive=el('.tepHistory')
 el('.tepPrint').onclick=()=>window.print()
 // На бумаге открываем все найденные строки. После печати возвращаем выбор пользователя.
 let closed=[]
 window.addEventListener('beforeprint',()=>{
  if(root.hidden||root.closest('section').hidden)return
  closed=[...list.querySelectorAll('details:not([open])')]
  closed.forEach(d=>d.open=true)
 })
 window.addEventListener('afterprint',()=>{
  closed.forEach(d=>d.open=false)
  closed=[]
 })
 archive.ontoggle=()=>{
  if(archive.open&&!archive.querySelector('details'))history.forEach(g=>group(archive.querySelector('div'),g,0,false,true))
 }
 function download(parts,mode,old=false){
  const cols=columns[mode]
  const rows=[['Раздел',...cols.map(c=>(old?oldHeadings:headings)[c])]]
  for(const g of parts)for(const [,name,unit,...values] of g.rows){
   const fields=[name,unit==='%'&&mode===0?'% (разница в п. п.)':unit,...values]
   rows.push([g.title,...cols.map(c=>fields[c])])
  }
  const csv=rows.map(row=>row.map(s=>'"'+s.replaceAll('"','""')+'"').join(';')).join('\r\n')
  const a=node('a',root)
  a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}))
  a.download='Ивангород — '+(old?'Уточнение расчётов':['Сравнение','Сейчас','Мастер-план'][mode])+'.csv'
  a.click()
  a.remove()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
 }
 el('.tepFull>.tepHeading .tepDownload').onclick=()=>download(visible,tableMode)
 el('.tepHistory .tepDownload').onclick=()=>download(history,0,true)
}
