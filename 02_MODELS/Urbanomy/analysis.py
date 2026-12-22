"""Ивангород. Входные слои, сценарные прогнозы и денежные потоки."""
import json
from pathlib import Path
from collections import Counter
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely as sh
from scipy.spatial.distance import cdist

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE/'results'
SRC = ROOT/'01_SOURCE_DATA'
MAP = ROOT/'03_MAPS/libraries/Urbanomy'
from urbanomy_portable.compat import get_strelka_morphotypes, calculate_distance_matrix, area_accessibility
from urbanomy_portable.land_price_estimation import LandPriceEstimator
from urbanomy_portable.constants import ORIGINAL_FEATURES, RADIUS_LIST, ACCESSIBILITY_SPEED
from urbanomy_portable.rates import DEFAULT_BENCHMARKS_RU, DEFAULT_DISCOUNT_RATE
from urbanomy_portable.utils_metrics import make_cashflow, npv, irr, payback_period
from local_cbm import LocalCBM

STATES = ['existing','masterplan']
USES = list(ORIGINAL_FEATURES[:7])
LABEL = dict(zip(USES+['missing'],['Жильё','Общественно-деловая','Рекреация','Производство',
            'Транспорт','Специальное назначение','Сельское хозяйство','Не определено']))
CODES = {101:0,102:0,103:0,104:0,301:1,302:1,303:1,401:3,402:3,404:3,405:4,
         500:6,502:6,601:2,602:2,605:2,701:5,703:2,800:5}
BENCH = {k.value:dict(v) for k,v in DEFAULT_BENCHMARKS_RU.items()}
RATE = DEFAULT_DISCOUNT_RATE
AUDIT = []
def save(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2 if path.suffix=='.json' else None),encoding='utf8')
def csv(df,name):
    df.to_csv(OUT/(name+'.csv'),encoding='utf-8-sig',index=False,float_format='%.8f')
def read(path):
    j=json.loads(path.read_bytes())
    crs=j.get('crs',{}).get('properties',{}).get('name','OGC:CRS84')
    assert j['type']=='FeatureCollection' and crs.endswith(('32635','3857','CRS84','4326'))
    x=gpd.GeoDataFrame.from_features(j,crs=crs).to_crs(32635)
    assert not x.geometry.isna().any() and not x.is_empty.any() and np.isfinite(x.total_bounds).all()
    bad=int((~x.is_valid).sum())
    if bad: x.geometry=x.geometry.make_valid()
    assert x.is_valid.all() and not x.is_empty.any()
    AUDIT.append(dict(file=path.relative_to(ROOT).as_posix(),crs=crs,features=len(x),
                      repaired=bad,nulls=json.dumps({k:int(n) for k,n in x.isna().sum().items() if n})))
    return x

def load():
    OUT.mkdir(exist_ok=True)
    AUDIT.clear()
    d={}
    change=read(SRC/'masterplan/base/change_boundaries.geojson')
    groups={}
    for row in change.itertuples():
        ids=[int(n) for n in row.rows_v12.split(',')]
        assert len(ids)==row.blocks
        for num in ids:
            assert num not in groups
            groups[num]=row.name
    assert len(groups)==65
    for s in STATES:
        root=SRC/s
        for p in sorted((root/"base").glob("*.geojson")):
            if p.stem not in ("building","blocks","landuse","change_boundaries"): read(p)
        grid,b,z=[read(root/'base'/(k+'.geojson')) for k in ['blocks','building','landuse']]
        assert grid.area.min()>0 and grid.area.sum()-grid.union_all().area<1
        assert not z.CLASSID.isna().any()
        assert set(z.CLASSID%1000)<=set(CODES)|{900,0}
        z['use']=[USES[CODES[n]] if n in CODES else 'missing' for n in z.CLASSID%1000]
        cols=['Is_living','footprint_area','build_floor_area','number_of_floors','living_area','non_living_area','population']
        assert np.isfinite(b[cols]).all().all() and (b[cols]>=0).all().all()
        assert np.allclose(b.footprint_area*b.number_of_floors,b.build_floor_area)
        assert np.allclose(b.area,b.footprint_area,rtol=.001) and (b.living_area<=b.build_floor_area).all()
        b['key']=sh.to_wkb(sh.normalize(b.geometry))
        assert not b.key.duplicated().any()
        b['new']=False if s==STATES[0] else ~b.key.isin(d[STATES[0]][1].key)
        if s==STATES[1]:
            assert set(d[STATES[0]][1].key)<=set(b.key)
        records=[]
        for path in sorted((root/'services').glob('*.geojson')):
            srv=read(path)
            if path.stem=='recruitment' and json.loads(path.read_bytes())['features']==json.loads((path.parent/'mfz.geojson').read_bytes())['features']:
                continue
            if path.stem not in ['forest','farmland']:
                for item in srv.itertuples():
                    records.append((path.stem,item.geometry.representative_point(),getattr(item,'service_name',None)))
        services=gpd.GeoDataFrame(records,columns=['kind','geometry','label'],crs=32635,geometry='geometry')
        assert (b.number_of_floors >= 1).all()
        d[s]=(grid,b,z,services)
    csv(pd.DataFrame(AUDIT),'audit')
    return d,groups

def assign(grid,x):
    pairs=grid.sindex.query(x.geometry.representative_point(),predicate='intersects',sort=True)
    ids=np.full(len(x),-1)
    ids[pairs[0][::-1]]=pairs[1][::-1]
    return ids

def features(grid,inputs,groups):
    _,b,z,services=inputs
    x=grid[['geometry']].copy()
    x['row']=x.index+1
    if groups: x['group']=x.row.map(groups).fillna('Вне перечня')
    x['site_area']=x.area
    i,j=z.sindex.query(grid.geometry,predicate='intersects')
    areas=sh.area(sh.intersection(grid.geometry.values[i],z.geometry.values[j]))
    parts=pd.DataFrame(dict(i=i,use=z.use.to_numpy()[j],area=areas))
    shares=parts.groupby(['i','use']).area.sum().unstack().reindex(index=x.index,columns=USES).fillna(0).div(x.site_area,axis=0)
    assert shares.sum(axis=1).max()<1.001
    x[USES]=shares.clip(0,1)
    x['share']=x[USES].max(axis=1)
    x['unknown']=(1-x[USES].sum(axis=1)).clip(0,1)
    x['land_use']=x[USES].idxmax(axis=1).where(x.share>0,np.nan)
    b=b.copy()
    b['idx']=assign(x,b)
    b['foot']=b.area
    b['weighted']=b.area*b.number_of_floors
    b['profile']=z.use.reindex(assign(z,b)).to_numpy()
    b.loc[b.Is_living==1,'profile']='residential'
    b.loc[(b.Is_living==0)&b.profile.isin(['residential','missing']),'profile']='business'
    b['profile']=b.profile.fillna('business')
    gb=b.groupby('idx')
    for source,dest in [('foot','footprint_area'),('build_floor_area','build_floor_area'),('living_area','living_area'),
                        ('non_living_area','non_living_area'),('population','population'),('new','added')]:
        x[dest]=gb[source].sum().reindex(x.index,fill_value=0)
    x['count']=gb.size().reindex(x.index,fill_value=0)
    x['maximum']=gb.number_of_floors.max().reindex(x.index,fill_value=0)
    x['l']=(gb.weighted.sum()/gb.foot.sum()).reindex(x.index,fill_value=0)
    x['fsi']=x.build_floor_area/x.site_area
    x['gsi']=x.footprint_area/x.site_area
    x['mxi']=x.living_area.div(x.build_floor_area.replace(0,np.nan)).fillna(0)
    x['morphotype']=get_strelka_morphotypes(x[['l','fsi','mxi']]).morphotype
    minutes=calculate_distance_matrix(x[['geometry']])//ACCESSIBILITY_SPEED
    x['area_accessibility']=area_accessibility(minutes,x[['site_area']]).area_accessibility
    services=services.copy()
    services['idx']=assign(grid,services)
    x['services']=services.idx.value_counts().reindex(x.index,fill_value=0)
    pos=np.array([[p.x,p.y] for p in x.centroid])
    dist=cdist(pos,pos)
    x['around']=((dist<=500)&(dist>0)).astype(int)@x.services.to_numpy()
    assert x['count'].sum()+sum(b.idx<0)==len(b)
    return x,b,services

class Model:
    def __init__(self):
        path=HERE/'urbanomy_portable/catboost_land_value_no_services.cbm'
        self.local=LocalCBM(path)
        self.feature_names_=self.local.feature_names_
        self.native=None
        try:
            from catboost import CatBoostRegressor
        except ModuleNotFoundError as e:
            if e.name!='catboost': raise
        else:
            self.native=CatBoostRegressor().load_model(str(path))
    def predict(self,frame):
        y=self.local.predict(frame)
        if self.native is not None:
            ref=self.native.predict(frame[self.native.feature_names_])
            np.testing.assert_allclose(y,ref,rtol=0,atol=1e-8)
            return ref
        return y

def price(x,model):
    est=LandPriceEstimator(model=model,blocks=x)
    y=est.predict_prices(predictions_in_log_scale=True)
    assert (y.land_value>0).all() and np.isfinite(y.land_value).all()
    return y

def experiments(grids,groups,model):
    """Только одна строка меняется. На проектном фоне возвращаем её к базе и меняем знак."""
    summary=[]; pairs=[]
    for s,rev in zip(STATES,STATES[::-1]):
        x=grids[s]
        est=LandPriceEstimator(model=model,blocks=x)
        for num in sorted(groups):
            i=num-1
            alt=x.copy()
            cols=list(ORIGINAL_FEATURES)
            alt.loc[i,cols]=grids[rev].loc[i,cols]
            est._blocks=alt
            other=est.predict().land_value
            without,with_project=(x.land_value,other) if s=='existing' else (other,x.land_value)
            delta=with_project-without
            dist=x.centroid.distance(x.centroid.iloc[i])
            assert (delta[dist>max(RADIUS_LIST)].abs()<.01).all()
            near=(dist<=max(RADIUS_LIST))&(dist>0)
            summary.append(dict(background=s,row=num,group=groups[num],own_rub=delta[i],
                own_pct=100*delta[i]/without[i],neighbors_rub=delta[near].sum(),
                neighbors=int(near.sum()),up=int(sum(near&(delta>.005))),down=int(sum(near&(delta<-.005))),
                total_rub=delta.sum()))
            for k in x.index[near|(dist==0)]:
                pairs.append((s,num,k+1,dist[k],without[k],with_project[k],delta[k],100*delta[k]/without[k]))

        # Совместный сценарий. Сохраняем исходные параметры всех получателей
        # на данном фоне и меняем только кварталы из change_boundaries.
        project = x.row.isin(groups)
        assert project.sum()==len(groups) and x.row.equals(grids[rev].row)
        alt=x.copy()
        alt.loc[project,cols]=grids[rev].loc[project,cols]
        other=price(alt,model).land_value
        without,with_project=(x.land_value,other) if s=='existing' else (other,x.land_value)
        x['without_project']=without.where(~project)
        x['with_project']=with_project.where(~project)
        x['impact']=x.with_project-x.without_project
        x['impact_pct']=100*x.impact/x.without_project
        assert np.isfinite(x.loc[~project,'impact_pct']).all()
    result=pd.DataFrame(summary)
    csv(result,'effects')
    csv(pd.DataFrame(pairs,columns=['background','source_row','recipient_row','distance_m','without_rub','with_rub','delta_rub','delta_pct']),'neighbors')
    return result

def finance(b,profile=None,discount=RATE,full=False):
    bench=BENCH if profile is None else profile
    cash=np.zeros(1)
    capex=0.
    for kind,group in b.groupby('profile'):
        p=bench[kind].copy()
        p['built_area']=group.build_floor_area.sum()
        capex+=p['built_area']*p['cost_build']
        if not full:
            if 'price_sale' in p: p['price_sale']*=group.living_area.sum()/p['built_area']
            else: p['rent_share']=0.0
        cf=make_cashflow(kind,group.foot.sum(),p)
        if len(cf)>len(cash): cash=np.pad(cash,(0,len(cf)-len(cash)))
        cash[:len(cf)]+=cf
    if not capex: return dict(capex=0,net=0,npv=0,irr=None,roi=None,payback=None,dpp=None),cash
    assert np.isclose(-cash[:3].sum(),capex)
    return dict(capex=capex,net=cash.sum(),npv=npv(discount,cash),irr=irr(cash.tolist()) if cash.max()>0 else None,
                roi=cash.sum()/capex,payback=payback_period(0,cash),dpp=payback_period(discount,cash)),cash

def estimates(blocks,buildings,services,groups):
    rows=[]; flows=[]; evidence={}
    for s in STATES:
        x,b,v=blocks[s],buildings[s],services[s]
        scope=x.row.isin(groups)
        evidence[s]={}
        for name,keep in [('65 кварталов',scope)]+[(g,x.group==g) for g in dict.fromkeys(groups.values())]:
            idx=x.index[keep]
            a=b[b.idx.isin(idx)]
            srv=v[v.idx.isin(idx)]
            evidence[s][name]=dict(buildings=len(a),housing=int(a.Is_living.sum()),living_m2=round(a.living_area.sum()),
                gfa_m2=round(a.build_floor_area.sum()),services=dict(sorted(Counter(srv.kind).items())))
            for case,part in [('stock',a),('new',a[a.new])]:
                met,flow=finance(part)
                upper,_=finance(part,full=True)
                met.update({'full_'+k:v for k,v in upper.items()})
                rows.append(dict(scenario=s,area=name,case=case,buildings=len(part),gfa=part.build_floor_area.sum(),**met))
                flows.extend((s,name,case,t,n,n/(1+RATE)**t) for t,n in enumerate(flow))
        metrics=pd.DataFrame([finance(b[b.idx==i])[0] for i in x.index])
        x[metrics.columns]=metrics
        additional=pd.DataFrame([finance(b[b.new & (b.idx==i)])[0] for i in x.index])
        x['increment']=additional.capex
        for key in ('net','npv','irr','roi','payback','dpp'):
            x['new_'+key]=additional[key]
    csv(pd.DataFrame(rows),'finance')
    csv(pd.DataFrame(flows,columns=['scenario','area','case','t','cash_rub','pv_rub']),'cashflows')
    save(OUT/'evidence.json',evidence)
    save(OUT/'rates.json',dict(discount=RATE,profiles=BENCH))
    return pd.DataFrame(rows),evidence




