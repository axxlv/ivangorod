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
GROUP = {"row": "Квартал", "proposal": "Проектное предложение"}


def proposal_labels(grid):
    """Связь расчётных кварталов с десятью предложениями на сводной схеме."""
    path = ROOT / "03_MAPS/master_plan/projects.geojson"
    projects = gpd.GeoDataFrame.from_features(json.loads(path.read_bytes()), crs=4326).to_crs(grid.crs)
    assert projects.code.is_unique and len(projects) == 10
    # Для пяти неразделённых групп сохранена исходная привязка rows_v12.
    # Эскизный контур набережной или Парусинки может занимать лишь часть квартала.
    split = {"Северный район": ["01", "02"], "Южный район и кампус": ["08", "09", "10"]}
    labels = {}
    for block in grid.loc[grid.group != "Вне перечня"].itertuples():
        if block.group in split:
            choices = projects[projects.code.isin(split[block.group])]
            match = choices[choices.intersection(block.geometry).area > .999 * block.geometry.area]
        else:
            match = projects[projects.name == block.group]
        assert len(match) == 1, (block.row, block.group)
        item = match.iloc[0]
        labels[block.row] = f"№ {item.code} · {item['name']}"
    assert len(labels) == 65 and len(set(labels.values())) == 10
    return labels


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
    target = folder / "indicators.json"
    previous = json.loads(target.read_bytes()) if key == "development" and target.exists() else {}
    for state, note in previous.items():
        if state in panels and note.get("metrics") == panels[state]["metrics"] and note.get("text"):
            panels[state]["text"] = note["text"]
    save(target, panels)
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
              "use":"Основная зона", "nearby":"Другие кварталы в пределах 3 км", "services":"Сервисы в квартале"}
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
            (f"Модель оценивает землю в границах {len(x)} кварталов в {money(total)}. "
             "Она учитывает застройку и зонирование каждого квартала и других кварталов в радиусе до 3 км. "
             "Оценка не проверена по местным сделкам." if s=="existing" else
             f"Проектная оценка для {len(x)} кварталов составляет {money(total)}. Границы изменились. "
             "Для сравнения в одинаковых границах откройте схему «Изменение стоимости земли · весь город»."))
    return export_map("land_value", "Стоимость земли · весь город", "Прогноз, ₽/м²", colors, fields, frames, panels)


def structure(native):
    colors = dict(zip(["Нет зданий","До 2 этажей","2–3 этажа","3–5 этажей","От 5 этажей"],
                      [GRAY,*SEQUENTIAL[1:]]))
    fields = {**ROW,"buildings":"Здания","mean":"Средняя этажность","maximum":"Максимум этажей",
              "foot":"Площадь застройки, м²","gfa":"Площадь этажей, м²","home":"Доля жилья, %",
              "uses":"Зоны по площади земли","around":"Сервисы в других кварталах до 500 м между центрами"}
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
    return export_map("development","Застройка и зоны · весь город","Средняя этажность",colors,fields,frames,panels)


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
            (f"Стоимость земли в существующем городе рассчитана по общей сетке из {len(x)} кварталов. "
             "Эта оценка принята за базу. На левой карте изменение равно нулю."
             if s=="existing" else f"В границах всего города оценка земли выросла с {money(base.sum())} до {money(total)}. "
             f"Прирост на {money(total-base.sum())}, или {fmt(100*(total/base.sum()-1))} %, отражает все изменения "
             "мастер-плана. Это модельная оценка стоимости земли."))
    return export_map("change","Изменение стоимости земли · весь город","К базе на общей сетке",colors,fields,frames,panels)


def finance_map(grids, totals):
    colors = dict(zip(["Нет зданий","До 100 млн","100–300 млн","300–600 млн","От 600 млн"],
                      [GRAY,*SEQUENTIAL[1:]]))
    fields = {**GROUP,"stock":"Стоимость воспроизводства, млн ₽","added":"Новые здания","amount":"Вложения в новые здания, млн ₽",
              "balance":"Сальдо по новым зданиям, млн ₽","discounted":"NPV новых зданий, млн ₽","profit":"ROI новых зданий, %",
              "rate":"IRR новых зданий, %","years":"Срок окупаемости новых зданий, лет"}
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
        metrics = {"Проектных предложений":str(y.proposal.nunique()),"Кварталов в расчёте":str(len(y)),
                   "Стоимость воспроизводства зданий":money(stock.capex),"Новые вложения":money(new.capex)}
        if s=="existing":
            metrics.update({"Сальдо фонда":money(stock.net),"NPV фонда":money(stock.npv),
                            "IRR фонда":fmt(stock.irr*100)+" %","ROI фонда":fmt(stock.roi*100)+" %",
                            "Простой срок окупаемости":fmt(stock.payback)+" года"})
            text = ("Цвет показывает стоимость воспроизводства существующих зданий в 65 кварталах, которые "
                    "затрагивают 10 проектных предложений. Показатели доходности рассчитаны для условного "
                    "восстановления этих зданий. Новое строительство в этом сценарии не предусмотрено.")
        else:
            metrics.update({"Сальдо по новым зданиям":money(new.net),"NPV при 18 %":money(new.npv),
                            "IRR новых зданий":fmt(new.irr*100)+" %","ROI за период":fmt(new.roi*100)+" %",
                            "Простой срок окупаемости":fmt(new.payback)+" года"})
            text = (f"Для {int(new.buildings)} новых зданий расчётное сальдо за 18 лет составляет {money(new.net)}. "
                    f"Простой срок окупаемости — {fmt(new.payback)} года. При дисконтировании по ставке 18 % "
                    f"чистая приведённая стоимость (NPV) составляет {money(new.npv)}. "
                    "Модель учитывает выручку от жилья. Земля, сети, дороги, налоги и финансирование в затраты не входят. "
                    "Цвет показывает стоимость воспроизводства всех зданий в квартале.")
        panels[s] = panel(metrics,text)
    return export_map("investment","Вложения и доходность · проектные предложения","Стоимость воспроизводства зданий, ₽",colors,fields,frames,panels)


def experiments_maps(grids, effects):
    colors = dict(zip(["Ниже −100 млн","−100…−1 млн","В пределах ±1 млн","1…100 млн","От 100 млн"],DIVERGING))
    fields = {**GROUP,"own":"Изменение в самом квартале, млн ₽","pct":"Изменение в самом квартале, %","others":"В других кварталах до 3 км, млн ₽",
              "neighbors":"Другие кварталы в пределах 3 км","up":"С ростом","down":"Со снижением"}
    detail = dict(zip(["До −10 %","−10…−2 %","−2…+2 %","+2…+10 %","От +10 %"],DIVERGING))
    source_label = "Кварталы проектных предложений"
    detail[source_label] = "#ABA3C1"
    cards = {**GROUP,"before":"Без предложений, млн ₽","after":"С предложениями, млн ₽",
             "delta":"Изменение, млн ₽","pct":"Изменение, %"}
    frames, panels, recipients, summaries = {}, {}, {}, {}
    for s,x in grids.items():
        subset = effects[effects.background==s]
        y = x[["row","proposal","geometry"]].merge(subset,on="row",validate="1:1")
        y["own"],y["others"],y["pct"] = y.own_rub/1e6,y.neighbors_rub/1e6,y.own_pct
        y["class"] = [bin_label(v,[-100,-1,1,100],colors) for v in y.others]
        frames[s] = y
        scenario = ("Каждый квартал оценивается отдельно. Модель меняет его параметры, сохраняя исходную застройку и зонирование остальных кварталов."
                    if s=="existing" else "Для каждого квартала модель сравнивает мастер-план с вариантом, где только этот квартал сохраняет исходные параметры.")
        panels[s] = panel({"Проектных предложений":str(y.proposal.nunique()), "Кварталов в расчёте":str(len(y)),
                           "С ростом стоимости земли в радиусе 3 км":str(sum(y.neighbors_rub>.005)),
                           "Со снижением":str(sum(y.neighbors_rub<-.005)),
                           "Без изменения":str(sum(y.neighbors_rub.abs()<=.005))},
                           f"В {sum(y.neighbors_rub>.005)} из {len(y)} случаев изменения повышают суммарную оценку земли "
                           f"в других кварталах в радиусе 3 км. {scenario} Расстояния измерены между центрами кварталов. "
                           "Зоны пересекаются, поэтому эффекты нельзя складывать.")
        z = x[["row","proposal","geometry"]].copy()
        source = x.row.isin(subset.row)
        z["before"],z["after"] = x.without_project/1e6,x.with_project/1e6
        z["delta"],z["pct"] = x.impact/1e6,x.impact_pct
        z["class"] = [source_label if src else bin_label(v,[-10,-2,2,10],detail)
                      for src,v in zip(source,z.pct)]
        recipients[s] = z
        changes = x.loc[~source,"impact"]
        before = x.loc[~source,"without_project"].sum()
        change = changes.sum()
        direction = "выше" if change >= 0 else "ниже"
        scenario = ("В остальных кварталах для сравнения приняты существующая застройка и зонирование."
                    if s=="existing" else "В остальных кварталах для сравнения приняты застройка и зонирование по мастер-плану.")
        summaries[s] = panel({"Проектных предложений":str(y.proposal.nunique()),
            "Кварталов с предложениями":str(source.sum()), "Остальных кварталов города":str(len(changes)),
            "Без предложений":money(before),"С предложениями":money(before+change),
            "Изменение стоимости земли":money(change), "Изменение, %":fmt(100*change/before)+" %"},
            f"Вместе 10 проектных предложений меняют оценку земли в остальных {len(changes)} кварталах города. "
            f"С предложениями она {direction} на {money(abs(change))} ({fmt(abs(100*change/before))} %). "
            f"Сиреневым выделены {source.sum()} кварталов с проектными предложениями. {scenario}")
    return [export_map("spillover","Влияние на стоимость земли · проектные предложения по кварталам",
                       "Изменение стоимости в радиусе 3 км, ₽",colors,fields,frames,panels),
            export_map("focus","Влияние на стоимость земли · все проектные предложения вместе",
                       "Изменение стоимости в остальной части города",detail,cards,recipients,summaries)]


def goal_map(grids, review):
    colors = dict(zip(["Менее 1","1–2","2–3","3–4"],SEQUENTIAL[1:]))
    fields = {"proposal":"Проектное предложение","scope":"Оценка","score":"Средний балл по трём критериям","skills":"Компетенции","economy":"Экономика",
              "life":"Жизнь и работа","note":"Обоснование оценки"}
    frames, panels = {}, {}
    for s,x in grids.items():
        y = x.loc[x.proposal.notna(),["proposal","group","geometry"]].dissolve(by="proposal").reset_index()
        codes = y.proposal.str.split(" · ",regex=False).str[0]
        scope = codes.groupby(y.group).transform(", ".join)
        y["scope"] = ("Общая для " + scope).where(y.group.duplicated(keep=False), "Отдельная")
        scores = review["reviews"][s]
        for i,k in enumerate(y.group):
            row = scores[k]
            y.loc[i,["skills","economy","life"]] = list(row["criteria"].values())
            y.loc[i,"score"],y.loc[i,"note"] = row["score"],row["text"]
            y.loc[i,"class"] = bin_label(row["score"],[1,2,3],colors)
        frames[s] = y
        total = scores["65 кварталов"]
        metrics = {"Проектных предложений":str(len(y)), **{k:f"{v} из 4" for k,v in total["criteria"].items()}}
        metrics["Общая оценка"] = fmt(total["score"])+" из 4"
        text = ("На территориях 10 проектных предложений общая оценка существующего положения составляет "
                "2 балла из 4. Площадки профессионального образования сосредоточены в Парусинке."
                if s=="existing" else "Общая оценка для всех 10 проектных предложений повышается с 2 до 3 баллов из 4. "
                "В мастер-плане предусмотрены кампус и учебная площадка в индустриальном парке.")
        panels[s] = panel(metrics, text+" Предложения № 01 и 02 получили общий балл, как и № 08, 09 и 10. "
                          "Итог по всем предложениям оценён отдельно. На карте показаны границы расчётных кварталов.")
    return export_map("goals","Цели развития · проектные предложения","Оценка ChatGPT по шкале от 0 до 4",colors,fields,frames,panels)


def generate(native, grids, totals, review, effects):
    labels = proposal_labels(grids["masterplan"])
    grids = {s: x.assign(proposal=x.row.map(labels)) for s,x in grids.items()}
    keys = [price_map(native), structure(native), comparison(grids), finance_map(grids,totals),
            *experiments_maps(grids,effects), goal_map(grids,review)]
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
            n = {"land_value":len(native[s]),"development":len(native[s]),"goals":10,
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
            if key in {"investment","spillover","focus","change","goals"}:
                assert df.proposal.nunique()==10
                assert df.proposal.notna().sum()==(10 if key=="goals" else 65)
            if key=="focus":
                sources = effects.loc[effects.background==s, "row"]
                marked = df["class"]=="Кварталы проектных предложений"
                assert set(df.loc[marked,"row"])==set(sources)
                assert df.loc[marked,["before","after","delta","pct"]].isna().all().all()
                r = df.loc[~marked].set_index("row")
                assert len(r)==len(grids[s])-len(sources)
                np.testing.assert_allclose(r.delta,r.after-r.before,atol=1e-8)
                np.testing.assert_allclose(r.pct,100*r.delta/r.before,atol=1e-8)
                fixed = r.before if s=="existing" else r.after
                np.testing.assert_allclose(fixed*1e6,grids[s].set_index("row").loc[r.index,"land_value"])
    return counts
