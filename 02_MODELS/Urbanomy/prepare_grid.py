"""Привязка зданий и сервисов в EPSG:32635. Сохраняет только новые агрегаты."""
import csv, json, math, hashlib
from collections import Counter, defaultdict
from pathlib import Path
from urbanomy_all import STATES, NAMES, RESULTS, read, require, rows, write, encode

CODES={101:0,102:0,103:0,104:0,301:1,302:1,303:1,401:3,402:3,404:3,405:4,
       500:6,502:6,601:2,602:2,605:2,701:5,703:2,800:5}
CATS={
    "study":{"college","university","extra_education"},
    "jobs":{"light_industry","food_industry","chemical","engineering","construction","bank","hotel",
            "hostel","supermarket","mall","marketplace","cafe","restaurant","bakery","convenience"},
    "life":{"kindergarten","school","polyclinic","hospital","pharmacy","park","bus_stop","sport_centre","library"}}

def spatial_engine():
    from shapely.geometry import shape
    from shapely.ops import transform
    from pyproj import Transformer
    from functools import lru_cache
    @lru_cache(None)
    def transformer(code):
        return Transformer.from_crs(code,32635,always_xy=True).transform
    def project(geo,code):
        geom=shape(geo)
        if code!=32635: geom=transform(transformer(code),geom)
        require(geom.is_valid and not geom.is_empty,"Невалидная геометрия")
        return geom
    def locate(geom,polygons):
        p=geom.representative_point()
        return next((i for i,g in enumerate(polygons) if g.covers(p)),-1)
    return project,locate,lambda g:g.area,lambda g:(g.centroid.x,g.centroid.y)

def fingerprint(root):
    paths=list((root/"01_SOURCE_DATA").glob("*/services/*.geojson"))
    for s in STATES:
        paths.extend(root/"01_SOURCE_DATA"/s/"base"/(f+".geojson") for f in ("blocks","building","landuse"))
    paths.append(root/"01_SOURCE_DATA/masterplan/base/change_boundaries.geojson")
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
            for p in sorted(paths)}

def prepare(root,engine=None):
    project,locate,area,center=engine or spatial_engine()
    r=root/RESULTS
    src=root/"01_SOURCE_DATA"
    def load(f):
        j=read(f)
        crs=j.get("crs",{}).get("properties",{}).get("name","OGC:CRS84")
        require(j["type"]=="FeatureCollection" and crs.endswith(("32635","CRS84","4326","3857")),f"CRS {f}")
        code=32635 if crs.endswith("32635") else 3857 if crs.endswith("3857") else 4326
        return [(t["properties"],project(t["geometry"],code)) for t in j["features"]]
    grid=[g for _,g in load(src/"masterplan/base/blocks.geojson")]
    require(len(grid)==192 and len(load(src/"existing/base/blocks.geojson"))==128,"Изменилась сетка")
    change=load(src/"masterplan/base/change_boundaries.geojson")
    project_ids={int(key) for props,_ in change for key in props["rows_v12"].split(",")}
    require(project_ids=={int(x["row"]) for x in rows(r/"masterplan.csv")},"Другая версия проектного перечня")
    out=[]
    def keys(folder):
        return [json.dumps(f['geometry'],sort_keys=True) for f in read(folder/"base/building.geojson")["features"]]
    existing=set(keys(src/"existing"))
    require(len(existing)==1077 and existing<=set(keys(src/"masterplan")), "Менялись исходные контуры зданий")
    for s in STATES:
        p=src/s
        info=rows(r/("context_"+s+".csv"))
        zone=load(p/"base/landuse.geojson")
        polys=[g for _,g in zone]
        areas=defaultdict(Counter)
        buildings=Counter()
        foot=Counter()
        home=Counter()
        new=defaultdict(Counter)
        for tag,(v,g) in zip(keys(p),load(p/"base/building.geojson"),strict=True):
            require(v["Is_living"] in (0,1) and v["number_of_floors"]>=1 and
                    0<=v["living_area"]<=v["build_floor_area"]+.01,"Неверные атрибуты здания")
            require(abs(area(g)/v["footprint_area"]-1)<.001 and
                    abs(v["footprint_area"]*v["number_of_floors"]-v["build_floor_area"])<.01,"Единицы площадей")
            i=locate(g,grid)+1
            j=locate(g,polys)
            code=zone[j][0]["CLASSID"]%1000 if j>=0 else 0
            kind=list(NAMES)[CODES[code]] if code in CODES else "business"
            if v["Is_living"]:
                kind="residential"
                home[i]+=v["living_area"]
            elif kind=="residential":kind="business"
            areas[i][kind]+=v["build_floor_area"]
            if tag not in existing:
                new[i][kind]+=v['build_floor_area']
                new[i]['living_area']+=v['living_area']
                new[i]['count']+=1
            foot[i]+=area(g)
            buildings[i]+=1
        services=defaultdict(Counter)
        for f in sorted((p/"services").glob("*.geojson")):
            objects=load(f)
            if f.stem in ("forest","farmland"):continue
            if f.stem=="recruitment" and read(f)["features"]==read(f.with_name("mfz.geojson"))["features"]:continue
            for _,g in objects:
                services[locate(g,grid)+1][f.stem]+=1
        for i,g in enumerate(grid,1):
            q=info[i-1]
            require(int(q["row"])==i and abs(area(g)-float(q["site_area"]))<.01 and
                    abs(foot[i]-float(q["footprint_area"]))<.01 and buildings[i]==int(q["count"]) and
                    abs(sum(areas[i].values())-float(q["build_floor_area"]))<.01 and
                    abs(home[i]-float(q["living_area"]))<.01 and sum(services[i].values())==int(q["services"]),
                    f"Таблица и исходные объекты расходятся, {s} № {i}")
            require(new[i]['count']==int(q['added']),f"Новые здания {s} № {i}")
            x,y=center(g)
            out.append(dict(scenario=s,row=i,easting=x,northing=y,
                            **{"new_"+k:round(new[i][k],6) for k in (*NAMES,"living_area","count")},
                            **{k:round(areas[i][k],6) for k in NAMES},
                            **{k:sum(services[i][t] for t in types) for k,types in CATS.items()}))
        print(s,"Вне сетки зданий",buildings[0],"сервисов",sum(services[0].values()))
    with (r/"spatial_192.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        w=csv.DictWriter(stream,fieldnames=out[0])
        w.writeheader();w.writerows(out)
    write(r/"input_checks.json",encode(fingerprint(root)))

if __name__=="__main__":
    prepare(Path(__file__).resolve().parents[2])
