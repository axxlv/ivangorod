"""Выгрузка семи схем по общей сетке. Используются только файлы проекта."""
from __future__ import annotations

import csv
import io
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
KEYS = ("value", "form", "finance", "strategy", "effects", "example19")
ALL = set(range(1, 193))
OUTCOLOR = "#D5DADF"
NAMES = {"residential":"Жильё", "business":"Общественно-деловая", "recreation":"Рекреация",
         "industrial":"Производство", "transport":"Транспорт", "special":"Специальное назначение",
         "agriculture":"Сельское хозяйство"}
BOUND = "Границы 65 проектных кварталов"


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
        require(i in ALL and i not in out, f"Неверный или повторный № {i}")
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

def context_value(i, row, pair, palette):
    a,b=pair
    unit=num(row,"land_value_per_sqm")
    value=num(row,"land_value")
    area=num(row,"site_area")
    require(area>0 and value>0 and unit>0, f"Недопустимая площадь или цена, № {i}")
    require(math.isclose(unit*area,value,rel_tol=0.00001,abs_tol=1),f"Не сходится цена, № {i}")
    change=num(b,"land_value")-num(a,"land_value")
    zone=NAMES.get(row["land_use"],"Не определено")
    return {"class":("Малая площадь · вне шкалы" if area<2944 else classify(unit,[1000,2000,3000,5000],palette)),"area":round(area/10000,4),
            "price":round(unit) if area>=2944 else None,"total":round(value/1e6,2),"delta":round(change/1e6,3),
            "growth":round(100*change/num(a,"land_value"),2),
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

def incoming(path,project):
    """Наибольший по модулю отклик на замену другого квартала, без сложения опытов."""
    answer={s:{i:[] for i in ALL} for s in STATES}
    seen=set()
    own=Counter()
    for r in rows(path):
        s=r["background"]
        src=int(r["source_row"]); dst=int(r["recipient_row"])
        key=(s,src,dst)
        require(key not in seen and s in STATES and src in project and dst in ALL,"Неверная пара соседей")
        seen.add(key)
        if src==dst:
            own[s]+=1
            continue
        d=num(r,"distance_m")
        delta=num(r,"delta_rub")
        require(0<d<=3000.00001 and abs(num(r,"with_rub")-num(r,"without_rub")-delta)<.02,
                "Ошибка разности цен у соседей")
        answer[s][dst].append((src,delta,num(r,"delta_pct"),d))
    require(all(own[s]==65 for s in STATES),"Ожидаются 130 экспериментов")
    return answer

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

def full_props(key,row,old,layer):
    if key=="finance":
        value=num(row,"capex")/1e6
        return dict(cap=round(value,2),new=as_number(row["increment"],1e-6),
            new_net=as_number(row["new_net"],1e-6),new_npv=as_number(row["new_npv"],1e-6),
            new_irr=as_number(row["new_irr"],100),new_roi=as_number(row["new_roi"],100),
            new_pp=as_number(row["new_payback"]),new_dpp=as_number(row["new_dpp"]),
            n=as_number(row["npv"],1e-6),rate=as_number(row["irr"],100),
            ret=as_number(row["roi"],100),pp=as_number(row["payback"]),dpp=as_number(row["dpp"]),
            **{"class":classify(value,[0,100,300,800],layer["colors"])})
    if key=="effects":
        near=num(row,"neighbors_rub")/1e6
        return dict(own=as_number(row["own_rub"],1e-6,3),percent=as_number(row["own_pct"]),
                    near=round(near,3),up=int(num(row,"up")),down=int(num(row,"down")),
                    tested=int(num(row,"neighbors")),
                    **{"class":classify(near,[-10,-.000000005,.000000005,10],layer["colors"])})
    if key=="strategy":
        counts={k:int(num(row,k)) for k in ("study","jobs","life")}
        n=sum(v>0 for v in counts.values())
        props={"class":list(layer["colors"])[n],**counts,"observed":n}
        flags=tuple(counts[k]>0 for k in ("study","jobs","life"))
        props["reading"]={
            (True,True,True):"Есть условия для учёбы, работы и повседневной жизни. Нужна проверка занятости выпускников.",
            (False,True,True):"Есть услуги и деловые объекты. Связь с профильным образованием слабее.",
            (False,True,False):"Представлены экономические функции. Учебные и бытовые услуги требуют проверки.",
            (False,False,True):"Есть повседневные услуги. Учебные и экономические связи не подтверждены.",
            (False,False,False):"В выбранном окружении нет отмеченных объектов трёх групп. Для вывода о спросе данных мало."
        }.get(flags,"Набор функций требует дополнительной проверки.")
        if old is not None:
            for field in ("score","details","note"):
                if old.get(field) is not None:
                    props[field]=old[field]
        return props
    raise ValueError(key)


def extend_maps(root):
    root=Path(root)
    m=root/MAPS
    r=root/RESULTS
    catalog=read(m/"catalog.json")
    require(all(catalog["maps"].count(k)==1 for k in KEYS), "Не найдены шесть исходных схем Urbanomy")
    # Не используем повторяющийся FID. Берём общий ряд из masterplan.
    source={s:index(rows(r/f"all_{s}.csv"),lambda x:x["row"],ALL) for s in STATES}
    project=set(index(rows(r/"masterplan.csv"),lambda x:x["row"]))
    require(len(project)==65 and 19 in project, "Перечень должен содержать 65 проектных кварталов")
    index(rows(r/"existing.csv"),lambda x:x["row"],project)
    common=features(read(m/"example19"/STATES[0]/"result.geojson"),ALL)
    geoms={i:common[i]["geometry"] for i in sorted(ALL)}
    second=features(read(m/"example19"/STATES[1]/"result.geojson"),ALL)
    for i,geom in geoms.items():
        list(rings(geom))
        require(geom==second[i]["geometry"],f"Разные границы № {i}")
        a,b=[source[s][i] for s in STATES]
        require(a["group"]==b["group"] and (a["group"]!="Вне перечня")== (i in project),f"Группа № {i}")
        require(math.isclose(num(a,"site_area"),num(b,"site_area"),abs_tol=.001),f"Площадь № {i}")
    border=fc([feature({"type":"MultiLineString","coordinates":list(rings(geoms[i]))},
                       {"row":i,"group":source["masterplan"][i]["group"]}) for i in sorted(project)])
    changes={}
    def put(path,data):
        changes[path]=encode(data,path.suffix!=".geojson")
    inc=incoming(r/"neighbors.csv",project)
    # Отдельная схема показывает кварталы-получатели и не меняет трактовку исходных шести.
    newkey="response192"
    require(not (m/newkey/"config.json").exists() or read(m/newkey/"config.json").get("id")=="urbanomy_response192",
            "Имя дополнительной карты уже занято")
    if newkey not in catalog["maps"]:
        catalog["maps"].append(newkey)
    require(catalog["maps"].count(newkey)==1,"Повтор дополнительной схемы")
    put(m/"catalog.json",catalog)
    for key in (*KEYS,newkey):
        folder=m/key
        if key==newkey:
            cfg=dict(id="urbanomy_response192",title="Отклик соседних кварталов",layers=[
                dict(id="urbanomy_response192_layer",title="Наибольший отклик по модулю",
                     field="class",files={s:s+"/result.geojson" for s in STATES},
                     colors={"Снижение от 1 млн ₽":"#963e40","Снижение до 1 млн ₽":"#d98060",
                             "Без изменений":"#f0e9d8","Рост до 1 млн ₽":"#69b3a5",
                             "Рост от 1 млн ₽":"#146d70","Нет опыта в радиусе 3 км":OUTCOLOR},
                     fields={"row":"Квартал №","group":"Территория","source":"Изменённый квартал №",
                             "distance":"Расстояние, м","change":"Отклик, ₽","relative":"Отклик, %",
                             "trials":"Проверено соседей","up":"С ростом","down":"Со снижением"})])
            ind={s:{"metrics":{},"text":""} for s in STATES}
        else:
            cfg=read(folder/"config.json")
            ind=read(folder/"indicators.json")
        layer=cfg["layers"][0]
        require(layer["field"]=="class" and layer["id"].startswith("urbanomy_"),"Неизвестный формат схемы")
        if key=="example19":
            layer["colors"]["Вне 3 км"]="#c9d2df"
        if key=="strategy":
            cfg["title"]="Цель развития и среда"
            layer["title"]="Группы объектов в окружении"
            layer["colors"]={"Нет отмеченных групп":"#deded8","Одна группа":"#bcdfdb","Две группы":"#599e9d","Три группы":"#18536b"}
            reviews=read(r/"strategy.json")["reviews"]
            layer["fields"]={"row":"Квартал №","group":"Территория","reading":"Оценка среды ChatGPT","study":"Учебные объекты","jobs":"Экономические объекты",
                "life":"Повседневные услуги","score":"Оценка территории ChatGPT, из 100","details":"Баллы по направлениям из 4","note":"Оценка территории"}
        if key=="finance":
            layer["fields"].update({"new_net":"Сальдо новых зданий, млн ₽","new_npv":"NPV новых зданий, млн ₽",
                "new_irr":"IRR новых зданий, %","new_roi":"ROI новых зданий, %","new_pp":"Окупаемость новых зданий, лет",
                "new_dpp":"С дисконтом для новых зданий, лет"})
            layer["fields"]["dpp"]="Дисконтированный возврат, лет"
        if key=="effects":
            layer["fields"].update({"tested":"Проверены соседи","trials":"Проверено изменений вокруг","source":"Макс. отклик от квартала №","change":"Его эффект, ₽","totalchange":"Смена всего сценария, млн ₽"})
            layer["colors"].update({"Только получатель":"#b3c2d5","Вне радиуса опытов":"#e6e9ed"})
        if key=="value":
            layer["colors"].pop("Малая площадь · вне шкалы",None)
            require(len(layer["colors"])==5,"Неожиданная шкала стоимости")
            layer["colors"]["Малая площадь · вне шкалы"]="#bfa88a"
            layer["fields"].update({"delta":"Проект минус база, млн ₽","growth":"Изменение, %","warning":"Ограничение"})
        if key=="form":
            require(len(layer["colors"])==5,"Неожиданная шкала этажности")
            layer["fields"]["dfoot"]="Изменение пятна, м²"
            layer["fields"]["dgfa"]="Изменение этажных площадей, м²"
        if key!="example19":
            cfg["layers"]=[layer,dict(id=cfg["id"]+"_outline", title=BOUND, path="project.geojson",
                             color="#283451",style=dict(width=1.1,opacity=.9),fields={"row":"Квартал №","group":"Территория"})]
            put(folder/"project.geojson",border)
        put(folder/"config.json",cfg)
        for s in STATES:
            src=source[s]
            require(layer["files"][s]==s+"/result.geojson","Нестандартный путь результата")
            path=folder/layer["files"][s]
            if key!=newkey:
                old=features(read(path))
                require(set(old)==ALL or set(old)==project,f"Неожиданный охват {key} {s}")
                for i,item in old.items():
                    require(item["geometry"]==geoms[i],f"Несовпадение границ {key}, № {i}")
            if key=="example19":
                checked={int(t["recipient_row"]):t for t in rows(r/"neighbors.csv")
                         if t["background"]==s and int(t["source_row"])==19}
                for i,item in old.items():
                    p=item["properties"]
                    if i not in checked:
                        require(p["dist"]>=3000 and not p["delta"],"Вне радиуса № 19")
                        p["class"]="Вне 3 км"
                    else:
                        require(abs(p["delta"]*1e6-num(checked[i],"delta_rub"))<501,"Эффект № 19")
                put(path,fc(list(old.values())))
                continue
            result=[]
            for i in sorted(ALL):
                pair=source["existing"][i],source["masterplan"][i]
                props={"row":i,"group":src[i]["group"] if i in project else "Вне проектного перечня"}
                if key=="value":
                    props.update(context_value(i,src[i],pair,layer["colors"]))
                elif key=="form":
                    props.update(context_form(src[i],layer["colors"]))
                    for dst,field in [("dfoot","footprint_area"),("dgfa","build_floor_area")]:
                        props[dst]=round(num(pair[1],field)-num(pair[0],field),1)
                elif key==newkey:
                    props.update(neighbor_info(inc[s][i]))
                elif key=="effects":
                    ev=neighbor_info(inc[s][i])
                    props["totalchange"]=as_number(src[i]["value_delta"],1e-6,3)
                    if i in project:
                        props.update(full_props(key,src[i],None,layer))
                    else:
                        props["class"]="Только получатель" if ev["trials"] else "Вне радиуса опытов"
                        for name in ("source","trials","change"):
                            props[name]=ev.get(name)
                else:
                    prev=None
                    if key=="strategy" and i in project:
                        review=reviews[s][src[i]["group"]]
                        prev=dict(score=round(100*review["score"],1),details=" / ".join(map(str,review["criteria"].values())),note=review["note"])
                    props.update(full_props(key,src[i],prev,layer))
                require(props["class"] in layer["colors"],f"Нет класса № {i}")
                result.append(feature(geoms[i],props))
            put(path,fc(result))
            panel=ind[s]
            metrics=panel["metrics"]
            vals=[src[i] for i in sorted(ALL)]
            total=lambda k:math.fsum(num(row,k) for row in vals)
            if key=="value":
                project_total=sum(num(src[i],"land_value") for i in project)
                city_total=total("land_value")
                metrics={"Все 192 квартала":money_rub(city_total),"На м² земли":fmt(city_total/total("site_area"),0)+" ₽",
                         "Из них 65 проектных":money_rub(project_total),"Остальные 127":money_rub(city_total-project_total)}
                text="Цены модели без местной калибровки. Контур выделяет проект. Для малых полигонов цена за м² ненадёжна."
                if s=="masterplan":
                    delta=city_total-sum(num(row,"land_value") for row in source["existing"].values())
                    metrics["Прирост по всей сетке"]=money_rub(delta)
            elif key=="form":
                metrics={"Кварталы":"192, из них 65 в проекте","Здания в сетке":str(round(total("count"))),
                         "Средняя этажность":fmt(sum(num(v,"l")*num(v,"footprint_area") for v in vals)/total("footprint_area"),2),
                         "Пятно застройки":fmt(total("footprint_area")/10000,2)+" га",
                         "Жильё в площади этажей":fmt(100*total("living_area")/total("build_floor_area"))+" %"}
                text="Средние рассчитаны по всем кварталам. В карточках приведена разность между проектом и базой. Пустые кварталы выделены отдельно."
            elif key==newkey:
                used=[f["properties"] for f in result if f["properties"]["trials"]]
                metrics={"Кварталы":"192","Опыты в радиусе 3 км":str(len(used))+" кварт.",
                         "Рост преобладает по модулю":str(sum(p["change"]>0 for p in used)),
                         "Снижение преобладает по модулю":str(sum(p["change"]<0 for p in used))}
                text=("На фоне существующей застройки. " if s=="existing" else "На фоне мастер-плана. ")+"Для каждого квартала показан самый большой по модулю отклик на изменение другого квартала. Эффекты не складываются."
            elif key=="finance":
                metrics={"Кварталы":"192","Воспроизводство фонда":money_rub(total("capex")),
                         "NPV воспроизводства":money_rub(total("npv")),
                         "Вложения в новые здания":money_rub(total("increment")),"NPV новых зданий":money_rub(total("new_npv"))}
                text="Цвет показывает стоимость строительства всего фонда заново. Для нового строительства приведена отдельная сумма. Доход только от жилья. Земля, внешние сети и дороги не включены."
            elif key=="effects":
                tested=[src[i] for i in project]
                metrics={"Кварталы":"192","Изменены по одному":"65","Рост у соседей":str(sum(num(v,"neighbors_rub")>.005 for v in tested)),
                         "Потери у соседей":str(sum(num(v,"neighbors_rub")<-.005 for v in tested)),
                         "Без эффекта у соседей":str(sum(abs(num(v,"neighbors_rub"))<=.005 for v in tested))}
                text=("Фон — текущий город. " if s=="existing" else "Фон — мастер-план. ")+"Для 65 кварталов показан суммарный эффект у соседей до 3 км. Остальные отмечены по участию в опытах. Отдельные опыты не складываются."
            elif key=="strategy":
                metrics={"Кварталы":"192","Цель для 65 кварталов":fmt(100*reviews[s]["65 кварталов"]["score"],0)+" / 100","Обучение":str(sum(num(v,"study")>0 for v in vals)),
                         "Экономические объекты":str(sum(num(v,"jobs")>0 for v in vals)),
                         "Повседневные услуги":str(sum(num(v,"life")>0 for v in vals)),
                         "Все три группы":str(sum(num(v,"goal_categories")==3 for v in vals))}
                text="Цвет показывает число групп объектов в квартале и у соседей до 500 м между центроидами. Это признаки среды. Оценка ChatGPT по семи проектным территориям сохранена в карточках."
            ind[s]={"metrics":metrics,"text":text}
        if key!="example19":
            put(folder/"indicators.json",ind)
    for path,data in changes.items():
        write(path,data)
    verify(root)

def verify(root):
    m=Path(root)/MAPS
    ids=set()
    for key in (*KEYS,"response192"):
        folder=m/key
        cfg=read(folder/"config.json")
        require(cfg["id"] not in ids, "Повтор ID схемы")
        ids.add(cfg["id"])
        layer=cfg["layers"][0]
        for s in STATES:
            byid=features(read(folder/layer["files"][s]),ALL)
            counts=Counter(f["properties"]["class"] for f in byid.values())
            require(counts.keys()<=layer["colors"].keys(),"Ошибка шкалы")
            if key=="effects":
                require(sum("own" in item["properties"] for item in byid.values())==65,"Число экспериментов")
            if key=="strategy":
                require(all("reading" in item["properties"] for item in byid.values()),"Нет трактовки")
            require(read(folder/"indicators.json")[s]["metrics"],"Нет показателей")
        if key!="example19":
            require(len(features(read(folder/cfg["layers"][1]["path"])))==65,"Границы проекта")
    print("7 схем × 2 сценария × 192 квартала. Проверены классы и контуры проекта.")

