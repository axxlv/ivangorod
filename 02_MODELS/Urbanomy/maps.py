"""Архивный экспорт 65 кварталов. Текущий экспорт 192 кварталов находится в urbanomy_all.py."""
from analysis import *
BLUE=['#ebf2e7','#aad8cc','#5fa9a6','#296e80','#273c62']
DIV=['#963e40','#d98060','#dedbd1','#69b3a5','#146d70']
def fmt(x,d=1):
    if pd.isna(x): return '—'
    return f'{x:,.{d}f}'.replace(',',' ').replace('.',',')
def money(x):
    return fmt(x/1e6,2)+' млн ₽'
def pct(v):
    return fmt(100*v)+' %'
def years(v):
    return fmt(v,2)+' г.' if pd.notna(v) else 'не достигнут'
def bins(v,limits,labels,colors):
    return [labels[np.searchsorted(limits,x,side='left')] for x in v],dict(zip(labels,colors,strict=True))
def write_map(key,title,layer,x,s,classes,palette,props,metrics,note):
    folder=MAP/key
    files={state:state+'/result.geojson' for state in STATES}
    fields={'row':'Квартал №','group':'Территория'}
    g=x[['geometry','row','group']].copy().to_crs(4326)
    g.geometry=g.geometry.make_valid(method='structure',keep_collapsed=False)
    assert g.geom_type.isin(['Polygon','MultiPolygon']).all()
    g['class']=classes
    for name,(label,values) in props.items():
        fields[name]=label
        g[name]=values
    assert set(classes)<=set(palette) and g.is_valid.all() and g.row.is_unique
    obj=json.loads(g.to_json(drop_id=True,na='null'))
    save(folder/files[s],obj)
    config=dict(id='urbanomy_'+key,title=title,layers=[dict(id='urbanomy_'+key+'_layer',
        title=layer,files=files,field='class',colors=palette,fields=fields)])
    if s==STATES[0]:
        save(folder/'config.json',config)
        ind={}
    else:
        assert config==json.loads((folder/'config.json').read_bytes())
        ind=json.loads((folder/'indicators.json').read_bytes())
    ind[s]=dict(metrics=metrics,text=note)
    save(folder/'indicators.json',ind)

def export(blocks,groups,fin,effects,review):
    scope=blocks['masterplan'].row.isin(groups)
    base=blocks['existing'].loc[scope]
    keys=['value','form','finance','strategy','effects','example19']
    for s in STATES:
        a=blocks[s]
        x=a.loc[scope].copy()
        e=effects.loc[effects.background==s].set_index('row')
        f=fin[(fin.scenario==s)&(fin.area=='65 кварталов')].set_index('case')
        r=review[s]
        city=r['65 кварталов']
        before=s==STATES[0]
        gfa=x.build_floor_area.sum()
        foot=x.footprint_area.sum()
        value=x.land_value.sum()
        area=x.site_area.sum()
        diff=value-base.land_value.sum()
        x['estimated_gain']=x.land_value-base.land_value
        x['score']=x.group.map(lambda k:r[k]['score'])
        for key in ['own_rub','neighbors_rub','own_pct']:
            x[key]=x.row.map(e[key])
        csv(x.drop(columns='geometry'),s)
        classes,palette=bins(x.land_value_per_sqm,[1000,2000,3000,5000],
              ['До 1 тыс. ₽/м²','1–2 тыс. ₽/м²','2–3 тыс. ₽/м²','3–5 тыс. ₽/м²','Свыше 5 тыс. ₽/м²'],BLUE)
        write_map('value','Стоимость земли','Прогноз Urbanomy',x,s,classes,palette,dict(
          area=('Земля, га',(x.site_area/1e4).round(2)),price=('Цена, ₽/м²',x.land_value_per_sqm.round(0)),
          total=('Стоимость, млн ₽',(x.land_value/1e6).round(2)),delta=('К базе, млн ₽',(x.estimated_gain/1e6).round(2)),
          function_ru=('Основная зона',x.land_use.fillna('missing').map(LABEL)),services=('Сервисов',x.services),
          around=('У соседей до 500 м',x.around)),{'Кварталы':'65 · '+fmt(area/1e4,2)+' га','Земля':money(value),
          'На 1 м²':fmt(value/area,0)+' ₽','Изменение':'База' if before else money(diff)},
          'Текущая застройка на границах мастер-плана. Модель не откалибрована по местным сделкам.' if before else
          'Изменение по тем же границам составило '+pct(diff/base.land_value.sum())+'. Это прогноз модели, не выручка от продаж.')
        classes,palette=bins(x.l,[0,1.01,3.001,5.001],['Нет зданий','До 1 этажа','Свыше 1 до 3','Свыше 3 до 5','Более 5 этажей'],['#dddcd5']+BLUE[1:])
        mixes=[' · '.join(LABEL[k]+' '+pct(t[k]) for k in USES if t[k]>=.005) or 'Нет данных' for _,t in x.iterrows()]
        write_map('form','Этажность и использование','Застройка',x,s,classes,palette,dict(
          n=('Здания',x['count']),level=('Этажей в среднем',x.l.where(x['count']>0).round(2)),
          mx=('Максимум этажей',x.maximum.where(x['count']>0)),foot=('Пятно, м²',x.footprint_area.round(0)),
          gfa=('Все этажи, м²',x.build_floor_area.round(0)),mxi=('Жильё, %',(100*x.mxi.where(x['count']>0)).round(1)),
          uses=('Зоны',mixes)),{'Здания':str(x['count'].sum()),'Этажность':fmt(np.average(x.l,weights=x.footprint_area),2),
          'Пятно застройки':fmt(foot/1e4,2)+' га','Площадь этажей':fmt(gfa,0)+' м²','Доля жилья':pct(x.living_area.sum()/gfa)},
          'Этажность взвешена по пятну застройки. Доля жилья рассчитана по общей площади этажей.' if before else
          'Добавлено '+str(x.added.sum())+' зданий. Прирост площади этажей составил '+fmt(gfa-base.build_floor_area.sum(),0)+' м².')
        classes,palette=bins(x.capex/1e6,[0,100,300,800],['Нет зданий','До 100 млн ₽','100–300 млн ₽','300–800 млн ₽','Свыше 800 млн ₽'],['#dcdcd7']+BLUE[1:])
        z=f.loc['stock' if before else 'new']
        write_map('finance','Вложения в застройку','Воспроизводство фонда',x,s,classes,palette,dict(
          cap=('Весь фонд, млн ₽',(x.capex/1e6).round(2)),new=('Новые здания, млн ₽',(x.increment/1e6).round(2)),
          n=('NPV фонда, млн ₽',(x.npv/1e6).round(2)),rate=('IRR фонда, %',(100*x.irr).round(1)),
          ret=('ROI фонда, %',(100*x.roi).round(1)),pp=('Возврат, лет',x.payback.round(2))),
          {'Весь фонд':money(f.loc['stock','capex']),'Новые здания':money(f.loc['new','capex']),
           'NPV при 18 %':money(z.npv),'IRR':pct(z.irr),'Простая окупаемость':years(z.payback)},
          ('Показатели для условного строительства существующего фонда заново. ' if before else
           'NPV, IRR и срок в панели относятся к 216 новым зданиям. Цвет и карточка описывают весь фонд. ')+
          'Доход только от жилья. Земля и сети не включены.')
        classes,palette=bins(x.score,[.0,.25,.5,.75],['0 баллов','До 25','Свыше 25 до 50','Свыше 50 до 75','Свыше 75'],BLUE)
        write_map('strategy','Цель развития','Оценка территории',x,s,classes,palette,dict(
          score=('Территория, из 100',(x.score*100).round(1)),
          details=('Три оценки из 4',x.group.map(lambda k:' / '.join(map(str,r[k]['criteria'].values())))),
          note=('Основание',x.group.map(lambda k:r[k]['note']))),
          {'Общая оценка':fmt(100*city['score'],0)+' / 100',**{k:str(v)+' / 4' for k,v in city['criteria'].items()}},
          'Оценка ChatGPT по данным 65 кварталов. '+city['note'])
        classes,palette=bins(x.neighbors_rub/1e6,[-10,-.000000005,.000000005,10],
          ['Потери от 10 млн ₽','Потери до 10 млн ₽','Без изменений','Рост до 10 млн ₽','Рост свыше 10 млн ₽'],DIV)
        write_map('effects','Влияние на соседей','Изменяемый квартал',x,s,classes,palette,dict(
          own=('Внутри, млн ₽',(x.own_rub/1e6).round(3)),percent=('Внутри, %',x.own_pct.round(2)),
          near=('У соседей, млн ₽',(x.neighbors_rub/1e6).round(3)),up=('С ростом',x.row.map(e.up)),down=('Со снижением',x.row.map(e.down))),
          {'Одиночных изменений':'65','Радиус':'до 3 км','Суммарный рост у соседей':str(sum(e.neighbors_rub>.005))+' из 65',
           'Суммарное снижение':str(sum(e.neighbors_rub<-.005))+' из 65'},
          ('Меняем один квартал в существующем городе. ' if before else 'Сравниваем проект с вариантом без изменения выбранного квартала. ')+
          'Цвет показывает суммарное влияние на соседей. Эффекты разных экспериментов нельзя складывать.')
        classes,palette=bins(a.impact/1e6,[-1,-.000000005,.000000005,1],['Потери от 1 млн ₽','Потери до 1 млн ₽','Без изменений','Рост до 1 млн ₽','Рост свыше 1 млн ₽'],DIV)
        classes[18]='Квартал № 19'
        palette[classes[18]]='#403966'
        z=e.loc[19]
        write_map('example19','Детский сад · квартал 19','Эффект квартала 19',a,s,classes,palette,dict(
          dist=('До квартала, м',a.dist.round(0)),low=('Без проекта № 19, млн ₽',(a.without19/1e6).round(2)),
          high=('С проектом № 19, млн ₽',(a.with19/1e6).round(2)),delta=('Разница, млн ₽',(a.impact/1e6).round(3)),
          pct=('Разница, %',a.impact_pct.round(2))),{'В квартале':money(z.own_rub),'У соседей':money(z.neighbors_rub),
          'С ростом':str(z.up),'Со снижением':str(z.down)},'Изолированный эффект застройки квартала с детским садом на 154 места. '+(
          'Остальной город сохранён в текущем виде.' if before else 'Все остальные изменения мастер-плана уже учтены.'))
    path=MAP/'catalog.json'
    catalog=json.loads(path.read_bytes())
    for k in keys:
        if k not in catalog['maps']: catalog['maps'].append(k)
    save(path,catalog)
    validate(keys)

def validate(keys):
    ids=[]
    for f in ROOT.glob('03_MAPS/**/config.json'):
        ids.append(json.loads(f.read_bytes())['id'])
    assert len(ids)==len(set(ids))
    for k in keys:
        folder=MAP/k
        layer=json.loads((folder/'config.json').read_bytes())['layers'][0]
        for s,path in layer['files'].items():
            data=json.loads((folder/path).read_bytes())
            assert data['type']=='FeatureCollection' and len(data['features'])==(192 if k=='example19' else 65)
            frame=gpd.GeoDataFrame.from_features(data,crs=4326)
            assert frame.is_valid.all() and not frame.is_empty.any() and set(frame['class'])<=set(layer['colors'])
            assert frame.row.is_unique and frame.total_bounds[0]>27 and frame.total_bounds[2]<30
            assert frame.total_bounds[1]>58 and frame.total_bounds[3]<61
            assert json.loads((folder/'indicators.json').read_bytes())[s]['metrics']
    print('Проверено схем:',len(keys),'• Все классы, границы и ссылки корректны.')


