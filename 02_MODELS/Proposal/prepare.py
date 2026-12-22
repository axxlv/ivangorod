"""Подготовка схем Ивангорода. Запуск из корня или папки Proposal."""
import json, gzip, base64, re
from pathlib import Path
from collections import Counter
from functools import lru_cache
from shapely.geometry import mapping, shape, Polygon
from shapely.ops import transform, unary_union
from pyproj import Transformer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MAPS = ROOT / '03_MAPS'
STATES = ('existing', 'masterplan')


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    pretty = path.suffix == '.json'
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False,
                    indent=2 if pretty else None, separators=None if pretty else (',', ':')), encoding='utf8')


def refresh_offline():
    """Обновить снимок всех карт для открытия с диска."""
    files = [ROOT / '04_DASHBOARD/config/dashboard.json']
    files += sorted((ROOT/'01_SOURCE_DATA').rglob('*.geojson'))
    files += sorted(p for p in MAPS.rglob('*') if p.suffix in ('.json', '.geojson') and not p.name.startswith('.'))
    data = {p.relative_to(ROOT).as_posix(): read(p) for p in files}
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    block = base64.b64encode(gzip.compress(raw, 5, mtime=0)).decode()
    page = ROOT / 'index.html'
    html, n = re.subn('(?<=id="offline">)[^<]*', block, page.read_text(encoding='utf8'))
    assert n == 1
    page.write_bytes(html.encode())


@lru_cache(None)
def projection(crs):
    return Transformer.from_crs(crs, 32635, always_xy=True).transform


def metric(layer, feature):
    crs = layer.get('crs', {}).get('properties', {}).get('name', 'EPSG:4326')
    geom = shape(feature['geometry'])
    return geom if crs.endswith('32635') else transform(projection(crs), geom)


def spatial(layers, services, areas):
    """По одной точке на запись. При совпадении границ берём первый квартал."""
    blocks = layers['blocks']
    shapes = [metric(blocks, f) for f in blocks['features']]
    counts, districts = Counter(), Counter()
    for name in services:
        for f in layers[name]['features']:
            g = metric(layers[name], f)
            p = g.geoms[0] if g.geom_type == 'MultiPoint' else g.representative_point()
            for j, b in enumerate(shapes):
                if b.covers(p):
                    counts[j] += 1
                    break
            for key, rings in areas.items():
                if sum(r.covers(p) for r in rings) % 2:
                    districts[key] += 1
                    break
    labels = ['Нет сервисов', '1–2 сервиса', '3–5 сервисов', '6–10 сервисов', '11 и более сервисов']
    for j, f in enumerate(blocks['features']):
        n = counts[j]
        f['properties'].update(serviceCount=n, blockClass=labels[sum(n > x for x in (0, 2, 5, 10))])
    return districts


def num(x):
    if x is None:
        return 'нет данных'
    return f'{x:,.2f}'.rstrip('0').rstrip('.').replace(',', ' ').replace('.', ',')


def indicators(scheme, layers, districts, names, services, state, mode='all'):
    key = scheme['id']
    n = {k: len(v['features']) for k, v in layers.items()}
    metrics = {}
    def props(k):
        return [f['properties'] for f in layers[k]['features']]
    def total(k, field):
        values = [p.get(field) for p in props(k)]
        return sum(values) if values and None not in values else None
    def types(pairs):
        for k, label in pairs:
            metrics[label] = num(n[k])
    def stat(label, value, unit=''):
        metrics[label] = num(value) + unit
    text = scheme['notes'][mode][STATES.index(state)]
    if key == 'master_plan' or key.startswith('building_'):
        b = props('building')
        living = sum(p['Is_living'] == 1 for p in b)
    if key == 'master_plan':
        if mode != 'services':
            stat('Здания', len(b))
            stat('Жилые здания', living)
            stat('Кварталы', n['blocks'])
        if mode != 'base':
            size = sum(n[k] for k in services)
            stat('Городские сервисы', size)
        if mode == 'services':
            stat('В границах десяти проектов', sum(districts.values()))
            for i, name in sorted(names.items()):
                code = f'{i:02}'
                stat(f'{code} · {name}', districts[i])
            stat('За пределами десяти проектов', size - sum(districts.values()))
        if mode == 'base':
            types([('park','Парки'),('farmland','Поля'),('forest','Лесные контуры')])
    elif key == 'functional_zoning':
        z = Counter((p.get('function') or '').replace('Сренеэтажные','Среднеэтажные') for p in props('landuse'))
        stat('Контуры зон', n['landuse'])
        for label in ['Индивидуальные жилые дома','Малоэтажные многоквартирные дома','Среднеэтажные жилые дома','Многоэтажные жилые дома']:
            stat(label, z[label])
    elif key == 'block_structure':
        counts = [p['serviceCount'] for p in props('blocks')]
        k = len(counts) - counts.count(0)
        stat('Всего кварталов', len(counts))
        stat('С сервисами', k)
        stat('Без сервисов', counts.count(0))
        stat('Доля кварталов с сервисами', 100*k/len(counts), ' %')
        stat('Сервисов в кварталах', sum(counts))
        stat('Максимум в квартале', max(counts))
    elif key == 'road_network':
        for t in ('местная', 'федеральная'):
            stat('Участки местных дорог' if t=='местная' else 'Участки федеральной дороги',
                 sum(p.get('highway_type') == t for p in props('roads')))
        types(scheme['counts'])
    elif key in ('building_structure','building_function'):
        stat('Здания', len(b))
        stat('Жилые', living)
        stat('Нежилые', len(b)-living)
        stat('Доля жилых зданий', 100*living/len(b), ' %')
    elif key == 'building_floors':
        floors = [p['number_of_floors'] for p in b]
        stat('Средняя этажность', sum(floors)/len(b))
        stat('Максимальная этажность', max(floors))
        stat('Один этаж', floors.count(1))
        stat('От пяти этажей', sum(x>=5 for x in floors))
        stat('Из них от семи этажей', sum(x>=7 for x in floors))
    elif key == 'building_footprint':
        area = total('building','footprint_area')
        stat('Занято зданиями', area/10000, ' га')
        stat('Средняя площадь основания', area/len(b), ' м²')
        stat('Основание более 500 м²', sum(p['footprint_area']>500 for p in b))
    elif key == 'building_floor_area':
        for field,label in [('build_floor_area','Суммарная площадь'),('living_area','Жилая площадь'),('non_living_area','Нежилая площадь')]:
            stat(label, total('building',field), ' м²')
        stat('В среднем на здание', total('building','build_floor_area')/len(b), ' м²')
    elif key == 'education':
        types(scheme['counts'])
        stat('Места в школах', total('school','capacity'))
        stat('Места в детских садах', total('kindergarten','capacity'))
    else:
        if key != 'green_network':
            label = {'transport_infrastructure':'Объекты транспорта','nature_and_recreation':'Объекты без водоёмов и рек'}.get(key,'Всего объектов')
            stat(label, sum(n[k] for k in scheme['layers'] if k in services or k in ('forest','farmland')))
        types(scheme['counts'])
    return dict(metrics=metrics, text=text)


def projects(source):
    """Десять проектов. Входные кварталы и границы не редактируем."""
    city = read(source / 'masterplan/base/change_boundaries.geojson')
    blocks = read(source / 'masterplan/base/blocks.geojson')
    south = read(MAPS / 'master_plan/south.geojson')
    rows = []
    def add(name, geometry, area):
        number = len(rows) + 1
        props = dict(name=name, group_id=number, code=f'{number:02}', area_ha=area)
        rows.append(dict(type='Feature', properties=props, geometry=geometry))

    to_lonlat = Transformer.from_crs(32635, 4326, always_xy=True).transform
    for feature in sorted(city['features'], key=lambda f: f['properties']['group_id']):
        p = feature['properties']
        if p['group_id'] == 7:
            continue  # Южная территория уже разделена в south.geojson.
        if p['group_id'] != 1:
            add(p['name'], feature['geometry'], p['area_ha'])
            continue
        north = Polygon(metric(city, feature).geoms[0].coords)
        # Строка 185 из rows_v12. FID могут повторяться.
        park = north.intersection(metric(blocks, blocks['features'][184]))
        housing = north.difference(park)
        if not (6.90 < park.area / 10000 < 6.92 and housing.is_valid and park.is_valid):
            raise ValueError('Проверьте границы северного парка и порядок кварталов')
        for title, part in [('Северный микрорайон', housing), ('Парк культуры и отдыха', park)]:
            add(title, mapping(transform(to_lonlat, part)), round(part.area / 10000, 2))

    for feature in sorted(south['features'], key=lambda f: f['properties']['group_id']):
        p = feature['properties']
        add(p['name'], feature['geometry'], p['area_ha'])
    layer = dict(type='FeatureCollection', features=rows)
    save(MAPS / 'master_plan/projects.geojson', layer)
    return layer


def display_river(layers):
    """Для отрисовки дополняем русло только примыкающими пробелами в зоне акваторий."""
    from shapely import get_parts, make_valid

    def geoms(key):
        return [metric(layers[key], f) for f in layers[key]['features']]

    rivers = geoms('river')
    main = max(range(len(rivers)), key=lambda j: rivers[j].area)
    water = unary_union([metric(layers['landuse'], f) for f in layers['landuse']['features']
                         if f['properties'].get('function') == 'Акватории'])
    city = unary_union(geoms('boundary'))
    occupied = unary_union(rivers + geoms('water') + geoms('blocks'))
    gaps = city.intersection(water).difference(occupied)
    missing = [g for g in get_parts(gaps)
               if g.area > 1 and g.distance(rivers[main]) < .001]
    if not missing:
        return layers['river']
    # Добавляем только воду. Кварталы, стоимость земли и число объектов остаются прежними.
    to_ll = Transformer.from_crs(32635, 4326, always_xy=True).transform
    full = unary_union([rivers[main], *missing])
    geom = make_valid(transform(to_ll, full))
    polygons = [part for part in get_parts(geom) if part.geom_type in ('Polygon', 'MultiPolygon')]
    result = unary_union(polygons)
    assert result.is_valid and not result.is_empty
    features = list(layers['river']['features'])
    features[main] = dict(features[main], geometry=mapping(result))
    return dict(type='FeatureCollection', features=features)


def build(direction=None):
    """Пересчитать выбранное направление или весь проект."""
    catalog = read(HERE / 'schemes.json')
    source = ROOT / '01_SOURCE_DATA'
    boundaries = projects(source)
    names, areas = {}, {}
    for f in boundaries['features']:
        p = f['properties']
        i = p['group_id']
        names[i] = p['name']
        g = metric(boundaries, f)
        areas[i] = [g] if g.geom_type == 'Polygon' else [Polygon(line.coords) for line in g.geoms]
    by_state, districts = {}, {}
    for state in STATES:
        layers = {}
        for path in sorted((source / state).glob('*/*.geojson')):
            layer = read(path)
            layer['features'] = [f for f in layer['features'] if f['geometry']]
            layers[path.stem] = layer
        # Дубль МФЦ в исходных данных не учитывается повторно.
        if layers['recruitment']['features'] == layers['mfz']['features']:
            layers['recruitment']['features'] = []
        services = {p.stem for p in (source/state/'services').glob('*.geojson')} - {'forest','farmland'}
        districts[state] = spatial(layers, services, areas)
        save(MAPS / 'master_plan' / state / 'river_display.geojson', display_river(layers))
        by_state[state] = layers
    paths = []
    for scheme in catalog['schemes']:
        key = scheme['id']
        group = scheme.get('category','master_plan')
        folder = MAPS / ('master_plan' if key=='master_plan' else f'proposal/{group}/{key}')
        if group != 'master_plan':
            paths.append(folder.relative_to(MAPS/'proposal').as_posix())
        if direction and direction != group:
            continue
        config = {k: scheme[k] for k in ('id','title','category','layers') if k in scheme}
        # Имена слоёв разрешаются относительно 01_SOURCE_DATA в дашборде.
        if 'recruitment' in config['layers']:
            config['skipDuplicate'] = [s for s in STATES if not by_state[s]['recruitment']['features']]
        save(folder/'config.json', config)
        result = {}
        for state, layers in by_state.items():
            if key == 'master_plan':
                result[state] = {m: indicators(scheme,layers,districts[state],names,services,state,m)
                                 for m in ('all','base','services')}
            else:
                result[state] = indicators(scheme,layers,districts[state],names,services,state)
            # FID кварталов повторяются. Массивы следуют порядку объектов с геометрией.
            if key == 'block_structure':
                result[state]['counts'] = [f['properties']['serviceCount'] for f in layers['blocks']['features']]
            if key == 'road_network':
                added = []
                if state == 'masterplan':
                    roads = by_state['existing']['roads']
                    corridor = unary_union([metric(roads, f) for f in roads['features']]).buffer(1)
                    added = [i for i,f in enumerate(layers['roads']['features'])
                             if not corridor.covers(metric(layers['roads'], f))]
                result[state]['newRoads'] = added
                result[state]['metrics']['Новые участки дорог'] = num(len(added))
        save(folder/'indicators.json',result)
        print(key)
    if direction != 'master_plan':
        save(MAPS/'proposal/catalog.json',dict(categories=catalog['categories'],maps=paths))
    refresh_offline()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='Обновить только автономный снимок')
    if parser.parse_args().offline:
        refresh_offline()
    else:
        build()
