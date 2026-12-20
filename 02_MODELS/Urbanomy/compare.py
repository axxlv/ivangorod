"""Каждая сторона собирается на собственных исходных границах."""
import math, csv, hashlib
from collections import defaultdict
from pathlib import Path
from urbanomy_all import (STATES, SIZE, INPUT, NAMES, RESULTS, MAPS, rows, index, num, require,
                         read, write, encode, neighbor_info, fmt, render)
def table(path,items):
    data=list(items)
    columns=list(dict.fromkeys(k for row in data for k in row))
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns)
        writer.writeheader()
        writer.writerows(data)

def money_flow(row,areas,rates):
    """Режим исходного расчёта. Выручка только по жилой площади."""
    flow=[0.0]*18
    capex=0.
    for k in NAMES:
        size=num(areas,k)
        if not size:continue
        p=rates['profiles'][k]
        cost=size*p['cost_build']
        n=p['construction_years']
        h=p.get('sale_years',p.get('rent_years'))
        capex+=cost
        for t in range(n):flow[t]-=cost/n
        proceeds=p.get('price_sale',0)*num(row,'living_area')
        for t in range(n,n+h):flow[t]+=proceeds/h-size*p['opex_rate']
    def npv(rate):
        return math.fsum(v/(1+rate)**t for t,v in enumerate(flow))
    def pp(rate):
        total=0.
        for t,cf in enumerate(flow):
            add=cf/(1+rate)**t
            if total+add>=0 and add>0:return t-total/add
            total+=add
    irr=None
    if sum(flow)>0:
        lo,hi=0.,10.
        require(npv(hi)<0,"Не определена верхняя граница IRR")
        for _ in range(80):
            x=(lo+hi)/2
            if npv(x)>0:lo=x
            else:hi=x
        irr=(lo+hi)/2
    return dict(capex=capex,net=sum(flow),npv=npv(rates['discount']),irr=irr,
                roi=sum(flow)/capex if capex else None,payback=pp(0),dpp=pp(rates['discount'])),flow


def experiments(folder, data, distances):
    """Только опыты на фоне полного мастер-плана."""
    ids={i for i,v in data.items() if v['group']!='Вне перечня'}
    tests=index(rows(folder/'effects.csv'),lambda v:v['row'],ids)
    require(len(ids)==65,'Ожидалось 65 опытов')
    pairs=defaultdict(dict)
    incoming=defaultdict(list)
    for v in rows(folder/'neighbors.csv'):
        i,j=int(v['source_row']),int(v['recipient_row'])
        require(v['background']=='masterplan' and i in ids and j in data and j not in pairs[i],'Пара')
        d=num(v,'distance_m')
        amount=num(v,'delta_rub')
        require(abs(distances[i][j]-d)<.01 and d<=3000.00001,'Расстояние')
        require(abs(num(v,'with_rub')-num(data[j],'land_value'))<.01,'Цена с изменением')
        require(abs(num(v,'with_rub')-num(v,'without_rub')-amount)<.01,'Изменение цены')
        pairs[i][j]=amount
        if i!=j:incoming[j].append((i,amount,num(v,'delta_pct'),d))
    for i,t in tests.items():
        require(t['background']=='masterplan' and t['group']==data[i]['group'],'Фон опыта')
        require(set(pairs[i])=={j for j in data if distances[i][j]<=3000},'Неполный опыт')
        require(abs(math.fsum(pairs[i].values())-num(t,'total_rub'))<.01 and
                abs(pairs[i][i]-num(t,'own_rub'))<.01 and
                abs(math.fsum(pairs[i].values())-pairs[i][i]-num(t,'neighbors_rub'))<.01,'Итог опыта')
        for k in ('own_rub','own_pct','neighbors_rub','neighbors','up','down'):
            data[i][k]=num(t,k)
    for i,row in data.items():
        row.update({'incoming_'+k:v for k,v in neighbor_info(incoming[i]).items()})

def calculate(root,state):
    from prepare_grid import signature
    folder=root/INPUT/state
    dest=root/RESULTS/state
    dest.mkdir(parents=True,exist_ok=True)
    require(signature(root,state)==read(folder/'checks.json'),'Изменена версия исходных данных '+state)
    ids=set(range(1,SIZE[state]+1))
    data=index(rows(folder/'forecast.csv'),lambda v:v['row'],ids)
    spatial=index(rows(folder/'spatial.csv'),lambda v:v['row'],ids)
    rates=read(root/INPUT/'rates.json')
    coords={i:(num(v,'easting'),num(v,'northing')) for i,v in spatial.items()}
    distance={i:{j:math.dist(coords[i],coords[j]) for j in data} for i in data}
    flow_rows=[]
    plan=state=='masterplan'
    for i,row in data.items():
        near=[j for j,d in distance[i].items() if i!=j and d<=3000]
        row['count3']=len(near)
        row['value3']=math.fsum(num(data[j],'land_value') for j in near)
        require(sum(num(data[j],'services') for j in near if distance[i][j]<=500)==num(row,'around'),'Окружение')
        require(abs(sum(num(spatial[i],k) for k in NAMES)-num(row,'build_floor_area'))<.01,'Площадь этажей')
        metrics,flow=money_flow(row,spatial[i],rates)
        row.update(metrics)
        if plan:
            added={k:num(spatial[i],'new_'+k) for k in (*NAMES,'living_area')}
            fresh,new_flow=money_flow(added,added,rates)
            row.update({'new_'+k:v for k,v in fresh.items()})
        for year,cash in enumerate(flow):
            factor=(1+rates['discount'])**year
            rec=dict(row=i,year=year,cash_rub=cash,pv_rub=cash/factor)
            if plan:rec.update(new_cash_rub=new_flow[year],new_pv_rub=new_flow[year]/factor)
            flow_rows.append(rec)
    total=lambda k:math.fsum(num(v,k) for v in data.values())
    summary=dict(state=state,blocks=len(data),
        **{k:total(k) for k in ('site_area','land_value','count','footprint_area','build_floor_area',
                                'living_area','services','capex','net','npv')},
        floors=math.fsum(num(v,'l')*num(v,'footprint_area') for v in data.values())/total('footprint_area'),
        housing_pct=100*total('living_area')/total('build_floor_area'),
        unit_price=total('land_value')/total('site_area'))
    if plan:
        experiments(folder,data,distance)
        overall={k:math.fsum(num(v,'new_'+k) for v in spatial.values()) for k in (*NAMES,'living_area')}
        fresh,flows=money_flow(overall,overall,rates)
        reference=next(v for v in rows(folder/'finance_check.csv') if v['area']=='65 кварталов')
        require(total('added')==num(reference,'buildings')==216,'Количество новых зданий')
        for k,v in fresh.items():
            require((v is None and not reference[k]) or (v is not None and abs(v-num(reference,k))<.0001),k)
        for k in ('capex','net','npv'):require(abs(total('new_'+k)-fresh[k])<.01,k)
        table(dest/'new_buildings.csv',[dict(buildings=int(total('added')),**overall,**fresh)])
        summary.update({'new_'+k:v for k,v in fresh.items()})
    table(dest/'blocks.csv',data.values())
    table(dest/'cashflows.csv',flow_rows)
    table(dest/'summary.csv',[summary])
    indicators=render(root,state,data,summary)
    write(dest/'indicators.json',encode(indicators))
    print(state,len(data),'кв.  •  стоимость земли',fmt(summary['land_value']/1e9,3),'млрд ₽')
    return summary

def assemble(root):
    from urbanomy_all import publish
    summaries=[calculate(root,state) for state in STATES]
    publish(root)
    table(root/RESULTS/'comparison.csv',summaries)
    return summaries
