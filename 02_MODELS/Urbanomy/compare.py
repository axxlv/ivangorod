"""Сборка по результатам Urbanomy из проекта. Для воспроизведения достаточно Python 3.12."""
from pathlib import Path
import math
import csv
from collections import defaultdict
from urbanomy_all import ALL, STATES, NAMES, RESULTS, MAPS, rows, index, num, require, read, write, encode, incoming, neighbor_info, fmt
from prepare_grid import fingerprint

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

def assemble(root):
    root=Path(root)
    r=root/RESULTS
    require(fingerprint(root)==read(r/'input_checks.json'),
            "Исходники изменились. Сначала обновите прогнозы и привязку объектов для новой версии.")
    by_id=lambda name,ids=ALL:index(rows(r/(name+'.csv')),lambda x:x['row'],ids)
    ctx={s:by_id('context_'+s) for s in STATES}
    project=set(by_id('existing',None))
    require(len(project)==65,"В проекте должно быть 65 кварталов")
    rates=read(r/'rates.json')
    data=rows(r/'spatial_192.csv')
    effects=rows(r/'effects.csv')
    pairs=rows(r/'neighbors.csv')
    incoming_by_id=incoming(r/'neighbors.csv',project)
    print("Кварталов в сетке",len(ALL),"• проектных",len(project),"• одиночных опытов",len(effects))
    summary=[]
    for s in STATES:
        spatial=index([row for row in data if row['scenario']==s],lambda x:x['row'],ALL)
        local=by_id(s,project)
        tests=index([row for row in effects if row['background']==s],lambda x:x['row'],project)
        coords={i:(num(row,'easting'),num(row,'northing')) for i,row in spatial.items()}
        ds={i:{j:math.dist(coords[i],coords[j]) for j in ALL} for i in ALL}
        checks=defaultdict(dict)
        for t in pairs:
            if t['background']!=s:continue
            i,j=int(t['source_row']),int(t['recipient_row'])
            require(abs(ds[i][j]-num(t,'distance_m'))<.01 and ds[i][j]<=3000.0001,"Радиус")
            require(abs(num(t,'with_rub')-num(t,'without_rub')-num(t,'delta_rub'))<.01,"Цена")
            checks[i][j]=num(t,'delta_rub')
        for i,k in tests.items():
            require(set(checks[i])=={j for j in ALL if ds[i][j]<=3000},"Неполная матрица соседей")
            require(abs(sum(checks[i].values())-num(k,'total_rub'))<.01,"Сумма влияний")
            require(abs(checks[i][i]-num(k,'own_rub'))<.01,"Собственное влияние")
        fin_flows=[]
        for i,row in ctx[s].items():
            require(abs(sum(num(spatial[i],k) for k in NAMES)-num(row,'build_floor_area'))<.01,"Сумма площади этажей")
            met,flow=money_flow(row,spatial[i],rates)
            if i in project:
                for k,v in met.items():
                    old=local[i][k]
                    require((v is None and old=='') or (v is not None and old!='' and abs(float(old)-v)<.01),
                            f"Расхождение финансов {s}, № {i}, {k}")
            else:require(num(row,'added')==0,"Новая застройка вне проекта")
            row.update(met)
            row['increment']=num(local[i],'increment') if i in project else 0
            added={k:num(spatial[i],"new_"+k) for k in (*NAMES,"living_area")}
            fresh,new_flow=money_flow(added,added,rates)
            require(abs(fresh['capex']-row['increment'])<.01,"Вложения в добавленные здания")
            row.update({"new_"+k:v for k,v in fresh.items()})
            row['project']=int(i in project)
            row['value_delta']=num(ctx['masterplan'][i],'land_value')-num(ctx['existing'][i],'land_value')
            for yr,cf in enumerate(flow):
                fin_flows.append(dict(row=i,t=yr,new_cash_rub=round(new_flow[yr],6),new_pv_rub=round(new_flow[yr]/(1+rates["discount"])**yr,6),cash_rub=round(cf,6),pv_rub=round(cf/(1+rates['discount'])**yr,6)))
            near=[j for j in ALL if ds[i][j]<=500]
            require(sum(num(ctx[s][j],'services') for j in near)==num(row,'services')+num(row,'around'),"Сервисы")
            for key in ('study','jobs','life'):
                row[key]=int(sum(num(spatial[j],key) for j in near))
            row['goal_categories']=sum(row[k]>0 for k in ('study','jobs','life'))
            for field in ('own_rub','own_pct','neighbors_rub','neighbors','up','down'):
                row[field]=tests[i][field] if i in project else None
            event=neighbor_info(incoming_by_id[s][i])
            for field in ('source','trials','change','distance','relative','up','down'):
                row['incoming_'+field]=event.get(field)
        if s=="masterplan":
            overall={k:math.fsum(num(row,"new_"+k) for row in spatial.values()) for k in (*NAMES,"living_area")}
            fresh,new_flow=money_flow(overall,overall,rates)
            saved=next(v for v in rows(r/'finance.csv') if v['scenario']==s and v['area']=='65 кварталов' and v['case']=='new')
            for k,v in fresh.items():
                require((v is None and not saved[k]) or (v is not None and abs(v-num(saved,k))<.0001), "Итоги новых зданий "+k)
            for k in ('capex','net','npv'):
                require(abs(math.fsum(row['new_'+k] for row in ctx[s].values())-fresh[k])<.01,"Сверка проекта "+k)
            table(r/'new_buildings.csv',[dict(buildings=sum(int(v['added']) for v in ctx[s].values()),**overall,**fresh)])
        table(r/('all_'+s+'.csv'),ctx[s].values())
        table(r/('cashflows_192_'+s+'.csv'),fin_flows)
        for group,ids in [('all',ALL),('project',project),('context',ALL-project)]:
            total=lambda k:math.fsum(num(ctx[s][i],k) for i in ids)
            rec=dict(scenario=s,scope=group,blocks=len(ids),
                     **{k:total(k) for k in ('site_area','count','footprint_area','build_floor_area','living_area',
                           'services','land_value','capex','increment','npv','net','value_delta')},
                     floors=sum(num(ctx[s][i],'l')*num(ctx[s][i],'footprint_area') for i in ids)/total('footprint_area'),
                     housing_pct=100*total('living_area')/total('build_floor_area'),
                     unit_price=total('land_value')/total('site_area'),
                     all_categories=sum(ctx[s][i]['goal_categories']==3 for i in ids))
            summary.append(rec)
        print(s,"• воспроизводство, млн ₽",fmt(summary[-3]['capex']/1e6,2),"• кварталы со всеми группами",summary[-3]['all_categories'])
    table(r/'comparison_192.csv',summary)
    return summary
