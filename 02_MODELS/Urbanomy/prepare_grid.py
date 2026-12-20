"""Независимая привязка. Дополнительный пересчёт с GDAL для каждой стороны."""
from pathlib import Path
from collections import Counter,defaultdict
from functools import lru_cache
import csv, json, hashlib, sys, math
from urbanomy_all import INPUT, MAPS, SIZE, STATES, NAMES, read, require, rows, write, encode, feature, fc
CODES={101:0,102:0,103:0,104:0,301:1,302:1,303:1,401:3,402:3,404:3,405:4,
       500:6,502:6,601:2,602:2,605:2,701:5,703:2,800:5}

def signature(root,state):
    p=root/'01_SOURCE_DATA'/state
    files=list((p/'services').glob('*.geojson'))
    files.extend(p/'base'/(key+'.geojson') for key in ('blocks','building','landuse'))
    if state=='masterplan':
        files.extend([p/'base/change_boundaries.geojson',root/'01_SOURCE_DATA/existing/base/building.geojson'])
    files.append(root/INPUT/state/'forecast.csv')
    return {f.relative_to(root).as_posix():hashlib.sha256(f.read_bytes().replace(b'\r\n',b'\n')).hexdigest()
            for f in sorted(files)}

def prepare(root,state):
    from osgeo import ogr,osr
    ogr.UseExceptions()
    osr.UseExceptions()
    folder=root/'01_SOURCE_DATA'/state
    d=root/INPUT/state
    plan=state=='masterplan'
    forecast=rows(d/'forecast.csv')
    require(signature(root,state)==read(d/'checks.json'),'Изменены входные слои или прогноз')
    @lru_cache(None)
    def crs(code):
        obj=osr.SpatialReference()
        obj.ImportFromEPSG(code)
        obj.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        return obj
    @lru_cache(None)
    def transform(a,b):
        return osr.CoordinateTransformation(crs(a),crs(b))
    def load(f):
        j=read(f)
        cr=j.get('crs',{}).get('properties',{}).get('name','OGC:CRS84')
        require(cr.endswith(('32635','CRS84','4326','3857')) and j['type']=='FeatureCollection',str(f))
        code=32635 if cr.endswith('32635') else (3857 if cr.endswith('3857') else 4326)
        for t in j['features']:
            g=ogr.CreateGeometryFromJson(json.dumps(t['geometry']))
            if code!=32635:g.Transform(transform(code,32635))
            require(not g.IsEmpty() and g.IsValid(),str(f))
            yield t['properties'],g
    def locate(geom,polygons):
        p=geom.PointOnSurface() if geom.GetDimension()==2 else geom
        if p.GetGeometryName()!='POINT':
            if geom.GetDimension()==1:p=geom.Value(geom.Length()/2)
            else:p=geom.GetGeometryRef(0).Clone()
        return next((i for i,g in enumerate(polygons) if g.Intersects(p)),-1)
    grid=[g for _,g in load(folder/'base/blocks.geojson')]
    require(len(grid)==len(forecast)==SIZE[state],state)
    if plan:
        tags={int(i):p['name'] for p,_ in load(folder/'base/change_boundaries.geojson') for i in p['rows_v12'].split(',')}
        require(len(tags)==65 and all(tags.get(int(r['row']),'Вне перечня')==r['group'] for r in forecast),'Перечень')
    def keys(folder):
        return [json.dumps(f['geometry'],sort_keys=True) for f in read(folder/'base/building.geojson')['features']]
    base=set(keys(root/'01_SOURCE_DATA/existing')) if plan else set()
    if plan:require(base<=set(keys(folder)), 'Изменилась геометрия исходных зданий')
    zone=list(load(folder/'base/landuse.geojson'))
    polys=[g for _,g in zone]
    areas=defaultdict(Counter)
    count,foot,home,levels,maximum=Counter(),Counter(),Counter(),Counter(),Counter()
    new=defaultdict(Counter)
    for tag,(v,g) in zip(keys(folder),load(folder/'base/building.geojson'),strict=True):
        require(v['Is_living'] in (0,1) and v['number_of_floors']>=1 and
            0<=v['living_area']<=v['build_floor_area']+.01,'Атрибуты здания')
        require(abs(g.GetArea()/v['footprint_area']-1)<.001 and
            abs(v['footprint_area']*v['number_of_floors']-v['build_floor_area'])<.01,'Единицы площадей')
        i=locate(g,grid)+1
        j=locate(g,polys)
        code=zone[j][0]['CLASSID']%1000 if j>=0 else 0
        kind=list(NAMES)[CODES[code]] if code in CODES else 'business'
        if v['Is_living']:
            kind='residential'
            home[i]+=v['living_area']
        elif kind=='residential':kind='business'
        areas[i][kind]+=v['build_floor_area']
        if plan and tag not in base:
            new[i][kind]+=v['build_floor_area']
            new[i]['living_area']+=v['living_area']
            new[i]['count']+=1
        foot[i]+=g.GetArea()
        levels[i]+=g.GetArea()*v['number_of_floors']
        maximum[i]=max(maximum[i],v['number_of_floors'])
        count[i]+=1
    services=Counter()
    for f in sorted((folder/'services').glob('*.geojson')):
        objects=list(load(f))
        if f.stem in ('forest','farmland'):continue
        if f.stem=='recruitment' and read(f)['features']==read(f.with_name('mfz.geojson'))['features']:continue
        for _,g in objects:services[locate(g,grid)+1]+=1
    out=[];result=[]
    for i,g in enumerate(grid,1):
        q=forecast[i-1]
        checks=dict(site_area=g.GetArea(),count=count[i],maximum=maximum[i],living_area=home[i],
                    l=levels[i]/foot[i] if foot[i] else 0,footprint_area=foot[i],services=services[i],
                    build_floor_area=sum(areas[i].values()))
        if plan:checks['added']=new[i]['count']
        require(i==int(q['row']),state)
        for k,v in checks.items():
            require(abs(v-float(q[k]))<.01,f'{state} № {i} {k} {v} {q[k]}')
        point=g.Centroid()
        record=dict(row=i,easting=point.GetX(),northing=point.GetY(),**{k:round(areas[i][k],6) for k in NAMES})
        if plan:record.update({'new_'+k:round(new[i][k],6) for k in (*NAMES,'living_area','count')})
        out.append(record)
        w=g.Clone()
        w.Transform(transform(32635,4326))
        if not w.IsValid():w=w.MakeValid()
        if w.GetGeometryName()=='GEOMETRYCOLLECTION':
            polygons=ogr.Geometry(ogr.wkbMultiPolygon)
            for part in w:
                if part.GetGeometryName()=='POLYGON':polygons.AddGeometry(part)
                if part.GetGeometryName()=='MULTIPOLYGON':
                    for poly in part:polygons.AddGeometry(poly)
            w=polygons
        require(not w.IsEmpty() and w.GetGeometryName() in ('POLYGON','MULTIPOLYGON'),str(i))
        geom=json.loads(w.ExportToJson(options=['COORDINATE_PRECISION=15']))
        require(ogr.CreateGeometryFromJson(json.dumps(geom)).IsValid(),str(i))
        result.append(feature(geom,dict(row=i)))
    print(state,len(out),'кварталов. Вне сетки зданий',count[0],'сервисов',services[0])
    with (d/'spatial.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=out[0])
        writer.writeheader()
        writer.writerows(out)
    # Границы используются вместе с исходным прогнозом, без дублирования исходных атрибутов.
    for item,q in zip(result,forecast,strict=True):
        item['properties']['land_value']=float(q['land_value'])
    write(d/'forecast.geojson',encode(fc(result),False))

if __name__=='__main__':
    for s in sys.argv[1:] or STATES:
        require(s in STATES,'Укажите existing или masterplan')
        prepare(Path(__file__).resolve().parents[2],s)
