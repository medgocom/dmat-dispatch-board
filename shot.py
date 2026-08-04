from playwright.sync_api import sync_playwright
import sys
tabs=[('p0','integrated'),('p3','emis'),('p4','transport'),('p5','manual')]
with sync_playwright() as p:
    b=p.chromium.launch()
    pg=b.new_page(viewport={'width':1280,'height':1000})
    errs=[]
    pg.on('console', lambda m: errs.append(m.text) if m.type=='error' else None)
    pg.on('pageerror', lambda e: errs.append('PAGEERROR: '+str(e)))
    pg.goto('file:///home/claude/dmat/dmat_board.html')
    pg.wait_for_timeout(1500)
    pg.screenshot(path='/home/claude/dmat/shot_integrated.png', full_page=True)
    n=pg.eval_on_selector_all('[role=tab]','e=>e.length')
    vis=pg.eval_on_selector_all('.dads-tab__panel','e=>e.map(x=>getComputedStyle(x).display)')
    print('tabs:',n,'panel display:',vis)
    for tid,name in tabs[1:]:
        pg.click(f'[role=tab][href="#{tid}"]'); pg.wait_for_timeout(600)
        pg.screenshot(path=f'/home/claude/dmat/shot_{name}.png', full_page=True)
    print('console errors:', errs[:6] if errs else 'none')
    b.close()
