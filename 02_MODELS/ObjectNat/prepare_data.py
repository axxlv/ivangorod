"""Копирует исходные слои в папку библиотеки и готовит их к расчётам.

Исходники 01_SOURCE_DATA не изменяются. Все рабочие слои приведены к EPSG:32635.
Категории сервисов, которые не отличаются между existing и masterplan,
переносятся в data/archive; активные слои содержат только меняющиеся категории.
Пути внутри проекта указываются с прямым слешем.
"""
import json
import shutil
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import mapping

TARGET_CRS = 32635
SCENARIOS = ("existing", "masterplan")
MODEL_DIR = Path(__file__).resolve().parent
SOURCE_DATA = next(
    parent / "01_SOURCE_DATA"
    for parent in (MODEL_DIR, *MODEL_DIR.parents)
    if (parent / "AGENTS.md").is_file() and (parent / "01_SOURCE_DATA").is_dir()
)
DATA_DIR = MODEL_DIR / "data"
SOURCE_COPY = DATA_DIR / "source"
PREPARED = DATA_DIR / "prepared"
ARCHIVE = DATA_DIR / "archive" / "services"


def relative(path):
    return path.relative_to(MODEL_DIR.parent.parent).as_posix()


def check_layer(layer, name):
    if layer.crs is None:
        raise ValueError(f"{name}: отсутствует CRS")
    if layer.geometry.isna().any() or layer.geometry.is_empty.any():
        raise ValueError(f"{name}: есть пустые геометрии")
    if not layer.geometry.is_valid.all():
        raise ValueError(f"{name}: есть невалидные геометрии")


def signature(layer):
    """Сравниваемая подпись слоя: координаты в WGS84 и все атрибуты."""
    layer = layer.to_crs(4326)
    columns = [c for c in layer.columns if c != layer.geometry.name]
    rows = []
    for _, row in layer.iterrows():
        attrs = tuple((c, None if pd.isna(row[c]) else str(row[c])) for c in columns)
        rows.append((row.geometry.wkb_hex, attrs))
    return sorted(rows)


def compare_categories():
    """Проверяет каждую категорию: число объектов, геометрию и атрибуты."""
    folders = {
        scenario: SOURCE_DATA / scenario / "services" for scenario in SCENARIOS
    }
    names = {p.stem for folder in folders.values() for p in folder.glob("*.geojson")}
    result = {}
    for name in sorted(names):
        paths = {s: folders[s] / f"{name}.geojson" for s in SCENARIOS}
        missing = [s for s, path in paths.items() if not path.is_file()]
        if missing:
            result[name] = {
                "status": "changed",
                "reason": "отсутствует в: " + ", ".join(missing),
            }
            continue
        layers = {s: gpd.read_file(path) for s, path in paths.items()}
        sigs = {s: signature(layer) for s, layer in layers.items()}
        if sigs["existing"] == sigs["masterplan"]:
            result[name] = {
                "status": "unchanged",
                "features": len(layers["existing"]),
            }
            continue
        reasons = []
        counts = {s: len(layer) for s, layer in layers.items()}
        if counts["existing"] != counts["masterplan"]:
            reasons.append(f"объектов {counts['existing']} → {counts['masterplan']}")
        if [r[0] for r in sigs["existing"]] != [r[0] for r in sigs["masterplan"]]:
            reasons.append("геометрия")
        if [r[1] for r in sigs["existing"]] != [r[1] for r in sigs["masterplan"]]:
            reasons.append("атрибуты")
        result[name] = {"status": "changed", "reason": "; ".join(reasons)}
    return result


def json_safe(value):
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and not math_isfinite(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, str) or isinstance(value, (int, bool)):
        return value
    if isinstance(value, float):
        return value if math_isfinite(value) else None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def math_isfinite(value):
    import math
    return math.isfinite(value)


def reset_dir(path):
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)


def prepare():
    comparison = compare_categories()
    changed = sorted(k for k, v in comparison.items() if v["status"] == "changed")
    unchanged = sorted(k for k, v in comparison.items() if v["status"] == "unchanged")
    print(f"Категорий: {len(comparison)} | меняются: {len(changed)} | без изменений: {len(unchanged)}")

    (DATA_DIR / "services_comparison.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    manifest = {
        "source_root": "01_SOURCE_DATA",
        "target_crs": f"EPSG:{TARGET_CRS}",
        "note": "Исходники не изменяются. Активные слои содержат только категории, "
                "которые различаются между existing и masterplan; остальные перенесены "
                "в data/archive/services. Единицы площадей и расстояний в источнике "
                "не заданы, метрические расчёты выполняются в EPSG:32635.",
        "services": {
            "changed": changed,
            "unchanged": unchanged,
            "comparison": "02_MODELS/ObjectNat/data/services_comparison.json",
            "per_scenario": {
                scenario: f"02_MODELS/ObjectNat/data/services/{scenario}/services.geojson"
                for scenario in SCENARIOS
            },
            "archive": "02_MODELS/ObjectNat/data/archive/services",
        },
        "scenarios": {},
    }

    for scenario in SCENARIOS:
        scenario_features = []
        geojson_dir = DATA_DIR / "services" / scenario
        if geojson_dir.exists():
            shutil.rmtree(geojson_dir)
        geojson_dir.mkdir(parents=True)
        info = {"base": {}, "services": {}}
        copy_base = SOURCE_COPY / scenario / "base"
        prep_base = PREPARED / scenario / "base"
        copy_services = SOURCE_COPY / scenario / "services"
        prep_services = PREPARED / scenario / "services"
        archive_services = ARCHIVE / scenario

        reset_dir(copy_base)
        reset_dir(prep_base)
        reset_dir(copy_services)
        reset_dir(prep_services)
        reset_dir(archive_services)

        for path in sorted((SOURCE_DATA / scenario / "base").glob("*.geojson")):
            shutil.copy2(path, copy_base / path.name)
            layer = gpd.read_file(path)
            check_layer(layer, path.name)
            original_crs = layer.crs.to_string()
            layer = layer.to_crs(TARGET_CRS)
            layer.index = layer.index.map(str)
            layer.to_parquet(prep_base / f"{path.stem}.parquet", index=True)
            info["base"][path.stem] = {
                "source": f"01_SOURCE_DATA/{scenario}/base/{path.name}",
                "source_crs": original_crs,
                "features": len(layer),
                "geometry": sorted(layer.geom_type.unique().tolist()),
                "null_columns": {
                    c: int(layer[c].isna().sum())
                    for c in layer.columns
                    if layer[c].isna().any()
                },
            }

        active_layers = []
        for name in changed:
            source_path = SOURCE_DATA / scenario / "services" / f"{name}.geojson"
            # Активная копия — только меняющиеся категории.
            shutil.copy2(source_path, copy_services / source_path.name)
            layer = gpd.read_file(source_path)
            check_layer(layer, source_path.name)
            original_crs = layer.crs.to_string()
            layer = layer.to_crs(TARGET_CRS)
            layer.index = layer.index.map(str)
            layer["service_id"] = layer["service_id"].astype(str)
            layer["service_type"] = name
            layer["service_row"] = layer.index.map(str)
            layer["source_file"] = f"01_SOURCE_DATA/{scenario}/services/{name}.geojson"
            layer.to_parquet(prep_services / f"{name}.parquet", index=True)
            info["services"][name] = {
                "source": f"01_SOURCE_DATA/{scenario}/services/{name}.geojson",
                "source_crs": original_crs,
                "features": len(layer),
                "status": "changed",
            }

            # GeoJSON этой стороны отдельно: WGS84, долгота перед широтой.
            wgs = layer.to_crs(4326)
            for row_index, row in wgs.iterrows():
                properties = {
                    c: json_safe(row[c]) for c in wgs.columns if c != wgs.geometry.name
                }
                properties["service_type"] = name
                properties["source_file"] = f"01_SOURCE_DATA/{scenario}/services/{name}.geojson"
                scenario_features.append({
                    "type": "Feature",
                    "id": f"{name}:{row_index}",
                    "properties": properties,
                    "geometry": mapping(row.geometry),
                })
            active_layers.append(layer)

        for name in unchanged:
            source_path = SOURCE_DATA / scenario / "services" / f"{name}.geojson"
            archived = archive_services / source_path.name
            shutil.copy2(source_path, archived)
            layer = gpd.read_file(source_path).to_crs(TARGET_CRS)
            layer.index = layer.index.map(str)
            if "service_id" in layer.columns:
                layer["service_id"] = layer["service_id"].astype(str)
            layer.to_parquet(archive_services / f"{name}.parquet", index=True)

        services_combined = gpd.GeoDataFrame(
            pd.concat(active_layers, ignore_index=True),
            geometry="geometry",
            crs=TARGET_CRS,
        )
        ids = (
            services_combined["service_type"].astype(str)
            + ":" + services_combined.index.map(str)
        )
        if not ids.is_unique:
            raise ValueError(f"{scenario}: ID сервисов не уникальны")
        services_combined.index = ids
        services_combined.index.name = "service_ref"
        services_combined.to_parquet(PREPARED / scenario / "services.parquet", index=True)

        scenario_ids = [feature["id"] for feature in scenario_features]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError(f"{scenario}: ID в GeoJSON не уникальны")
        geojson_path = geojson_dir / "services.geojson"
        geojson_path.write_text(
            json.dumps(
                {"type": "FeatureCollection", "features": scenario_features},
                ensure_ascii=False,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
        print("GeoJSON", scenario, ":", relative(geojson_path), "| объектов:", len(scenario_features))

        buildings = gpd.read_parquet(PREPARED / scenario / "base" / "building.parquet")
        buildings.to_parquet(PREPARED / scenario / "buildings.parquet", index=True)
        boundary = gpd.read_parquet(PREPARED / scenario / "base" / "boundary.parquet")
        boundary.to_crs(4326).to_file(PREPARED / scenario / "boundary.geojson", driver="GeoJSON")

        info["combined"] = {
            "buildings": {
                "path": relative(PREPARED / scenario / "buildings.parquet"),
                "features": len(buildings),
            },
            "services": {
                "path": relative(PREPARED / scenario / "services.parquet"),
                "features": len(services_combined),
                "service_types": int(services_combined["service_type"].nunique()),
                "capacity_fields": [
                    c for c in services_combined.columns if "capacity" in c.lower()
                ],
                "demand_fields": [
                    c for c in buildings.columns if c.lower().startswith("demand")
                ],
            },
            "boundary": relative(PREPARED / scenario / "boundary.geojson"),
        }
        manifest["scenarios"][scenario] = info
        print(f"{scenario}: активных сервисов {len(services_combined)} | архив {len(unchanged)}")

    manifest_path = DATA_DIR / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print("Манифест:", relative(manifest_path))


if __name__ == "__main__":
    prepare()
