"""Проверка расчётных таблиц, классов, геометрий и подключения схем."""
import json
import argparse
import base64
import gzip
import math
import re

import numpy as np
import pandas as pd
from shapely.geometry import shape

from prepare_scenarios import ROOT, OUT, STATES, GROUPS, KEY_TYPES, MAP_TYPES, load_layer
from maps import MAPS, COLORS, klass, wgs84_geometries


def strict(path):
    def bad(token):
        raise ValueError(f"{path}: недопустимое значение {token}")
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), path
    return json.loads(raw, parse_constant=bad)


def validate():
    catalog = strict(MAPS/"catalog.json")["maps"]
    expected = [f"walk_{key}" for key in MAP_TYPES]
    assert len(catalog) == len(set(catalog)) and all(key in catalog for key in expected)
    # ID самих схем уникальны в проекте (общие исходные слои Proposal могут повторяться).
    all_ids = [strict(p)["id"] for p in (ROOT/"03_MAPS").rglob("config.json")]
    assert len(all_ids) == len(set(all_ids))
    model_layer_ids = set()
    for path in MAPS.rglob("*.json"):
        strict(path)
    for state, n_blocks, total_pop, total_services in (("existing", 128, 9635, 275), ("masterplan", 192, 17296, 497)):
        city = pd.read_csv(OUT/state/"city_metrics.csv").set_index("key")
        quarters = pd.read_csv(OUT/state/"block_metrics.csv")
        assert len(city) == len(GROUPS)+len(KEY_TYPES)
        assert len(quarters) == len(city)*n_blocks
        assert city.loc[list(GROUPS), "services"].sum() == total_services
        assert city.loc["nature", "services"] == 0 and pd.isna(city.loc["nature", "share_15min_pct"])
        source, _ = load_layer(ROOT/"01_SOURCE_DATA"/state/"base/blocks.geojson")
        shapes, repairs = wgs84_geometries(source)
        raw_shapes = source.to_crs(4326).geometry
        # Допуск для аудита: на другой платформе/версии GEOS численно вырожденный
        # контур может дать относительное изменение площади порядка 1e-16.
        significant = lambda rows: {r["block_id"]: r["relative_area_change_wgs84"]
                                    for r in rows if r["relative_area_change_wgs84"] > 1e-12}
        actual_audit = significant(repairs)
        stored_audit = significant(strict(OUT/"map_geometry_audit.json")[state])
        assert actual_audit.keys() == stored_audit.keys(), (state, actual_audit, stored_audit)
        for block_id, change in stored_audit.items():
            assert math.isclose(actual_audit[block_id], change, rel_tol=1e-4, abs_tol=1e-12), (state, block_id)
        for key in city.index:
            rows = quarters.loc[quarters.key == key]
            assert rows.population.sum() == total_pop
            assert rows.loc[rows.population == 0, "share_15min_pct"].isna().all()
            assert np.allclose(rows.loc[rows.population > 0, "population"].sum(), total_pop)
            if city.loc[key, "services"] > 0:
                for t in (5,10,15,20,30):
                    assert rows[f"population_{t}min"].sum() == city.loc[key, f"population_{t}min"]
                    assert np.isclose(city.loc[key,f"share_{t}min_pct"], 100*rows[f"population_{t}min"].sum()/total_pop)
                assert np.all(np.diff(city.loc[key,[f"share_{t}min_pct" for t in (5,10,15,20,30)]].to_numpy(dtype=float)) >= -1e-8)
        for key in MAP_TYPES:
            folder = MAPS/f"walk_{key}"
            config = strict(folder/"config.json")
            layer = config["layers"][0]
            assert config["id"].startswith("iduedu_") and layer["id"].startswith("iduedu_")
            if state == "existing":
                assert layer["id"] not in model_layer_ids
                model_layer_ids.add(layer["id"])
            assert layer["field"] == "class" and layer["colors"] == COLORS
            symbols = [x for x in config["layers"] if x.get("serviceSymbols")]
            assert symbols, (key, "Нет подписей сервисов")
            points = [f for layer_spec in symbols
                      for f in strict(folder/layer_spec["files"][state])["features"]]
            assert len(points) == city.loc[key, "services"], (state, key, len(points))
            assert all(f["geometry"]["type"]=="Point" and f["properties"]["service_type"]
                       for f in points)
            if key == "park":
                # Обе спорные территории должны иметь маршруты. Долю считаем от зданий.
                rows = quarters.loc[quarters.key == key].set_index("block_id")
                assert rows.loc[[39,77], "reachable_share_pct"].eq(100).all()
                homes = pd.read_csv(OUT/state/"building_metrics.csv")
                homes = homes.loc[homes.key == key]
                for block_id in (39, 77):
                    group = homes.loc[homes.block_id == block_id]
                    assert group.nearest_min.notna().all()
                    assert group.loc[group.nearest_min <= 15, "population"].sum() == rows.at[block_id, "population_15min"]
            result = strict(folder/layer["files"][state])
            assert result["type"] == "FeatureCollection" and len(result["features"]) == n_blocks
            ref = quarters.loc[quarters.key == key].set_index("block_id")
            for j, feature in enumerate(result["features"]):
                props = feature["properties"]
                g = shape(feature["geometry"])
                row = ref.loc[j]
                assert props["block_id"] == j and props["population"] == row.population
                assert g.is_valid and not g.is_empty and g.geom_type == "MultiPolygon"
                # В зависимости от версии GEOS контур может быть исправлен
                # make_valid либо остаться в исходных координатах WGS84;
                # у вырожденных контуров вершины исправленной геометрии могут
                # различаться при нулевой разности площадей.
                same = g.equals_exact(shapes[j], 1e-9) or g.equals_exact(raw_shapes.iloc[j], 1e-9)
                if not same and g.is_valid and shapes[j].is_valid:
                    same = g.symmetric_difference(shapes[j]).area <= 1e-6 * max(g.area, shapes[j].area)
                assert same, (state, key, j)
                assert props["class"] in COLORS and props["class"] == klass(row.share_15min_pct)
                if pd.isna(row.share_15min_pct):
                    assert props["share_15min_pct"] is None
                else:
                    assert abs(props["share_15min_pct"]-row.share_15min_pct) <= 0.000051
                assert 27 < g.bounds[0] < g.bounds[2] < 30 and 58 < g.bounds[1] < g.bounds[3] < 61
            ind = strict(folder/"indicators.json")[state]
            assert 3 <= len(ind["metrics"]) <= 5 and ind["text"]
        mats = np.load(OUT/state/"walk_od.npz", allow_pickle=False)
        assert mats["building_time_min"].shape == (len(mats["building_ids"]), total_services)
        assert mats["block_time_min"].shape == (n_blocks, total_services)
        assert not np.isnan(mats["building_time_min"]).any()
        assert (mats["building_time_min"] >= 0).all()
        services = pd.read_csv(OUT/state/"service_snap.csv")
        homes = pd.read_csv(OUT/state/"building_snap.csv")
        assert np.array_equal(mats["service_ids"], services.service_id)
        assert np.array_equal(mats["building_ids"], homes.building_id)
        times = mats["building_time_min"]
        reach = [(times[:, services.service_type == kind] <= 15).any(axis=1)
                 for kind in ("hospital", "polyclinic")]
        assert homes.population[reach[0] | reach[1]].sum() == city.at["medical", "population_15min"]
        assert len(set(mats["service_ids"])) == total_services
        assert len(set(mats["building_ids"])) == len(mats["building_ids"])
    print("Проверено: 8 схем, 16 слоёв кварталов, 128/192 полных квартала на каждой карте; классы, OD и сводки согласованы.")


def validate_snapshot():
    page = (ROOT/"index.html").read_text(encoding="utf-8")
    match = re.search(r'id="offline">([^<]+)', page)
    assert match, "Отсутствует автономный снимок"
    data = json.loads(gzip.decompress(base64.b64decode(match.group(1))))
    paths = [ROOT/"04_DASHBOARD/config/dashboard.json"]
    paths += sorted((ROOT/"01_SOURCE_DATA").rglob("*.geojson"))
    paths += sorted(p for p in (ROOT/"03_MAPS").rglob("*") if p.suffix in (".json", ".geojson") and not p.name.startswith("."))
    expected = {p.relative_to(ROOT).as_posix(): strict(p) for p in paths}
    assert data == expected, "Снимок не соответствует файлам"
    print(f"Автономный снимок: {len(data)} файлов, полное совпадение с диском.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    validate()
    if args.offline:
        validate_snapshot()
