"""Экспорт карт в неизменённый интерфейс общего дашборда."""
from pathlib import Path

import pandas as pd

from prepare_scenarios import ROOT, OUT, STATES, KEY_TYPES, read_json, save_json

MAPS = ROOT / "03_MAPS/libraries/IduEdu"
COLORS = {
    "До 50 %": "#BB664C",
    "50–<70 %": "#E2A36F",
    "70–<85 %": "#E1D2A0",
    "85–<95 %": "#80B4A3",
    "95–100 %": "#3A817B",
    "Нет данных": "#FFFFFF",
}
FIELDS = {
    "block_id": "Квартал № (с 0)",
    "source_fid": "Исходный FID",
    "population": "Жителей",
    "share_15min_pct": "Жители в 15 мин, %",
    "population_15min": "Жители в 15 мин, чел.",
    "mean_nearest_min": "До ближайшего, среднее, мин",
    "mean_count_15min": "Объектов за 15 мин, среднее",
    "reachable_share_pct": "Достижим хотя бы один объект, %",
    "point_nearest_min": "От внутренней точки квартала, мин",
    "point_count_15min": "От внутренней точки, объектов за 15 мин",
}


def klass(share):
    if share is None or pd.isna(share):
        return "Нет данных"
    assert 0 <= share <= 100, share
    return list(COLORS)[sum(share >= t for t in (50, 70, 85, 95))]


def value(x, digits=2):
    if pd.isna(x):
        return None
    return round(float(x), digits)


def fmt(x, digits=1):
    if pd.isna(x):
        return "нет данных"
    return f"{x:,.{digits}f}".replace(",", " ").replace(".", ",")


def label_pct(x):
    return fmt(x, 1) + " %" if pd.notna(x) else "нет данных"


def indicator(row):
    return {"Всего объектов": fmt(row.services, 0),
            "Доля жителей в пределах 15 мин": label_pct(row.share_15min_pct),
            "Жители в пределах 15 мин": fmt(row.population_15min, 0) + " чел." if pd.notna(row.population_15min) else "нет данных",
            "Среднее время до ближайшего объекта": fmt(row.mean_nearest_min) + " мин" if pd.notna(row.mean_nearest_min) else "нет данных",
            "В среднем объектов в пределах 15 мин": fmt(row.mean_count_15min)}


def wgs84_geometries(blocks):
    """Топология может измениться при проекции отдельных вершин UTM → WGS84.
    Сохраняем все площадные компоненты; вырожденные линии не являются площадью.
    """
    from shapely import make_valid
    from shapely.geometry import MultiPolygon

    def polygons(g):
        if g.geom_type == "Polygon":
            yield g
        elif hasattr(g, "geoms"):
            for part in g.geoms:
                yield from polygons(part)

    result, audit = [], []
    for j, g in enumerate(blocks.to_crs(4326).geometry):
        if not g.is_valid:
            original = g
            g = MultiPolygon(list(polygons(make_valid(g))))
            assert g.is_valid and not g.is_empty
            relative_change = abs(g.area-original.area)/original.area
            assert relative_change < 0.0001, (j, relative_change)
            audit.append({"block_id": j, "relative_area_change_wgs84": relative_change})
        result.append(g)
    return result, audit


def export(prepared, quarters, cities):
    from shapely.geometry import mapping
    catalog_path = MAPS/"catalog.json"
    catalog = read_json(catalog_path)
    order = list(catalog["maps"])
    geoms, repairs = {}, {}
    for state in STATES:
        geoms[state], repairs[state] = wgs84_geometries(prepared[state][0])
    save_json(OUT/"map_geometry_audit.json", repairs)
    for key, label in KEY_TYPES.items():
        name = f"walk_{key}"
        folder = MAPS/name
        config = {
            "id": f"iduedu_{name}",
            "title": f"{label} · 15 минут пешком",
            "layers": [{
                "id": f"iduedu_{name}_layer", "title": "Доля жителей в 15 мин пешком",
                "files": {s: f"{s}/result.geojson" for s in STATES},
                "field": "class", "colors": COLORS, "fields": FIELDS,
            }],
        }
        # Сохраняем группы пиктограмм и привязки файлов обеих сторон при пересчёте.
        path = folder / "config.json"
        if path.exists():
            config["layers"].extend(layer for layer in read_json(path)["layers"]
                                    if layer.get("serviceSymbols"))
        save_json(path, config)
        summary = {}
        for state in STATES:
            row = cities[state].loc[cities[state].key == key].iloc[0]
            block = quarters[state].loc[quarters[state].key == key].set_index("block_id")
            geom = geoms[state]
            features = []
            for j, g in enumerate(geom):
                r = block.loc[j]
                prop = {"block_id": j, "source_fid": int(r.source_fid),
                        "population": int(r.population), "class": klass(r.share_15min_pct)}
                for field in ("population_15min", "point_count_15min"):
                    prop[field] = int(r[field]) if pd.notna(r[field]) else None
                for field in ("share_15min_pct", "mean_nearest_min", "mean_count_15min",
                              "reachable_share_pct", "point_nearest_min"):
                    prop[field] = value(r[field], 4 if field == "share_15min_pct" else 2)
                features.append({"type": "Feature", "properties": prop, "geometry": mapping(g)})
            save_json(folder/state/"result.geojson", {"type": "FeatureCollection", "features": features})
            note = (f"{fmt(row.population_15min, 0)} из {fmt(row.population, 0)} жителей достигают хотя бы одного "
                    f"объекта этой категории за 15 минут пешком ({label_pct(row.share_15min_pct)}). "
                    "Расчёт по дорожной сети сценария, 5 км/ч; среднее время — только для достижимых жителей. "
                    "Кварталы без жителей не окрашиваются по доле доступности.")
            if key == "park":
                note += (" Цвет показывает долю жителей всего квартала. Время считается от домов "
                         "до внутренней точки парка по сети с учётом подходов. Входы в парк не моделируются.")
            summary[state] = {"metrics": indicator(row), "text": note}
        a = cities["existing"].loc[cities["existing"].key == key].iloc[0]
        b = cities["masterplan"].loc[cities["masterplan"].key == key].iloc[0]
        delta = b.share_15min_pct - a.share_15min_pct
        delta_text = (f"Доля выросла на {fmt(delta)} п.п." if delta > 0 else
                      f"Доля снизилась на {fmt(-delta)} п.п." if delta < 0 else
                      "Доля не изменилась.")
        summary["masterplan"]["text"] += " " + delta_text
        target = folder / "indicators.json"
        previous = read_json(target) if target.exists() else {}
        for state, note in previous.items():
            if state in summary and note.get("metrics") == summary[state]["metrics"] and note.get("text"):
                summary[state]["text"] = note["text"]
        save_json(target, summary)
        if name not in order:
            order.append(name)
    catalog["maps"] = order
    save_json(catalog_path, catalog)
