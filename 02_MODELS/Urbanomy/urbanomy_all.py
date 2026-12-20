"""Независимые слои по исходным границам каждого состояния. Используются только файлы проекта."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import os
import tempfile
from collections import Counter

MODEL = Path("02_MODELS/Urbanomy")
MAPS = Path("03_MAPS/libraries/Urbanomy")
RESULTS = MODEL / "results"
STATES = ("existing", "masterplan")
KEYS = ("value","form","finance","effects","response192")
SIZE = {"existing":128,"masterplan":192}
INPUT = MODEL / "inputs"
NAMES = {"residential":"Жильё", "business":"Общественно-деловая", "recreation":"Рекреация",
         "industrial":"Производство", "transport":"Транспорт", "special":"Специальное назначение",
         "agriculture":"Сельское хозяйство"}
def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def check_num(x):
    raise ValueError("Недопустимое число JSON " + x)

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=check_num)

def encode(data, pretty=True):
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2 if pretty else None,
                       separators=None if pretty else (",", ":"))+"\n").encode("utf-8")

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes()==data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as t:
        t.write(data)
        tmp = Path(t.name)
    try:
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))

def num(row, key):
    value=float(row[key])
    require(math.isfinite(value), "Нечисловое значение "+key)
    return value

def fmt(x, decimals=1):
    return f"{x:,.{decimals}f}".replace(",", " ").replace(".", ",")

def index(records,get_id,expected=None):
    out={}
    for rec in records:
        i=int(get_id(rec))
        require(i > 0 and i not in out, f"Неверный или повторный № {i}")
        out[i]=rec
    if expected is not None:
        require(set(out)==expected, "Несовпадение списка кварталов")
    return out

def features(fc,expected=None):
    require(fc["type"]=="FeatureCollection","Нужен GeoJSON FeatureCollection")
    return index(fc["features"],lambda f:f["properties"]["row"],expected)

def rings(g):
    require(g["type"] in ("Polygon","MultiPolygon"),"Нужны полигональные кварталы")
    polygons=[g["coordinates"]] if g["type"]=="Polygon" else g["coordinates"]
    require(polygons and all(polygons), "Пустая геометрия")
    for polygon in polygons:
        for ring in polygon:
            require(len(ring)>=4 and ring[0]==ring[-1], "Проблема замыкания кольца")
            for p in ring:
                require(27<p[0]<30 and 58<p[1]<61, "Ожидается WGS84 в Ивангороде")
            yield ring

def feature(g,props):
    return dict(type="Feature",geometry=g,properties=props)

def fc(items):
    return dict(type="FeatureCollection",features=items)

def classify(value,limits,palette):
    return list(palette)[sum(value>limit for limit in limits)]

def money_rub(x):
    return fmt(x/1e6,2)+" млн ₽"

def context_value(i, row, palette):
    unit=num(row,"land_value_per_sqm")
    value=num(row,"land_value")
    area=num(row,"site_area")
    require(area>0 and value>0 and unit>0, f"Недопустимая площадь или цена, № {i}")
    require(math.isclose(unit*area,value,rel_tol=0.00001,abs_tol=1),f"Не сходится цена, № {i}")
    zone=NAMES.get(row["land_use"],"Не определено")
    return {"class":("Малая площадь · вне шкалы" if area<2944 else classify(unit,[1000,2000,3000,5000],palette)),"area":round(area/10000,4),
            "price":round(unit) if area>=2944 else None,"total":round(value/1e6,2),
            "function_ru":zone, "services":int(num(row,"services")), "around":int(num(row,"around")),
            "warning":("Малая площадь, цена за м² ненадёжна" if area<2944 else None)}

def context_form(row,palette):
    n=int(num(row,"count"))
    l=num(row,"l")
    area=num(row,"build_floor_area")
    footprint=num(row,"footprint_area")
    living=num(row,"living_area")
    require(n>=0 and 0<=living<=area+0.01 and footprint>=0, "Проверьте площади застройки")
    shares=[label+" "+fmt(100*num(row,k))+" %" for k,label in NAMES.items() if num(row,k)>=.005]
    if num(row,"unknown")>=.005:
        shares.append("Не определено "+fmt(100*num(row,"unknown"))+" %")
    return {"class":classify(l,[0,1.01,3.001,5.001],palette),"n":n,
            "level":round(l,2) if n else None,"mx":int(num(row,"maximum")) if n else None,
            "foot":round(footprint,1),"gfa":round(area,1),"mxi":round(100*living/area,1) if area else None,
            "uses":" · ".join(shares) or "Нет данных"}

def neighbor_info(events):
    if not events:
        return {"class":"Нет опыта в радиусе 3 км","trials":0}
    src,delta,pct,d=max(events,key=lambda e:(abs(e[1]),-e[0]))
    label=("Снижение от 1 млн ₽" if delta<=-1e6 else "Снижение до 1 млн ₽" if delta<-.005 else
           "Рост от 1 млн ₽" if delta>=1e6 else "Рост до 1 млн ₽" if delta>.005 else "Без изменений")
    return {"class":label,"trials":len(events),"source":src if abs(delta)>.005 else None,
            "distance":round(d) if abs(delta)>.005 else None,"change":round(delta,2),
            "relative":round(pct,3),"up":sum(x[1]>.005 for x in events),"down":sum(x[1]<-.005 for x in events)}

def as_number(v,scale=1,decimals=2):
    if v is None or v=="":
        return None
    x=float(v)
    return round(x*scale,decimals) if math.isfinite(x) else None


def properties(key,i,row,palette,plan):
    props={'row':i}
    if plan:props['group']=row['group']
    if key=='value':
        props.update(context_value(i,row,palette))
    elif key=='form':
        props.update(context_form(row,palette))
    elif key=='finance':
        value=num(row,'capex')/1e6
        props.update(cap=round(value,2),n=as_number(row['npv'],1e-6),rate=as_number(row['irr'],100),
                     ret=as_number(row['roi'],100),pp=as_number(row['payback']),dpp=as_number(row['dpp']))
        props['class']=classify(value,[0,100,300,800],palette)
        if plan:
            for field,source,mul in [('new','capex',1e-6),('new_net','net',1e-6),('new_npv','npv',1e-6),
                  ('new_irr','irr',100),('new_roi','roi',100),('new_pp','payback',1),('new_dpp','dpp',1)]:
                props[field]=as_number(row['new_'+source],mul)
    else:
        props.update(total=round(num(row,'land_value')/1e6,2),around3=row['count3'],total3=round(row['value3']/1e6,2))
        if not plan:
            props['class']='Исходное положение · нет опыта'
        elif key=='response192':
            props.update({k[9:]:v for k,v in row.items() if k.startswith('incoming_')})
        elif 'own_rub' in row:
            near=num(row,'neighbors_rub')/1e6
            props.update(own=round(row['own_rub']/1e6,3),percent=round(row['own_pct'],2),near=round(near,3),
                         tested=int(row['neighbors']),up=int(row['up']),down=int(row['down']))
            props['class']=classify(near,[-10,-.000000005,.000000005,10],palette)
        else:
            props['class']='Только получатель' if row['incoming_trials'] else 'Вне радиуса опытов'
            for k in ('source','trials','change'):props[k]=row.get('incoming_'+k)
    require(props['class'] in palette,f'Шкала {key} {i}')
    return {k:v for k,v in props.items() if v is not None}

def panel(key,data,t,plan):
    m={'Кварталы':str(len(data))}
    if key=='value':
        m.update({'Стоимость земли':money_rub(t['land_value']),'За м² земли':fmt(t['unit_price'],0)+' ₽'})
        note='Прогноз Urbanomy по исходным границам. На малых участках удельная цена ненадёжна.'
        if plan:
            m['Из них в 65 кварталах']=money_rub(sum(num(v,'land_value') for v in data.values() if 'own_rub' in v))
            note='Границы изменились. Разность общих стоимостей включает влияние нового деления территории.'
    elif key=='form':
        m.update({'Здания':fmt(t['count'],0),'Средняя этажность':fmt(t['floors'],2),
                  'Пятно застройки':fmt(t['footprint_area']/1e4,2)+' га','Доля жилья':fmt(t['housing_pct'],2)+' %'})
        note='Этажность взвешена по пятну застройки. Доля жилья рассчитана от площади этажей.'
        if plan:note+=' В сетке учтены 216 новых зданий.'
    elif key=='finance':
        m.update({'Воспроизводство фонда':money_rub(t['capex']),'NPV фонда':money_rub(t['npv'])})
        note='Стоимость строительства всего фонда заново по условным ставкам Urbanomy. Выручка только от жилья.'
        if plan:
            m.update({'Новые здания':money_rub(t['new_capex']),'NPV новых зданий':money_rub(t['new_npv'])})
    elif not plan:
        m.update({'Земля в границах города':money_rub(t['land_value']),'Радиус окружения':'3 км'})
        note='Для исходных границ нет одиночных опытов. В карточке показаны стоимость земли и сведения о соседях. Серый цвет не означает нулевой эффект.'
    elif key=='effects':
        e=[v['neighbors_rub'] for v in data.values() if 'neighbors_rub' in v]
        m.update({'Изменены по одному':str(len(e)),'Рост у соседей':str(sum(x>.005 for x in e)),
                  'Снижение у соседей':str(sum(x<-.005 for x in e)),'Без изменений':str(sum(abs(x)<=.005 for x in e))})
        note='Суммарное влияние одного изменения на соседей до 3 км на фоне мастер-плана. Внутренний эффект показан в карточке.'
    else:
        samples=[v['incoming_change'] for v in data.values() if v['incoming_trials']]
        m.update({'В радиусе опытов':str(len(samples)),'За радиусом':str(len(data)-len(samples)),
                  'Наибольший отклик положительный':str(sum(v>0 for v in samples)),
                  'Отрицательный':str(sum(v<0 for v in samples))})
        note='Для каждого получателя взят наибольший по модулю отклик на замену другого квартала на фоне мастер-плана.'
    if plan:note+=' Контуром выделены 65 кварталов.'
    return dict(metrics=m,text=note)

def render(root,state,data,summary):
    plan=state=='masterplan'
    configs=read(root/INPUT/'schemes.json')
    geo=features(read(root/INPUT/state/'forecast.geojson'),set(data))
    indicators={}
    lines=[]
    for i,obj in geo.items():
        require(abs(num(obj['properties'],'land_value')-num(data[i],'land_value'))<.01,'Сверка прогноза')
        groups=list(rings(obj['geometry']))
        if not plan or 'own_rub' in data[i]:
            lines.append(feature({'type':'MultiLineString','coordinates':groups},{'row':i}))
    for key in KEYS:
        folder=root/MAPS/key/state
        layer=configs[key]['layers'][0]
        output=[feature(geo[i]['geometry'],properties(key,i,row,layer['colors'],plan)) for i,row in data.items()]
        write(folder/'result.geojson',encode(fc(output),False))
        attrs={f['properties']['row']:f['properties'] for f in output}
        bounds=[feature(f['geometry'],attrs[f['properties']['row']]) for f in lines]
        write(folder/'boundaries.geojson',encode(fc(bounds),False))
        indicators[key]=panel(key,data,summary,plan)
    return indicators

def publish(root):
    folder=root/MAPS
    config=read(root/INPUT/'schemes.json')
    panels={s:read(root/RESULTS/s/'indicators.json') for s in STATES}
    for key in KEYS:
        cfg=config[key]
        cfg['layers'].append(dict(id=cfg['id']+'_boundaries',title='Контуры кварталов',
                files={s:s+'/boundaries.geojson' for s in STATES},color='#435674',
                style={'width':.7,'opacity':.75},fields=cfg['layers'][0]['fields']))
        write(folder/key/'config.json',encode(cfg))
        write(folder/key/'indicators.json',encode({s:panels[s][key] for s in STATES}))
    write(folder/'catalog.json',encode({'maps':list(KEYS)}))
    print('Пять схем. У каждой стороны собственные границы.')
