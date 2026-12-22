"""Подготовка сценариев из 01_SOURCE_DATA, без сетевых запросов."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import CRS, Transformer
from shapely.geometry import shape
from shapely.ops import transform

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "results"
STATES = ("existing", "masterplan")
CRS_METRIC = 32635
SOURCE_SNAPSHOT = "3bb6640e09c50a605564185de78bbcd9fd09f16e"

# Классификация из src/prepare_scenarios.py старого репозитория IduEdu (7650986).
GROUPS = {
    "education": ("Образование", "school kindergarten college university extra_education"),
    "healthcare": ("Здравоохранение", "hospital polyclinic women_clinic dentist pharmacy rehabilitation emergency"),
    "social_sphere": ("Социальная сфера", "orphanage social_facility"),
    "culture": ("Культура", "library museum theatre cinema religion historic"),
    "recreation": ("Рекреация", "park beach embankment pitch playground stadium swimming_pool sport_centre"),
    "retail": ("Торговля", "convenience supermarket mall marketplace market clothes electronic household houseware bakery"),
    "food": ("Общепит", "cafe restaurant bar"),
    "tourism": ("Туризм", "hotel hostel guest_house"),
    "household_services": ("Услуги", "bank lawyer notary beauty hairdresser post_office community_centre mfz veterinary"),
    "transport": ("Транспорт", "bus_stop bus_station train_station train_building parking fuel pier"),
    "infrastructure": ("Инфраструктура", "substation water_works wastewater_plant boilerhouse pumping_station cell_tower engineering hydroelectric_pp"),
    "industry": ("Промышленность", "chemical food_industry light_industry"),
    "nature": ("Природа", "forest farmland"),
    "special": ("Специальное", "cemetery police fire_station outpost recruitment"),
    "other": ("Прочее", "construction"),
}
TYPE_GROUP = {t: group for group, (_, types) in GROUPS.items() for t in types.split()}
KEY_TYPES = {
    "school": "Школы",
    "kindergarten": "Детские сады",
    "medical": "Поликлиники и больницы",
    "polyclinic": "Поликлиники",
    "hospital": "Больницы",
    "pharmacy": "Аптеки",
    "supermarket": "Супермаркеты",
    "park": "Парки",
    "bus_stop": "Остановки",
    "any_service": "Любой городской сервис",
}


# Раздельные строки сохраняются для проверки расчёта, на карте показан общий охват.
MEDICAL_TYPES = ("polyclinic", "hospital")
MAP_TYPES = {key: title for key, title in KEY_TYPES.items() if key not in MEDICAL_TYPES}


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    pretty = path.suffix != ".geojson"
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2 if pretty else None,
                               separators=None if pretty else (",", ":")) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_bytes())


def load_layer(path):
    """Читаем исходные записи в исходном порядке; FID не становится индексом."""
    doc = read_json(path)
    name = doc.get("crs", {}).get("properties", {}).get("name")
    # Только change_boundaries не имеет CRS; это слой WGS84 и не участвует в расчёте.
    source_crs = CRS.from_user_input(name or "EPSG:4326")
    project = Transformer.from_crs(source_crs, CRS_METRIC, always_xy=True).transform
    features = doc["features"]
    geoms = [shape(f["geometry"]) if f["geometry"] else None for f in features]
    invalid = sum(g is not None and not g.is_valid for g in geoms)
    empty = sum(g is None or g.is_empty for g in geoms)
    if invalid or empty:
        raise ValueError(f"{path.relative_to(ROOT)}: invalid={invalid}; empty={empty}")
    geometries = geoms if source_crs.to_epsg() == CRS_METRIC else [transform(project, g) for g in geoms]
    frame = gpd.GeoDataFrame([f["properties"] for f in features],
                             geometry=gpd.GeoSeries(geometries, crs=CRS_METRIC))
    audit = {
        "path": path.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "features": len(features), "source_crs": name, "effective_crs": source_crs.to_string(),
        "invalid_geometries": invalid, "empty_geometries": empty,
        "geometry_types": dict(Counter(g.geom_type for g in geoms)),
        "missing_properties": {col: int(frame[col].isna().sum()) for col in frame.columns if col != "geometry"},
    }
    return frame, audit


def point(g):
    return g.geoms[0] if g.geom_type == "MultiPoint" else g.representative_point()


def covering_block(p, geometries):
    return next((i for i, g in enumerate(geometries) if g.covers(p)), None)


def prepare(state):
    source = ROOT / "01_SOURCE_DATA" / state
    layers, audits = {}, []
    for path in sorted(source.rglob("*.geojson")):
        layer, audit = load_layer(path)
        layers[path.relative_to(source).as_posix()] = layer
        audits.append(audit)
    blocks = layers["base/blocks.geojson"].copy()
    blocks.insert(0, "block_id", np.arange(len(blocks)))
    blocks["source_fid"] = blocks["FID"]
    blocks["area_m2"] = blocks.area
    geometries = blocks.geometry.tolist()
    buildings = layers["base/building.geojson"].copy()
    buildings["building_id"] = [f"{state}:building:{i+1:04d}" for i in range(len(buildings))]
    buildings["population"] = pd.to_numeric(buildings["population"], errors="raise")
    if buildings.population.isna().any() or (buildings.population < 0).any():
        raise ValueError("Некорректное население")
    buildings.geometry = buildings.geometry.map(point)
    assigned = []
    fallback = []
    for i, p in enumerate(buildings.geometry):
        block_id = covering_block(p, geometries)
        if block_id is None:
            # Как в старом расчёте: только здания, максимум 500 м.
            distances = [float(g.distance(p)) for g in geometries]
            nearest = int(np.argmin(distances))
            if distances[nearest] <= 500:
                block_id = nearest
            fallback.append({"building_id": buildings.iloc[i].building_id, "block_id": block_id,
                             "distance_m": distances[nearest]})
        assigned.append(block_id)
    buildings["block_id"] = pd.array(assigned, dtype="Int64")
    homes = buildings.loc[(buildings.Is_living == 1) & (buildings.population > 0)].copy().reset_index(drop=True)
    duplicate_recruitment = (read_json(source/"services/mfz.geojson")["features"] ==
                             read_json(source/"services/recruitment.geojson")["features"])
    rows = []
    for key, layer in layers.items():
        if not key.startswith("services/"):
            continue
        service_type = Path(key).stem
        if service_type in {"forest", "farmland"} or (service_type == "recruitment" and duplicate_recruitment):
            continue
        if service_type not in TYPE_GROUP:
            raise ValueError(f"Неизвестный тип сервиса: {service_type}")
        for i, (_, row) in enumerate(layer.iterrows()):
            p = point(row.geometry)
            rows.append({"service_id": f"{state}:{service_type}:{i+1:04d}",
                         "source_service_id": row.get("service_id"),
                         "service_type": service_type, "service_group": TYPE_GROUP[service_type],
                         "name": next((str(row[k]) for k in ("service_name", "srevice_name", "name")
                                       if k in row and pd.notna(row[k])), service_type),
                         "capacity": row.get("capacity"), "block_id": covering_block(p, geometries),
                         "geometry": p})
    services = gpd.GeoDataFrame(rows, geometry="geometry", crs=CRS_METRIC)
    services["block_id"] = services["block_id"].astype("Int64")
    # Фиксируем контрольные числа, ожидаемые для приложенного снимка.
    expected = {"existing": (128, 1077, 485, 9635, 275, 274),
                "masterplan": (192, 1293, 619, 17296, 497, 496)}[state]
    actual = (len(blocks), len(buildings), len(homes), int(homes.population.sum()), len(services),
              int(services.block_id.notna().sum()))
    assert actual == expected, (state, actual, expected)
    assert homes.block_id.notna().all()
    capacities = {}
    for typ in ("school", "kindergarten"):
        values = pd.to_numeric(services.loc[services.service_type == typ, "capacity"], errors="coerce")
        capacities[typ] = {"total_places": int(values.sum()), "missing_capacity": int(values.isna().sum())}
    audit = {"state": state, "source_snapshot": SOURCE_SNAPSHOT, "metric_crs": CRS_METRIC,
             "layers": audits, "blocks": len(blocks), "buildings": len(buildings),
             "residential_buildings": len(homes), "population": int(homes.population.sum()),
             "population_boundary": int(layers["base/boundary.geojson"].iloc[0].population),
             "duplicate_block_fid_rows": int(blocks.source_fid.duplicated(keep=False).sum()),
             "building_fallback": fallback, "building_unassigned": int(buildings.block_id.isna().sum()),
             "services": len(services), "services_in_blocks": int(services.block_id.notna().sum()),
             "services_outside_blocks": int(services.block_id.isna().sum()),
             "duplicate_source_service_id_rows": int(services.source_service_id.dropna().duplicated(keep=False).sum()),
             "service_types": int(services.service_type.nunique()), "excluded_layers": ["forest", "farmland"],
             "duplicate_recruitment_removed": duplicate_recruitment,
             "raw_service_features": sum(a["features"] for a in audits if "/services/" in a["path"]),
             "service_counts_by_type": dict(Counter(services.service_type)),
             "service_counts_by_group": {key: int((services.service_group == key).sum()) for key in GROUPS},
             "capacities": capacities}
    return blocks, homes, services, layers["base/roads.geojson"], audit


def crosswalk(base, plan):
    """Все положительные пересечения, а не только одно совпадение FID."""
    left = base[["block_id", "area_m2", "geometry"]].rename(columns={"block_id":"existing_block_id","area_m2":"existing_area_m2"})
    right = plan[["block_id", "area_m2", "geometry"]].rename(columns={"block_id":"masterplan_block_id","area_m2":"masterplan_area_m2"})
    pairs = gpd.overlay(left, right, how="intersection", keep_geom_type=True)
    pairs["overlap_m2"] = pairs.area
    pairs = pairs.loc[pairs.overlap_m2 > 0].copy()
    pairs["share_existing"] = pairs.overlap_m2 / pairs.existing_area_m2
    pairs["share_masterplan"] = pairs.overlap_m2 / pairs.masterplan_area_m2
    for side in STATES:
        key = f"{side}_block_id"
        pairs[f"best_for_{side}"] = False
        best = pairs.sort_values(["overlap_m2", "existing_block_id", "masterplan_block_id"],
                                 ascending=[False, True, True]).drop_duplicates(key)
        pairs.loc[best.index, f"best_for_{side}"] = True
    pairs.drop(columns="geometry").sort_values(["existing_block_id","masterplan_block_id"]).to_csv(
        OUT/"block_crosswalk.csv", index=False, encoding="utf-8")
