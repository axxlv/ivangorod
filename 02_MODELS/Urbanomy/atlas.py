"""Парные схемы для блокнота. Геометрия взята из исходной метрической сетки."""
from urbanomy_all import MAPS, RESULTS, STATES, read, rows, features, fmt, num, require

def native(root,state):
    grid=read(root/'01_SOURCE_DATA'/state/'base/blocks.geojson')
    require(grid['crs']['properties']['name'].endswith('32635'),'Нужна сетка в метрах')
    geom={}
    for i,f in enumerate(grid['features'],1):
        g=f['geometry']
        geom[i]=g['coordinates'] if g['type']=='MultiPolygon' else [g['coordinates']]
    return geom

def pair(root,key):
    from PIL import Image,ImageDraw,ImageFont
    from functools import lru_cache
    folder=root/MAPS/key
    layer=read(folder/'config.json')['layers'][0]
    palette=dict(layer['colors'])
    # Обе рамки выбираются только по существующему городу.
    base=native(root,'existing')
    x,y=zip(*(p[:2] for polys in base.values() for poly in polys for ring in poly for p in ring))
    scale=min(282/(max(x)-min(x)),480/(max(y)-min(y)))
    cx,cy=(min(x)+max(x))/2,(min(y)+max(y))/2
    pts=rows(root/'02_MODELS/Urbanomy/inputs/existing/spatial.csv')
    urban=[p for p in pts if sum(num(p,k) for k in ('residential','business','industrial'))>0]
    from statistics import median
    dx,dy=(median(num(r,k) for r in urban) for k in ('easting','northing'))
    zoom=0.084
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
    text(24,18,title,23,True)
    text(1020,22,'ИВАНГОРОД',16,True,'#356866')
    for j,state in enumerate(STATES):
        geom=native(root,state)
        data=features(read(folder/layer['files'][state]),set(geom))
        boundary=features(read(folder/state/'boundaries.geojson'))
        offset=600*j
        text(24+offset,63,('Существующее положение  ·  128 кварталов','Мастер-план  ·  192 квартала')[j],18,True,'#24665e')
        bg='#edf1f5'
        d.rounded_rectangle(((offset+13)*z,94*z,(offset+587)*z,608*z),radius=z*9,fill=bg)
        for left,top,width,height,mx,my,ratio in [
            (17,100,294,500,cx,cy,scale), (319,134,254,420,dx,dy,zoom)]:
            panel=Image.new("RGB",(width*z,height*z),bg)
            pen=ImageDraw.Draw(panel)
            outlines=[]
            for i,polys in geom.items():
                label=data[i]['properties']['class']
                for poly in polys:
                    for k,ring in enumerate(poly):
                        points=[(round(z*(width/2+(p[0]-mx)*ratio)),round(z*(height/2-(p[1]-my)*ratio))) for p in ring]
                        pen.polygon(points,fill=bg if k else palette[label],outline='#fafbfc',width=2)
                        if i in boundary:outlines.append(points)
            for pts in outlines:pen.line(pts,fill='#435674' if j else '#718595',width=3 if j else 2)
            im.paste(panel,((offset+left)*z,top*z))
        d.rectangle(((offset+319)*z,134*z,(offset+573)*z,554*z),outline='#92a6ae',width=z)
        text(offset+319,109,'Крупный план',15,True)
        d.line([(z*(offset+320),z*583),(z*(offset+320+zoom*500),z*583)],fill='#213752',width=3*z)
        text(offset+330+zoom*500,576,'500 м',13,True)
        text(offset+32,112,'С ↑',13,True)
        d.line([(z*(offset+32),z*583),(z*(offset+32+scale*1000),z*583)],fill='#213752',width=3*z)
        text(offset+32,560,'1 км',13,True)
    for k,(label,col) in enumerate(palette.items()):
        xx=24+295*(k%4);yy=632+33*(k//4)
        d.rounded_rectangle((xx*z,yy*z,(xx+19)*z,(yy+17)*z),radius=3*z,fill=col,outline='#8497a7',width=1)
        text(xx+26,yy+1,label,14)
    foot={'value':'Цена за м² земли по модели Urbanomy. У каждой стороны собственные границы. Справа выделены 65 кварталов.',
          'form':'Этажность взвешена по пятну застройки. Справа выделены 65 кварталов мастер-плана.',
          'finance':'Цвет показывает стоимость воспроизводства фонда. Справа выделены 65 кварталов мастер-плана.',
          'effects':'Слева исходные границы без опытов. Справа суммарное влияние изменения одного квартала на соседей до 3 км.',
          'response192':'Слева исходные границы без опытов. Справа наибольший по модулю отклик на замену другого квартала.'}
    text(24,713,foot[key],15,False,'#3e556b')
    return im.resize((1200,750),Image.Resampling.LANCZOS)
