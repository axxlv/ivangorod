"""Выгрузка схем Urbanomy и проверка конечных файлов."""
from pathlib import Path
import json
from bisect import bisect_right
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely import get_parts, union_all
from analysis import MAP, ROOT, STATES, LABEL, USES, save

SEQUENTIAL = ["#E1EDDF", "#9DD4C4", "#50ADA5", "#28778A", "#273D61"]
DIVERGING = ["#A73937", "#DE8560", "#F5E9CE", "#73BEB0", "#14696D"]
GRAY = "#C7CBCF"
ROW = {"row": "Квартал"}
GROUP = {"row": "Квартал проекта", "group": "Территория"}


def fmt(n, digits=2):
    return f"{n:,.{digits}f}".replace(",", " ").replace(".", ",").replace("-", "−")


def money(n, divisor=1e9):
    return fmt(n / divisor) + (" млрд ₽" if divisor == 1e9 else " млн ₽")


def bin_label(v, cuts, colors):
    return list(colors)[bisect_right(cuts, v)]


def polygon(geom):
    if geom.geom_type == "GeometryCollection":
        return union_all([g for g in get_parts(geom) if g.geom_type in ("Polygon", "MultiPolygon")])
    return geom


def export_map(key, title, legend, colors, fields, frames, panels):
    folder = MAP / key
    files = {s: f"{s}/result.geojson" for s in STATES}
    layer = dict(id="urbanomy_"+key+"_layer", title=legend, files=files,
                 field="class", colors=colors, fields=fields)
    save(folder/"config.json", dict(id="urbanomy_"+key, title=title, layers=[layer]))
    save(folder/"indicators.json", panels)
    for s, frame in frames.items():
        out = frame[[*fields, "class", "geometry"]].to_crs(4326).copy()
        out.geometry = out.geometry.make_valid().apply(polygon)
        assert out.is_valid.all() and not out.is_empty.any()
        assert np.allclose(out.to_crs(32635).area, frame.area, rtol=0, atol=.05)
        data = json.loads(out.to_json(drop_id=True, na="null"))
        save(folder/files[s], data)
    return key


def panel(metrics, text):
    return dict(metrics=metrics, text=text)


def price_map(native):
    colors = dict(zip(["До 1 тыс.", "1–2 тыс.", "2–3 тыс.", "3–5 тыс.", "От 5 тыс."], SEQUENTIAL))
    colors["Фрагмент до 100 м²"] = GRAY
    fields = {**ROW, "area_ha":"Земля, га", "unit":"Цена, ₽/м²", "total":"Земля, млн ₽",
              "use":"Основная зона", "nearby":"Соседи до 3 км", "services":"Сервисы в квартале"}
    frames, panels = {}, {}
    for s, x in native.items():
        y = x.copy()
        y["area_ha"] = x.site_area/10000
        y["total"] = x.land_value/1e6
        y["unit"] = x.land_value_per_sqm.where(x.site_area >= 100)
        y["use"] = x.land_use.fillna("missing").map(LABEL)
        y["class"] = [bin_label(v, [1000,2000,3000,5000], colors) if pd.notna(v)
                      else "Фрагмент до 100 м²" for v in y.unit]
        frames[s] = y
        total = x.land_value.sum()
        panels[s] = panel({"Кварталы":str(len(x)), "Стоимость земли":money(total),
                           "За квадратный метр":fmt(total/x.site_area.sum(),0)+" ₽/м²",
                           "Мелкие фрагменты":str(y.unit.isna().sum())},
            ("Urbanomy учитывает квартал и соседей до 3 км. Удельные цены мелких фрагментов скрыты. "
             "Модель не проверена по местным сделкам." if s=="existing" else
             "Границы кварталов изменились. Для сравнения на одинаковых границах откройте «Изменение стоимости». "
             "Суммарная оценка включает мелкие фрагменты."))
    return export_map("land_value", "Стоимость земли", "Прогноз, ₽/м²", colors, fields, frames, panels)


def structure(native):
    colors = dict(zip(["Нет зданий","До 2 этажей","2–3 этажа","3–5 этажей","От 5 этажей"],
                      [GRAY,*SEQUENTIAL[1:]]))
    fields = {**ROW,"buildings":"Здания","mean":"Средняя этажность","maximum":"Максимум этажей",
              "foot":"Площадь застройки, м²","gfa":"Площадь этажей, м²","home":"Доля жилья, %",
              "uses":"Зоны по площади земли","around":"Сервисы у соседей до 500 м"}
    frames, panels = {}, {}
    for s,x in native.items():
        y = x.copy()
        y["class"] = [bin_label(v,[.5,2,3,5],colors) for v in x.l]
        y["mean"] = x.l.where(x["count"]>0)
        y["home"] = (100*x.mxi).where(x.build_floor_area>0)
        y["foot"], y["gfa"], y["buildings"] = x.footprint_area, x.build_floor_area, x["count"]
        y["uses"] = [", ".join(f"{LABEL[k]} {fmt(v*100,1)} %" for k,v in
                     sorted(zip([*USES,"missing"],r), key=lambda t:-t[1]) if v>=.005)
                     for r in x[[*USES,"unknown"]].itertuples(index=False,name=None)]
        frames[s] = y
        panels[s] = panel({"Здания":fmt(y.buildings.sum(),0), "Пятно застройки":fmt(y.foot.sum()/1e4)+" га",
            "Средняя этажность":fmt(np.average(x.l,weights=y.foot))+" эт.",
            "Площадь этажей":fmt(y.gfa.sum(),0)+" м²", "Доля жилья":fmt(x.living_area.sum()/y.gfa.sum()*100)+" %"},
            ("Этажность взвешена по пятну застройки. Доля жилья рассчитана от площади этажей. В карточках показаны зоны от 0,5 % площади земли."
             if s=="existing" else f"В границах кварталов добавлено {int(x.added.sum())} зданий. Площадь этажей выросла на "
             f"{fmt(y.gfa.sum()-native['existing'].build_floor_area.sum(),0)} м²."))
    return export_map("development","Застройка и зоны","Средняя этажность",colors,fields,frames,panels)


def comparison(grids):
    fields = {**GROUP,"total":"Земля, млн ₽","delta":"Изменение, млн ₽","pct":"Изменение, %"}
    colors = dict(zip(["До −10 %","−10…−2 %","−2…+2 %","+2…+10 %","От +10 %"],DIVERGING))
    frames, panels = {}, {}
    base = grids["existing"].land_value
    for s,x in grids.items():
        y = x.copy()
        y["total"] = x.land_value/1e6
        y["delta"] = (x.land_value-base)/1e6
        y["pct"] = 100*(x.land_value/base-1)
        y["class"] = [bin_label(v,[-10,-2,2,10],colors) for v in y.pct]
        frames[s] = y
        total = x.land_value.sum()
        panels[s] = panel({"Общая сетка":f"{len(x)} кв.", "Стоимость земли":money(total),
            "К базе":money(total-base.sum()), "Изменение":fmt(100*(total/base.sum()-1))+" %"},
            ("Базовый прогноз пересчитан в проектных границах. Изменение относительно самого себя равно нулю."
             if s=="existing" else "Обе оценки получены на одной сетке. Разница отражает все изменения вместе. Это модельная оценка, а не доход от продажи."))
    return export_map("change","Изменение стоимости","К базе на общей сетке",colors,fields,frames,panels)


def finance_map(grids, totals):
    colors = dict(zip(["Нет зданий","До 100 млн","100–300 млн","300–600 млн","От 600 млн"],
                      [GRAY,*SEQUENTIAL[1:]]))
    fields = {**GROUP,"stock":"Воспроизводство, млн ₽","added":"Новые здания","amount":"Вложения в новые, млн ₽",
              "balance":"Сальдо новых, млн ₽","discounted":"NPV новых, млн ₽","profit":"ROI новых, %",
              "rate":"IRR новых, %","years":"Окупаемость новых, лет"}
    frames, panels = {}, {}
    for s,x in grids.items():
        y = x[x.group!="Вне перечня"].copy()
        y["stock"],y["amount"] = y.capex/1e6, y.increment/1e6
        y["balance"],y["discounted"] = y.new_net/1e6, y.new_npv/1e6
        y["profit"],y["rate"] = y.new_roi*100, y.new_irr*100
        y["years"] = [fmt(t) if pd.notna(t) else ("не окупается" if amt else None)
                      for t,amt in zip(y.new_payback,y.amount)]
        y["class"] = [bin_label(v,[.000001,100,300,600],colors) for v in y.stock]
        frames[s] = y
        t = totals[(totals.scenario==s)&(totals.area=="65 кварталов")].set_index("case")
        stock,new = t.loc["stock"],t.loc["new"]
        assert np.isclose(y.capex.sum(),stock.capex) and np.isclose(y.increment.sum(),new.capex)
        metrics = {"Воспроизводство фонда":money(stock.capex),"Новые вложения":money(new.capex)}
        if s=="existing":
            metrics.update({"Сальдо фонда":money(stock.net),"NPV фонда":money(stock.npv),
                            "IRR фонда":fmt(stock.irr*100)+" %","ROI фонда":fmt(stock.roi*100)+" %",
                            "Возврат по фонду":fmt(stock.payback)+" года"})
            text = "Условная стоимость повторного строительства на тех же 65 кварталах. Проектных затрат в базе нет. Учтены только продажи жилья."
        else:
            metrics.update({"Сальдо новых":money(new.net),"NPV при 18 %":money(new.npv),
                            "IRR новых":fmt(new.irr*100)+" %","ROI за период":fmt(new.roi*100)+" %",
                            "Простой возврат":fmt(new.payback)+" года"})
            text = (f"Расчёт для {int(new.buildings)} новых зданий по условным ставкам Urbanomy. "
                    "При 18 % нет возврата за 18 лет. Выкуп земли, сети, дороги, налоги и финансирование не учтены.")
        panels[s] = panel(metrics,text)
    return export_map("investment","Вложения и доходность","Воспроизводство, ₽",colors,fields,frames,panels)


def experiments_maps(grids, effects, focus):
    colors = dict(zip(["Ниже −100 млн","−100…−1 млн","В пределах ±1 млн","1…100 млн","От 100 млн"],DIVERGING))
    fields = {**GROUP,"own":"Своя земля, млн ₽","pct":"Свой эффект, %","others":"У соседей, млн ₽",
              "neighbors":"Соседи до 3 км","up":"С ростом","down":"Со снижением"}
    detail = dict(zip(["Ниже −5 %","−5…−0,5 %","В пределах ±0,5 %","0,5…5 %","От 5 %"],DIVERGING))
    detail.update({"Квартал изменения":"#493A77","Вне радиуса":GRAY})
    cards = {**ROW,"distance":"Расстояние, м","before":"Без изменения, млн ₽","after":"С изменением, млн ₽",
             "delta":"Эффект, млн ₽","pct":"Эффект, %"}
    frames, panels, recipients, summaries = {}, {}, {}, {}
    for s,x in grids.items():
        subset = effects[effects.background==s]
        y = x[["row","geometry"]].merge(subset,on="row",validate="1:1")
        y["own"],y["others"],y["pct"] = y.own_rub/1e6,y.neighbors_rub/1e6,y.own_pct
        y["class"] = [bin_label(v,[-100,-1,1,100],colors) for v in y.others]
        frames[s] = y
        text = ("Меняем один квартал в существующем городе на проектной сетке. Цвет показывает суммарный эффект у соседей."
                if s=="existing" else "Из полного проекта поочерёдно убираем изменение одного квартала. Показан вклад его возврата. Складывать опыты нельзя.")
        panels[s] = panel({"Опыты":str(len(y)), "Рост у соседей":str(sum(y.neighbors_rub>.005)),
                           "Снижение":str(sum(y.neighbors_rub<-.005)), "Без изменения":str(sum(y.neighbors_rub.abs()<=.005))},text)
        q = y[y.row==focus].iloc[0]
        z = x.copy()
        z["before"],z["after"] = x.without_focus/1e6,x.with_focus/1e6
        z["distance"],z["delta"],z["pct"] = x.dist,x.impact/1e6,x.impact_pct
        z["class"] = ["Квартал изменения" if row==focus else "Вне радиуса" if d>3000 else
                      bin_label(v,[-5,-.5,.5,5],detail) for row,d,v in zip(z.row,z["distance"],z.pct)]
        recipients[s] = z
        summaries[s] = panel({"Квартал":f"№ {focus}", "Свой эффект":money(q.own_rub,1e6),
            "У соседей":money(q.neighbors_rub,1e6),"Рост / снижение":f"{q.up} / {q.down}"},
            f"{q.group}. "+("Проектные параметры внесены только в выбранный квартал."
                            if s=="existing" else "Показан вклад квартала на фоне остальных изменений проекта.")+
            " Модель учитывает параметры застройки и зон, без прямого признака сервиса.")
    return [export_map("spillover","Влияние на соседей","Вклад у соседей, ₽",colors,fields,frames,panels),
            export_map("focus",f"Отклик на квартал № {focus}","Изменение цены",detail,cards,recipients,summaries)]


def goal_map(grids, review):
    colors = dict(zip(["Менее 1","1–2","2–3","3–4"],SEQUENTIAL[1:]))
    fields = {"group":"Территория","score":"Среднее из 4","skills":"Компетенции","economy":"Экономика",
              "life":"Жизнь и работа","note":"Оценка модели"}
    frames, panels = {}, {}
    for s,x in grids.items():
        y = x.loc[x.group!="Вне перечня",["group","geometry"]].dissolve(by="group").reset_index()
        scores = review["reviews"][s]
        for i,k in enumerate(y.group):
            row = scores[k]
            y.loc[i,["skills","economy","life"]] = list(row["criteria"].values())
            y.loc[i,"score"],y.loc[i,"note"] = row["score"],row["text"]
            y.loc[i,"class"] = bin_label(row["score"],[1,2,3],colors)
        frames[s] = y
        total = scores["65 кварталов"]
        metrics = {k:f"{v} из 4" for k,v in total["criteria"].items()}
        metrics["Общая оценка"] = fmt(total["score"])+" из 4"
        panels[s] = panel(metrics, "Оценка ChatGPT по 65 кварталам. "+total["text"])
    return export_map("goals","Цели развития","Оценка ChatGPT из 4",colors,fields,frames,panels)


def generate(native, grids, totals, review, effects, focus):
    keys = [price_map(native), structure(native), comparison(grids), finance_map(grids,totals),
            *experiments_maps(grids,effects,focus), goal_map(grids,review)]
    path = MAP/"catalog.json"
    catalog = json.loads(path.read_bytes()) if path.exists() else {"maps":[]}
    catalog["maps"].extend(k for k in keys if k not in catalog["maps"])
    save(path,catalog)
    return keys


def read_checked(path):
    assert path.name in {p.name for p in path.parent.iterdir()}
    data = path.read_bytes().decode("utf-8")
    return json.loads(data, parse_constant=lambda v: (_ for _ in ()).throw(ValueError(v)))


def validate(keys, native, grids, totals, effects):
    ids = [json.loads(p.read_bytes()).get("id") for p in (ROOT/"03_MAPS").rglob("config.json")]
    catalog = read_checked(MAP/"catalog.json")["maps"]
    counts = {}
    for key in keys:
        folder = MAP/key
        assert catalog.count(key)==1 and folder.name in {q.name for q in MAP.iterdir()}
        cfg = read_checked(folder/"config.json")
        assert ids.count(cfg["id"])==1
        panel_data = read_checked(folder/"indicators.json")
        layer, = cfg["layers"]
        counts[key] = {}
        for s in STATES:
            assert panel_data[s]["metrics"] and panel_data[s]["text"]
            assert layer["files"][s]==s+"/result.geojson" and s in {p.name for p in folder.iterdir()}
            doc = read_checked(folder/layer["files"][s])
            assert doc["type"]=="FeatureCollection"
            df = gpd.GeoDataFrame.from_features(doc,crs=4326)
            assert df.is_valid.all() and not df.is_empty.any() and df.geom_type.isin(["Polygon","MultiPolygon"]).all()
            a,b,c,d = df.total_bounds
            assert 27<a<c<30 and 58<b<d<61
            assert set(df["class"])<=set(layer["colors"]) and set(layer["fields"])<=set(df)
            n = {"land_value":len(native[s]),"development":len(native[s]),"goals":7,
                 "investment":65,"spillover":65}.get(key,len(grids[s]))
            assert len(df)==n
            counts[key][s]=len(df)
            if key=="land_value":
                assert np.isclose(df.total.sum()*1e6,native[s].land_value.sum())
            if key=="development":
                assert np.isclose(df.foot.sum(),native[s].footprint_area.sum())
            if key=="change":
                assert np.isclose(df.delta.sum()*1e6,grids[s].land_value.sum()-grids["existing"].land_value.sum(),atol=.01)
            if key=="investment":
                t = totals.query('scenario==@s and area=="65 кварталов" and case=="new"').iloc[0]
                assert np.isclose(df.amount.sum()*1e6,t.capex)
                assert np.isclose(df.discounted.sum()*1e6,t.npv)
            if key=="focus":
                source = df.loc[df["class"]=="Квартал изменения","row"].item()
                exp = effects.query("background==@s and row==@source").iloc[0]
                assert np.isclose(df.delta.sum()*1e6,exp.total_rub)
    return counts
