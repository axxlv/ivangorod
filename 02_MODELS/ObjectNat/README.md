# ObjectNat · расчёты

- Python: 3.12.9 (блокноты рассчитаны на 3.11–3.14).
- Зависимости: `requirements.txt` (версии взяты из ячеек установки в самих блокнотах: ObjectNat 2.1.0, iduedu[io] 2.2.0, folium 0.19.x, ipywidgets 8.x, mapclassify 2.8.x, matplotlib 3.10.x).

## Активация

Из этой папки в PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m ipykernel install --user --name objectnat --display-name "ObjectNat (.venv)"
```

В VS Code выберите ядро **ObjectNat (.venv)**. Переустановка зависимостей:

```powershell
python -m pip install -r requirements.txt
```

## Данные

`prepare_data.py` копирует исходники из `01_SOURCE_DATA` в `data/source/<scenario>/{base,services}` и готовит слои в `data/prepared/<scenario>/`. Исходники не изменяются. Все подготовленные слои приведены к EPSG:32635; GeoJSON-граница записана в WGS84. Сводка по файлам, исходным CRS, числам объектов и пропускам — в `data/manifest.json`.

```powershell
python prepare_data.py
```

Структура `data/prepared/<scenario>/`: `buildings.parquet`, `services.parquet` (с полем `service_type`), `boundary.geojson` и подпапки `base/`, `services/` с каждым слоем отдельно. `ID` сервиса — «тип : номер строки исходного файла», потому что `service_id` в источнике повторяется.

**Отбор категорий.** `prepare_data.py` проверяет каждую из 71 категорий сервисов по числу объектов, координатам (в WGS84) и всем атрибутам. Результат — `data/services_comparison.json`: 35 категорий меняются между `existing` и `masterplan`, 36 не меняются. Активные слои (`data/source/`, `data/prepared/`) содержат только 35 меняющихся категорий; 36 неизменённых перенесены в `data/archive/services/<scenario>/` (GeoJSON и Parquet).

**Два геоджисона по сценариям.** Вместо одного общего файла создаются два независимых FeatureCollection в WGS84:

- `data/services/existing/services.geojson` — сервисы, существующие сейчас: 170 объектов;
- `data/services/masterplan/services.geojson` — сервисы проекта, включая добавленные: 391 объект.

В каждом записаны поля исходных слоёв плюс `service_type` и `source_file`, уникальный `id` вида `категория:строка`. Файлы между собой не объединяются; поле `scenario` в них не добавляется — сценарий задаётся папкой.

## Локальный запуск блокнотов

Пути относительные: корень проекта ищется по `AGENTS.md` и `01_SOURCE_DATA/`, входные слои читаются из `data/prepared/`, промежуточные файлы (граф, распаковка ZIP, экспорт) пишутся в `_work/`. Папка `_work/` и `.venv/` в Git не попадают.

Порядок ячеек:

1. `00_iduedu_urban_graphs.ipynb` — строит граф и OD-матрицу по подготовленным слоям, сохраняет `_work/objectnat_bundle.zip`. Переменная `SCENARIO` принимает `existing` или `masterplan`; от неё зависят граница, здания и сервисы.
2. `01_objectnat_coverage.ipynb` — зоны охвата, читает комплект из `_work/`.
3. `02_objectnat_isochrones.ipynb` — изохроны, читает комплект из `_work/`, точки по умолчанию — `data/prepared/<scenario>/services/school.parquet`.
4. `03_objectnat_provision.ipynb` — обеспеченность.

Расстояния и площади считаются в метрах в EPSG:32635; экспорт GeoJSON — в WGS84.

Ограничение исходных данных: в `01_SOURCE_DATA` у сервисов есть `capacity`, но у зданий нет колонок `demand_*`. Блокнот 03 не выдумывает спрос и явно сообщает об этом — слой спроса нужно подготовить отдельно.

Ядро зарегистрировано локально: `ObjectNat (.venv)`.

## Результат блокнота 00

Граф не скачивался через Overpass: использован готовый интермодальный граф из `IVANGOROD_OBJECTNAT/data/processed/graph/graph.urbangraph` (iduedu 2.2.0, пешеходные рёбра + автобусы, EPSG:32635). К нему подключены **наши** здания и сервисы из `data/prepared/<scenario>/`, граница — наша `boundary.geojson`. Параметры: intermodal, simplify=True, clip_by_territory=True, keep_largest=False, walk_speed=5 км/ч, только автобус, max_projection_m=500, od_limit=0 (без отсечки).

Для каждого сценария собраны два комплекта:

- `_work/<scenario>/objectnat_bundle_time.zip` — OD в минутах (`time_min`);
- `_work/<scenario>/objectnat_bundle_distance.zip` — OD в метрах (`length_meter`).

Подключено: existing — 1077 зданий и 167 сервисов, masterplan — 1293 здания и 388 сервисов; по 3 сервиса в каждом сценарии не подключены к графу (сохранены в `services_unconnected.parquet` в архиве). OD-матрицы имеют размеры 1077×167 и 1293×388, отсечка не задана.

### Блокнот 01 — зоны охвата

Запущен для обоих сценариев с `COVERAGE_BY="время"`, `LIMIT_VALUE=15` мин, `STEP_VALUE=5` мин, `GRAPH_GEOMETRY="voronoi"`, `STEPPED_GEOMETRY="separate"`, `RADIUS_M=800` м; граница — наша `boundary.geojson`, услуги — все категории из комплекта. Результаты: `_work/<scenario>/objectnat_coverage_export_<scenario>.zip`.

| Сценарий | Зоны по графу | Пошаговые (0/5/10/15 мин) | Радиус 800 м |
|---|---|---|---|
| existing | 151 | 32 | 5432 |
| masterplan | 263 | 33 | 6013 |

Все слои валидны, записаны в WGS84. Проверка геометрии сервисов расширена: в дополнение к `Point` допустимы `MultiPoint`, `Polygon`, `MultiPolygon` — они есть в исходных категориях (лес, парки и др.).

### Блокнот 02 — изохроны

Запущен для обоих сценариев: все три варианта, `ACCESSIBILITY_BY="расстояние"`, `LIMIT_VALUE=20` м, `STEP_VALUE=4` м, граница наша. Результаты: `_work/<scenario>/objectnat_isochrones_results_<scenario>.zip`.

| Сценарий | Исходные точки | По улицам | Радиусные | Пошаговые |
|---|---|---|---|---|
| existing | 2 | 1 | 2 | 1 ( dist 16 м ) |
| masterplan | 7 | 1 | 7 | 1 ( dist 16 м ) |

При лимите 20 м ObjectNat 2.1.0 формирует маску-`GeometryCollection`, которую geopandas 1.2 не принимает; в драйвере запуска маска приводится к полигонам. Геометрии точек `MultiPoint` с одной точкой приведены к `Point` без изменения координат. Все слои валидны и записаны в WGS84.

### Блокнот 03 — обеспеченность

Запущен для обоих сценариев и двух услуг: детский сад и школа. Матрица — из distance-комплекта (метры), порог 500 м, спрос посчитан как `round(population * коэффициент)`: 0.10 для детского сада и 0.118 для школы.

| Сценарий | Услуга | Сервисов | Связей | Спрос | Обеспечено | Остаток |
|---|---|---|---|---|---|---|
| existing | детский сад | 3 | 88 | 871 | 391 | 329 |
| existing | школа | 2 | 145 | 1057 | 172 | 101 |
| masterplan | детский сад | 11 | 214 | 1627 | 951 | 533 |
| masterplan | школа | 7 | 334 | 1968 | 498 | 193 |

Результаты: `_work/<scenario>/objectnat_provision_export_<kindergarten|school>_<scenario>.zip`. Все слои валидны, в WGS84; метаданные подтверждают вес OD `length_meter`, порог 500 м и отсутствие отсечки. Остаток спроса может не совпадать с «спрос минус обеспечено» из-за округления и ограничений вместимости — значения взяты из экспорта без пересчёта.

## Загруженные карты

В `03_MAPS/libraries/ObjectNat/` в `catalog.json` записаны четыре активные карты:

- `coverage` — зоны охвата (3 слоя: по графу, пошаговые, радиус);
- `isochrones` — изохроны от школ (расстояние 20 м, шаг 4 м) **удалена из каталога** по просьбе; файлы остаются в папке, но на дашборде не отображается;
- `provision` — обеспеченность детского сада и школы (4 слоя: здания и объекты по каждой услуге). В папке карты добавлены `indicators.json`, `comparison.json`, `comparison.md` — таблица обеспеченности местами по обоим сценариям;
- `street_accessibility` — доступность по уличной сети за 15 минут от школ (1 слой, 2 зоны в existing и 7 в masterplan);
- `stepped_accessibility` — пошаговая доступность 0-5-10-15 мин от **всех объектов услуг** (38 зон в каждом сценарии). В папке карты лежат `indicators.json`, `comparison.json` и `comparison.md` — таблица сравнения площадей сценариев по порогам.

Для `stepped_accessibility` пересчитан блокнот 02: только `RUN_STEPPED_ISOCHRONE`, `ACCESSIBILITY_BY="время"`, `LIMIT_VALUE=15`, `STEP_VALUE=5`, граница наша. Источники — все объекты услуг (`data/prepared/<scenario>/services.parquet`, 170 / 391); площадные категории приведены к представительным точкам для привязки к графу. Площади посчитаны в EPSG:32635: 0 мин — 1.827 / 2.086 км², 5 мин — 4.560 / 6.974 км², 10 мин — 2.360 / 1.977 км², 15 мин — 1.922 / 1.655 км² (existing / masterplan).

Для `street_accessibility` пересчитан блокнот 02: только `RUN_WAYS_ISOCHRONE`, `ACCESSIBILITY_BY="время"`, `LIMIT_VALUE=15` мин, шаг 4 мин, граница наша. Результаты `_work/<scenario>/objectnat_isochrones_ways_time_<scenario>.zip`; прежние изохроны по расстоянию 20 м сохранены под старыми именами. Экспорт GeoJSON восстанавливает валидность геометрий через `make_valid` (самопересечения буферов ObjectNat).

У каждой карты есть `config.json`, обе стороны `existing/` и `masterplan/`. Панель показателей включена у `provision` и `stepped_accessibility`; у `coverage` и `street_accessibility` отключена (`"indicators": false`). Исходники, интерфейс и чужие карты не менялись.

На картах `coverage`, `stepped_accessibility` и `street_accessibility` добавлены слои самих сервисов по 8 тематическим группам: здравоохранение, образование, транспорт, торговля и услуги, общественное питание, культура/спорт/отдых, коммунальное хозяйство, прочие. Для каждой группы есть файл `existing|masterplan/service_<group>.geojson`; при наведении на точку показывается `service_name`. Площадные категории приведены к представительной точке.

Две карты с пошаговыми зонами **не одинаковы**, хотя используют одинаковые пороги 0/5/10/15 мин и все объекты услуг. Слой `coverage/stepped.geojson` получен методом `get_stepped_graph_coverage` (охват вокруг сервисов, поиск в обратном направлении), слой `stepped_accessibility/result.geojson` — методом `get_stepped_graph_isochrones` (изохроны от точек по направлению рёбер). Число объектов: 32/33 против 38/38; площади union: 9.647/11.689 против 10.670/12.692 км². Геометрия `coverage` целиком лежит внутри `stepped_accessibility`, но не совпадает с ней.
