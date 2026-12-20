"""Парные схемы для блокнота. Геометрия взята из исходной метрической сетки."""
from urbanomy_all import MAPS, RESULTS, STATES, read, rows, features, fmt, num, require

def pair(root,key,source=19):
    from PIL import Image,ImageDraw,ImageFont
    from functools import lru_cache
    folder=root/MAPS/('value' if key=='delta' else key)
    layer=read(folder/'config.json')['layers'][0]
    palette=dict(layer['colors'])
    data=[features(read(folder/layer['files'][s])) for s in STATES]
    groups={int(r['row']) for r in rows(root/RESULTS/'masterplan.csv')}
    grid=read(root/'01_SOURCE_DATA/masterplan/base/blocks.geojson')
    require(grid['crs']['properties']['name'].endswith('32635'),'Нужна сетка в метрах')
    geom={}
    for i,f in enumerate(grid['features'],1):
        g=f['geometry']
        geom[i]=g['coordinates'] if g['type']=='MultiPolygon' else [g['coordinates']]
    x,y=zip(*(p[:2] for polys in geom.values() for poly in polys for ring in poly for p in ring))
    scale=min(555/(max(x)-min(x)),490/(max(y)-min(y)))
    cx,cy=(min(x)+max(x))/2,(min(y)+max(y))/2
    z=3
    im=Image.new('RGB',(1200*z,750*z),'#f7f8fa')
    d=ImageDraw.Draw(im)
    @lru_cache(None)
    def font(n,bold):
        for face in (('DejaVuSans-Bold.ttf','arialbd.ttf','Arial Bold.ttf') if bold else ('DejaVuSans.ttf','arial.ttf','Arial.ttf')):
            try:return ImageFont.truetype(face,n*z)
            except OSError:pass
        raise RuntimeError('Для схем нужен шрифт DejaVu Sans или Arial')
    def text(x,y,t,n=15,b=False,c='#213752'):
        d.text((x*z,y*z),t,font=font(n,b),fill=c,anchor='lt')
    title=read(folder/'config.json')['title']
    if key=='delta':
        title='Изменение стоимости земли   /   Мастер-план минус база'
        palette={'Снижение от 10':'#963e40','Снижение менее 10':'#d98060','Без изменений':'#dedbd1',
                 'Рост до 10':'#91c9bc','Рост свыше 10 до 50':'#398e86','Рост свыше 50':'#144968'}
        changes={int(r['row']):(num(r,'value_delta')/1e6,100*num(r,'value_delta')/num(r,'land_value'))
                 for r in rows(root/RESULTS/'all_existing.csv')}
    if key=='example19':
        require(source in groups,'Выберите один из 65 проектных номеров')
        title=f'Квартал № {source}   /   Влияние на стоимость земли'
        palette.pop('Квартал № 19')
        palette.pop('Вне 3 км',None)
        palette['Изменённый квартал']='#403966'
        palette['Вне 3 км']='#c9d2df'
        tests=[r for r in rows(root/RESULTS/'neighbors.csv') if int(r['source_row'])==source]
    text(24,18,title,23,True)
    text(960,22,'ИВАНГОРОД    /    192',16,True,'#356866')
    for j,s in enumerate(STATES):
        offset=600*j
        text(24+offset,63,(('Разница, млн ₽','Изменение к базе, %') if key=='delta' else ('Существующее положение','Мастер-план'))[j],18,True,'#24665e')
        bg='#edf1f5'
        d.rounded_rectangle(((offset+13)*z,94*z,(offset+587)*z,608*z),radius=z*9,fill=bg)
        if key=='example19':
            delta={int(r['recipient_row']):num(r,'delta_rub') for r in tests if r['background']==s}
        gx,gy=zip(*(p[:2] for i in groups for poly in geom[i] for ring in poly for p in ring))
        zoom=min(235/(max(gx)-min(gx)),405/(max(gy)-min(gy)))
        for left,top,width,height,mx,my,ratio in [
            (17,100,294,500,cx,cy,scale),
            (319,134,254,420,(min(gx)+max(gx))/2,(min(gy)+max(gy))/2,zoom)]:
            panel=Image.new("RGB",(width*z,height*z),bg)
            pen=ImageDraw.Draw(panel)
            outlines=[]
            for i,polys in geom.items():
                label=data[j][i]['properties']['class']
                if key=='example19':
                    v=delta.get(i,0)
                    label='Изменённый квартал' if i==source else 'Вне 3 км' if i not in delta else list(palette)[sum(v>k for k in (-1e6,-.005,.005,1e6))]
                if key=='delta':
                    label=list(palette)[sum(changes[i][j]>k for k in (-10,-1e-10,1e-10,10,50))]
                for poly in polys:
                    for k,ring in enumerate(poly):
                        points=[(round(z*(width/2+(p[0]-mx)*ratio)),round(z*(height/2-(p[1]-my)*ratio))) for p in ring]
                        pen.polygon(points,fill=bg if k else palette[label],outline='#fafbfc',width=2)
                        if i in groups and (key!='example19' or i==source):outlines.append(points)
            for pts in outlines:pen.line(pts,fill='#1c3049',width=3 if key!='example19' else 6)
            im.paste(panel,((offset+left)*z,top*z))
        d.rectangle(((offset+319)*z,134*z,(offset+573)*z,554*z),outline='#92a6ae',width=z)
        text(offset+319,109,'Проектные территории',15,True)
        d.line([(z*(offset+320),z*583),(z*(offset+320+zoom*500),z*583)],fill='#213752',width=3*z)
        text(offset+330+zoom*500,576,'500 м',13,True)
        text(offset+32,112,'С ↑',13,True)
        d.line([(z*(offset+32),z*583),(z*(offset+32+scale*1000),z*583)],fill='#213752',width=3*z)
        text(offset+32,560,'1 км',13,True)
    if key!='example19':palette['Контур проектных кварталов']='#1c3049'
    for k,(label,col) in enumerate(palette.items()):
        xx=24+295*(k%4);yy=632+33*(k//4)
        d.rounded_rectangle((xx*z,yy*z,(xx+19)*z,(yy+17)*z),radius=3*z,fill=col,outline='#8497a7',width=1)
        text(xx+26,yy+1,label,14)
    foot={'delta':'Пороги в легенде слева читаются в миллионах рублей, справа в процентах. Изменены все условия сценария.', 'value':'Сохранённый прогноз Urbanomy. Расчётная цена за м² земли без местной калибровки.',
          'form':'Средняя этажность с весами по площади пятен застройки.',
          'finance':'Цвет показывает стоимость воспроизводства всего фонда. Новое строительство рассчитано отдельно.',
          'strategy':'Обучение, экономические объекты и повседневные услуги в пределах 500 м между центроидами.',
          'effects':'Цвет проектного квартала показывает сумму изменений стоимости у соседей в радиусе 3 км.',
          'example19':'Меняется один квартал. Показана разность между проектным и исходным вариантом на каждом фоне.',
          'response192':'Для каждого получателя выбран наибольший по модулю отклик на изменение другого квартала.'}
    text(24,713,foot[key],15,False,'#3e556b')
    return im.resize((1200,750),Image.Resampling.LANCZOS)
