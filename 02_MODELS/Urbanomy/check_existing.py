"""Проверка изоляции существующего положения в копии без проектных исходников."""
from pathlib import Path
import tempfile
import shutil
import sys
import subprocess
from urbanomy_all import MODEL, INPUT, MAPS, RESULTS, KEYS, read, features, rings, require

def check(root,refresh=False):
    with tempfile.TemporaryDirectory() as temp:
        t=Path(temp)
        for folder in (Path('01_SOURCE_DATA/existing'),INPUT/'existing'):
            shutil.copytree(root/folder,t/folder)
        for p in (INPUT/'rates.json',INPUT/'schemes.json',MODEL/'prepare_grid.py',
                  MODEL/'urbanomy_all.py',MODEL/'compare.py'):
            shutil.copyfile(root/p,t/p)
        if refresh:
            for name in ('spatial.csv','forecast.geojson'):(t/INPUT/'existing'/name).unlink()
            subprocess.run([sys.executable,'-B',str(MODEL/'prepare_grid.py'),'existing'],cwd=t,check=True)
        cmd="import sys;sys.path.insert(0,'02_MODELS/Urbanomy');from compare import calculate;from pathlib import Path;calculate(Path.cwd(),'existing')"
        subprocess.run([sys.executable,'-B','-c',cmd],cwd=t,check=True)
        files=list((t/MAPS).rglob('*.geojson'))+list((t/RESULTS/'existing').glob('*'))
        require(len(files)==14,'Количество файлов')
        for p in files:
            require(p.read_bytes()==(root/p.relative_to(t)).read_bytes(),str(p.relative_to(t)))
            require(not any(token in p.read_text(encoding='utf-8').lower() for token in
                        ('masterplan','проект','мастер-план','own_rub','new_','incoming_','group','added',
                         'delta','increment','growth')),str(p.relative_to(t)))
        current=set(range(1,129))
        original=features(read(t/INPUT/'existing/forecast.geojson'),current)
        for key in KEYS:
            folder=t/MAPS/key/'existing'
            cfg=read(root/MAPS/key/'config.json')
            require(all('path' not in layer and layer['files']['existing'].startswith('existing/')
                        for layer in cfg['layers']),'Общие слои')
            polygons=features(read(folder/'result.geojson'),current)
            bounds=features(read(folder/'boundaries.geojson'),current)
            for i,f in polygons.items():
                require(f['geometry']==original[i]['geometry'] and
                        bounds[i]['geometry']['coordinates']==list(rings(f['geometry'])),f'{key} № {i}')
            require(read(t/RESULTS/'existing/indicators.json')[key]==read(root/MAPS/key/'indicators.json')['existing'],key)
        print('Сборка без проектных файлов совпадает. Проверены 14 файлов и 5 панелей.')

if __name__=='__main__':
    check(Path(__file__).resolve().parents[2],'--gis' in sys.argv)
