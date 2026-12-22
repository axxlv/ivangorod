"""Пешеходный граф и доступность по IduEdu 3.7.0."""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import union_all

from prepare_scenarios import GROUPS, KEY_TYPES, MEDICAL_TYPES, OUT, CRS_METRIC

SPEED_KMH = 5
SPEED_M_MIN = SPEED_KMH * 1000 / 60
THRESHOLDS = (5, 10, 15, 20, 30)
MODE = "walk"


# В проекции соседние концы дорог расходятся на несколько нанометров.
# Разбиваем линии в общих узлах на сетке в один микрометр только в памяти.
GRID_M = 1e-6


def build_network(roads):
    import iduedu as ie
    import networkx as nx
    assert roads.crs.to_epsg() == CRS_METRIC
    lines = union_all(roads.geometry.to_numpy(), grid_size=GRID_M)
    network = gpd.GeoDataFrame(geometry=[lines], crs=roads.crs)
    directed = ie.gdf2graph(network, speed=SPEED_KMH, check_intersections=True)
    # Пешая сеть двусторонняя; сохраняем CRS и геометрию сегментов.
    graph = nx.Graph()
    graph.graph.update(directed.graph)
    graph.add_nodes_from(directed.nodes(data=True))
    for a, b, attrs in directed.edges(data=True):
        if not graph.has_edge(a, b):
            graph.add_edge(a, b, **attrs)
    urban = ie.nx_graph2urban_graph(graph, restore_edge_geom=True, check_oneway=False)
    assert urban.nodes_gdf.crs.to_epsg() == CRS_METRIC
    components = sorted(nx.connected_components(graph), key=len, reverse=True)
    audit = {"nodes": graph.number_of_nodes(), "edges": graph.number_of_edges(),
             "components": len(components), "component_sizes": [len(c) for c in components],
             "total_edge_length_m": sum(float(d["length_meter"]) for _, _, d in graph.edges(data=True)),
             "grid_m": GRID_M, "speed_kmh": SPEED_KMH, "library": "iduedu==3.7.0"}
    return urban, audit


def snap(urban, objects):
    import iduedu as ie
    nodes = ie.nearest_nodes(urban, objects)
    # Индекс nodes_gdf — узлы UrbanGraph, в метрическом CRS.
    node_geoms = urban.nodes_gdf.geometry.loc[nodes.to_numpy()].reset_index(drop=True)
    object_points = objects.geometry.reset_index(drop=True)
    distance = object_points.distance(node_geoms).to_numpy()
    assert np.isfinite(distance).all()
    return nodes.to_numpy(), distance


def time_matrix(urban, from_nodes, to_nodes, from_dist, to_dist):
    import iduedu as ie
    origins = pd.unique(from_nodes)
    destinations = pd.unique(to_nodes)
    times = ie.od_matrix(urban, origins_nodes=origins, destination_nodes=destinations,
                         weight="time_min", mode="all_to_all", dtype=np.float64, max_workers=4)
    expanded = times.loc[from_nodes, to_nodes].to_numpy(dtype=float)
    assert expanded.shape == (len(from_nodes), len(to_nodes))
    expanded[~np.isfinite(expanded)] = np.inf
    return expanded + from_dist[:, None]/SPEED_M_MIN + to_dist[None, :]/SPEED_M_MIN


def nearest_and_counts(matrix, mask):
    selected = matrix[:, mask]
    if selected.shape[1] == 0:
        return np.full(matrix.shape[0], np.nan), np.full(matrix.shape[0], np.nan)
    return selected.min(axis=1), (selected <= 15).sum(axis=1)


def metrics(nearest, counts, weights, n_services):
    """Доли от всех жителей; среднее времени только по достижимым жителям."""
    total = int(weights.sum())
    record = {"population": total, "services": int(n_services),
              "reachable_population": None, "reachable_share_pct": None,
              "mean_nearest_min": None, "mean_count_15min": None}
    for t in THRESHOLDS:
        record[f"population_{t}min"] = None
        record[f"share_{t}min_pct"] = None
    if not total or not n_services:
        return record
    finite = np.isfinite(nearest)
    reached = int(weights[finite].sum())
    record["reachable_population"] = reached
    record["reachable_share_pct"] = 100 * reached/total
    if reached:
        record["mean_nearest_min"] = float(np.average(nearest[finite], weights=weights[finite]))
    record["mean_count_15min"] = float(np.average(counts, weights=weights))
    for t in THRESHOLDS:
        pop = int(weights[nearest <= t].sum())
        record[f"population_{t}min"] = pop
        record[f"share_{t}min_pct"] = 100 * pop/total
    return record


def nullable_finite(a):
    return [float(x) if np.isfinite(x) else None for x in a]


def calculate(state, blocks, homes, services, roads):
    urban, graph_stats = build_network(roads)
    centroids = blocks.copy()
    # Внутренняя точка вместо центроида, который может оказаться вне квартала.
    centroids.geometry = centroids.geometry.representative_point()
    hn, hd = snap(urban, homes)
    sn, sd = snap(urban, services)
    bn, bd = snap(urban, centroids)
    combined = time_matrix(urban, np.r_[hn, bn], sn, np.r_[hd, bd], sd)
    matrix = combined[:len(homes)]
    block_matrix = combined[len(homes):]
    folder = OUT/state
    folder.mkdir(parents=True, exist_ok=True)

    def snap_table(frame, nodes, distances, kind, id_col, travel_times):
        df = pd.DataFrame(frame.drop(columns="geometry"))
        # Полная диагностика снаппинга каждой записи (и доля недостижимых пар).
        fields = [id_col, "block_id"] if id_col != "block_id" else ["block_id"]
        if kind == "building":
            fields += ["population"]
        elif kind == "service":
            fields += ["source_service_id", "service_type", "service_group", "name", "capacity"]
        df = df[fields].copy()
        geo = frame.to_crs(4326).geometry
        df["longitude"] = geo.x.to_numpy()
        df["latitude"] = geo.y.to_numpy()
        df["graph_node_id"] = nodes
        df["snap_distance_m"] = distances
        df["snap_over_150m"] = distances > 150
        df["reachable_targets"] = np.isfinite(travel_times).sum(axis=1)
        df.to_csv(folder/f"{kind}_snap.csv", index=False, encoding="utf-8")
        return {"objects": len(df), "over_150m": int((distances > 150).sum()),
                "max_distance_m": float(distances.max()), "mean_distance_m": float(distances.mean()),
                "unreachable_to_all_targets": int((df.reachable_targets == 0).sum())}
    graph_stats["building_snap"] = snap_table(homes, hn, hd, "building", "building_id", matrix)
    graph_stats["service_snap"] = snap_table(services, sn, sd, "service", "service_id", matrix.T)
    graph_stats["block_snap"] = snap_table(centroids, bn, bd, "block", "block_id", block_matrix)
    graph_stats["reachable_building_service_pairs_share"] = float(np.isfinite(matrix).mean())

    # Строки/столбцы матриц имеют явные стабильные идентификаторы; inf обозначает недостижимость.
    # NPZ — не JSON; для CSV и карт недостижимые времена представлены пустым полем / null.
    np.savez_compressed(folder/"walk_od.npz", building_ids=homes.building_id.to_numpy(dtype=str),
                        block_ids=blocks.block_id.to_numpy(dtype=int), service_ids=services.service_id.to_numpy(dtype=str),
                        building_time_min=matrix, block_time_min=block_matrix)

    city, quarter = summarize(state, blocks, homes, services, matrix, block_matrix)
    return city, quarter, graph_stats


def summarize(state, blocks, homes, services, matrix, block_matrix):
    """Пересчитать показатели по матрицам маршрутов. Строки и столбцы идут в порядке объектов."""
    folder = OUT/state
    weights = homes.population.to_numpy(dtype=int)
    block_ids = homes.block_id.to_numpy(dtype=int)
    assert matrix.shape == (len(homes), len(services))
    assert block_matrix.shape == (len(blocks), len(services))
    selections = [("group", key, label, (services.service_group == key).to_numpy())
                  for key, (label, _) in GROUPS.items()]
    selections += [("type", key, label, (services.service_type == key).to_numpy())
                   for key, label in KEY_TYPES.items() if key not in ("any_service", "medical")]
    # Один минимум для дома по обоим типам учреждений исключает двойной учёт жителей.
    selections.append(("combined", "medical", KEY_TYPES["medical"], services.service_type.isin(MEDICAL_TYPES).to_numpy()))
    selections += [("total", "any_service", KEY_TYPES["any_service"], np.ones(len(services), dtype=bool))]
    city_rows, block_rows, building_tables = [], [], []
    for kind, key, label, mask in selections:
        n = int(mask.sum())
        nearest, counts = nearest_and_counts(matrix, mask)
        block_nearest, block_counts = nearest_and_counts(block_matrix, mask)
        prefix = {"state": state, "mode": MODE, "kind": kind, "key": key, "label": label}
        city_rows.append({**prefix, **metrics(nearest, counts, weights, n)})
        for j in blocks.block_id:
            j = int(j)
            ix = block_ids == j
            row = metrics(nearest[ix], counts[ix], weights[ix], n)
            block_rows.append({**prefix, "block_id": j, "source_fid": int(blocks.iloc[j].source_fid), **row,
                               "point_nearest_min": float(block_nearest[j]) if np.isfinite(block_nearest[j]) else None,
                               "point_count_15min": int(block_counts[j]) if np.isfinite(block_counts[j]) else None})
        building_tables.append(pd.DataFrame({**prefix, "building_id": homes.building_id,
                                             "block_id": block_ids, "population": weights,
                                             "nearest_min": pd.array(nullable_finite(nearest), dtype="Float64"),
                                             "reachable": pd.array(np.isfinite(nearest) if n else [None]*len(nearest), dtype="boolean"),
                                             "count_15min": pd.array(counts, dtype="Int64")}))
    city = pd.DataFrame(city_rows)
    quarter = pd.DataFrame(block_rows)
    buildings = pd.concat(building_tables, ignore_index=True)
    city.to_csv(folder/"city_metrics.csv", index=False, encoding="utf-8")
    quarter.to_csv(folder/"block_metrics.csv", index=False, encoding="utf-8")
    buildings.to_csv(folder/"building_metrics.csv", index=False, encoding="utf-8")
    return city, quarter
