"""Необязательная интеграционная проверка Chromium через Playwright.
HTTP-режим обслуживает файлы локально через перехват запросов, без сетевого сервера.
Установить playwright и его Chromium отдельно. Для своего Chromium задать
переменную IDUEDU_CHROMIUM; SINGLE_PROCESS=1 только для ограниченной среды.
"""
import os
from pathlib import Path
from urllib.parse import urlparse, unquote
import mimetypes
import json
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "02_MODELS/IduEdu/results"
maps = json.loads((ROOT/"03_MAPS/libraries/IduEdu/catalog.json").read_bytes())["maps"]
report={}
with sync_playwright() as pw:
    for mode,url in [("http","http://127.0.0.1:8765/#maps"),("file",(ROOT/"index.html").as_uri()+"#maps")]:
        browser=pw.chromium.launch(executable_path=os.environ.get("IDUEDU_CHROMIUM"),headless=True,
                                   args=["--no-sandbox","--no-zygote","--single-process","--disable-gpu","--disable-dev-shm-usage"] if os.environ.get("SINGLE_PROCESS") else ["--no-sandbox"])
        context=browser.new_context(viewport={"width":1600,"height":1000},device_scale_factor=1)
        # Esri подложка необязательна по README, проверяем без внешней сети.
        context.route("https://**/*",lambda route:route.abort())
        def serve(route):
            rel = unquote(urlparse(route.request.url).path).lstrip("/")
            target = ROOT/(rel or "index.html")
            if not target.is_file():
                route.fulfill(status=404,body="missing")
            else:
                route.fulfill(status=200,content_type=mimetypes.guess_type(target)[0] or ("application/json" if target.suffix==".geojson" else "application/octet-stream"),body=target.read_bytes())
        if mode=="http":
            context.route("http://127.0.0.1:8765/**",serve)
        page=context.new_page()
        errors=[]
        failed=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("response",lambda r:failed.append([r.status,r.url]) if r.status>=400 else None)
        page.goto(url,wait_until="domcontentloaded")
        page.wait_for_function("typeof catalog !== 'undefined' && catalog && typeof currentData !== 'undefined' && !!currentData",timeout=60000)
        assert page.locator("#error").is_hidden()
        counts=page.evaluate("({proposal:catalog.schemes.length,libraries:Object.fromEntries(Object.entries(catalog.libraries).map(([k,v])=>[k,v.length]))})")
        libraries=ROOT/"03_MAPS/libraries"
        expected={d.name:len(json.loads((d/"catalog.json").read_bytes())["maps"])
                  for d in libraries.iterdir() if (d/"catalog.json").is_file()}
        assert counts["libraries"]==expected and counts["proposal"]==24, counts
        page.get_by_role("button",name="Расчёты по библиотекам",exact=True).click()
        page.get_by_role("button",name="IduEdu",exact=True).click()
        checked=[]
        for i,key in enumerate(maps):
            expected="iduedu_"+key
            if i:
                page.locator(".picker summary").first.click()
                page.locator(f".options button[data-id={expected}]").first.click()
            page.wait_for_function("id=>active?.id===id && currentData!==null",arg=expected,timeout=30000)
            page.wait_for_timeout(120)
            status=page.evaluate("""() => ({
              error:currentData.map(d=>d.errors),
              results:currentData.map(d=>d.results.find(r=>r.source.id===active.layers[0].id).data.items.length),
              rendered:sides.map(s=>s.view.layers.filter(l=>l.id===active.layers[0].id).reduce((a,l)=>a+l.items.length,0)),
              metrics:sides.map(s=>s.panel.querySelectorAll('.info>div').length),
              legends:sides.map(s=>s.panel.querySelector('.legend').textContent),
              titles:sides.map(s=>s.select.textContent)
            })""")
            assert status["error"]==[[],[]],status
            assert status["results"]==status["rendered"]==[128,192],status
            assert page.evaluate("""() => sides.every(({view,panel})=>{
              const order=id=>view.layers.findIndex(l=>l.id===id)
              const blocks=view.layers.findLastIndex(l=>l.id===active.layers[0].id)
              const icons=view.layers.findIndex(l=>l.iconId)
              return blocks>=0 && ['building','roads','park'].every(id=>blocks<order(id)&&order(id)<icons)
                 && !!panel.querySelector('.legend .marks svg path[d]')
            })"""), key
            assert status["metrics"]==[5,5],status
            assert all("Нет данных" in x for x in status["legends"]),status
            assert status["titles"][0]==status["titles"][1],status
            if key=="walk_polyclinic":
                page.locator(".key summary").first.click()
                page.wait_for_timeout(150)
                # Найдите фактически видимую жилую квартальную область и наведите указатель.
                for side in range(2):
                    xy=page.evaluate("""side=>{
                     const v=sides[side].view;
                     for(let y=20;y<v.h-40;y+=5)for(let x=20;x<v.w-20;x+=5){
                       const hit=v.hit(x,y);
                       if(hit && hit[1].id===active.layers[0].id && hit[0].props.population>0){
                        const r=v.canvas.getBoundingClientRect();return [r.x+x,r.y+y];
                       }
                     }return null
                    }""",side)
                    assert xy,side
                    page.mouse.move(*xy)
                    tip=page.locator("#compare .view .tip").nth(side)
                    tip.wait_for(state="visible")
                    tip_text=tip.inner_text()
                    assert "Жителей" in tip_text and "Жители в 15 мин" in tip_text and "До ближайшего" in tip_text and "Объектов за 15 мин" in tip_text,tip_text
                if mode=="http":
                    page.screenshot(path=str(OUT/"dashboard_preview.png"),full_page=True)
            checked.append(key)
        # Другие библиотеки и тематический раздел не пострадали.
        page.get_by_role("button",name="Urbanomy",exact=True).click()
        page.wait_for_function("active?.id?.startsWith('urbanomy_') && currentData!==null")
        assert page.evaluate("currentData.every(d=>!d.errors.length)")
        page.get_by_role("button",name="Тематические карты",exact=True).click()
        page.wait_for_function("currentData!==null")
        assert page.evaluate("currentData.every(d=>!d.errors.length)")
        assert page.locator("#error").is_hidden()
        assert not errors,errors
        assert not failed,failed
        print(mode,"passed",checked,counts,flush=True)
        report[mode]={"checked_maps":checked,"catalog":counts,"page_errors":errors,"failed_responses":failed,
                      "card_hover_both_sides":True,"legacy_sections":True,"esri_basemap":"external requests intentionally blocked","http_mode":"local files via browser route fulfillment" if mode=="http" else None}
        context.close()
        browser.close()
(OUT/"browser_validation.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
