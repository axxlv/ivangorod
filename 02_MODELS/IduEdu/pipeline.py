"""Единая воспроизводимая сборка расчётов и карт IduEdu."""
import json
import platform
from importlib.metadata import version

import pandas as pd

from prepare_scenarios import STATES, OUT, GROUPS, KEY_TYPES, prepare, crosswalk, save_json
from accessibility import calculate
from maps import export


def prepare_all():
    OUT.mkdir(parents=True, exist_ok=True)
    data = {s: prepare(s) for s in STATES}
    crosswalk(data["existing"][0], data["masterplan"][0])
    save_json(OUT/"source_audit.json", {state: data[state][4] for state in STATES})
    print("Сценарии:", {s: {k: data[s][4][k] for k in ("blocks", "residential_buildings", "population", "services", "services_in_blocks")}
                         for s in STATES})
    return data


def calculate_all(data):
    cities, quarters, network = {}, {}, {}
    for state in STATES:
        cities[state], quarters[state], network[state] = calculate(state, *data[state][:4])
        print(state, "граф:", network[state]["nodes"], "узлов,", network[state]["edges"], "рёбер")
    save_json(OUT/"network_audit.json", network)
    comparison = compare(cities, quarters)
    save_json(OUT/"versions.json", {"python": platform.python_version(),
                                    **{p: version(p) for p in ("iduedu", "geopandas", "networkx", "shapely", "numpy", "pandas", "pyproj", "scipy", "pyogrio")}})
    return cities, quarters, comparison


def compare(cities, quarters):
    pd.concat(cities.values(), ignore_index=True).to_csv(OUT/"city_metrics.csv", index=False, encoding="utf-8")
    pd.concat(quarters.values(), ignore_index=True).to_csv(OUT/"block_metrics.csv", index=False, encoding="utf-8")
    a, b = [cities[s].set_index(["kind", "key"]) for s in STATES]
    numeric = ["population", "services", "reachable_share_pct", "mean_nearest_min", "mean_count_15min"] + [
        f"share_{t}min_pct" for t in (5,10,15,20,30)]
    comparison = a[["label"]].join(a[numeric].add_prefix("existing_")).join(b[numeric].add_prefix("masterplan_"))
    for col in numeric:
        comparison["delta_"+col] = b[col] - a[col]
    comparison.reset_index().to_csv(OUT/"comparison.csv", index=False, encoding="utf-8")
    return comparison


def build_maps(data, cities, quarters):
    export(data, quarters, cities)
