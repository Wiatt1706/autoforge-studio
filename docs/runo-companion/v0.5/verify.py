"""Smoke checks for the offline single-window preview, with a fresh profile."""
from pathlib import Path
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page(viewport=dict(width=1280, height=860))
    page.set_default_timeout(3000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: errors.append(req.url) if req.url.startswith("http") else None)
    page.goto((root/'ui/index.html').as_uri())
    wait = page.wait_for_timeout
    def shot(n):
        page.screenshot(path=root/'preview'/(n+'.png'))
    def box(selector='#dock'):
        return page.locator(selector).bounding_box()
    def action(key):
        page.locator('[data-action="'+key+'"]:visible').first.click()
        wait(580)
    def scene(key):
        page.click('[data-scene="'+key+'"]')
    def inside():
        outer = box()
        for k in ['#orb','#prompt','#studio','#panel']:
            b = box(k)
            if b:
                for pos,size in [('x','width'),('y','height')]:
                    assert outer[pos]-1<=b[pos]<=outer[pos]+outer[size]-b[size]+1,(k,outer,b)
    wait(2450)
    shot('01-chat')
    assert not errors,errors
    assert '今天的订单' in page.inner_text('#panel')
    orb = page.query_selector('#orb')
    chat = box()
    inside()
    action('flow')
    shot('02-flows')
    assert box()==chat and page.is_hidden('#studio')
    action('editFlow')
    shot('03-workbench')
    assert box()['width']>chat['width'] and page.locator('#orb').count()==1
    assert orb.evaluate("el=>el===document.querySelector('#orb')")
    assert len(page.context.pages)==1
    inside()
    action('leave')
    assert box()==chat
    for key in ('data','clock','chat'):
        action(key)
        assert box()==chat
    action('history')
    shot('04-history')
    action('select1')
    page.fill('#prompt','草稿 A')
    action('new')
    page.fill('#prompt','<测试消息>')
    page.press('#prompt','Enter')
    page.reload()
    wait(2450)
    assert '<测试消息>' in page.inner_text('#panel')
    action('history')
    action('select2')
    assert page.input_value('#prompt')=='草稿 A'
    page.fill('#prompt','')
    action('min')
    page.click('#prompt')
    wait(600)
    assert '定时任务' in page.inner_text('#panel')
    action('close')
    page.click('#orb')
    wait(600)
    page.click('#more')
    wait(600)
    assert '定时任务' in page.inner_text('#panel')
    for key in ('left','right'):
        scene(key)
        wait(120)
        a=box('#orb')['x']
        wait(685)
        b=box('#orb')['x']
        wait(600)
        c=box('#orb')['x']
        assert a<b<c if key=='left' else abs(a-c)<1
        page.click('#more')
        wait(580)
        action('flow')
        action('editFlow')
        inside()
        action('leave')
        action('close')
        assert abs(box('#orb')['x']-a)<1
    point = box('#orb')
    page.mouse.move(point['x']+20,point['y']+20)
    page.mouse.down()
    page.mouse.move(95,420,steps=12)
    page.mouse.up()
    assert box('#orb')['x']<100
    page.click('#orb')
    wait(600)
    assert box('#orb')['x']>460
    page.click('#prompt')
    wait(600)
    inside()
    action('close')
    assert box('#orb')['x']<100
    scene('voice')
    wait(3000)
    assert '定时任务' in page.input_value('#prompt')
    scene('operate')
    wait(1700)
    assert page.is_visible('#pointer')
    page.keyboard.press('Escape')
    assert page.is_hidden('#sheet')
    for w,h in ((930,720),(390,740),(360,590)):
        page.set_viewport_size(dict(width=w,height=h))
        scene('home')
        wait(2450)
        inside()
        action('flow')
        action('editFlow')
        inside()
        action('leave')
    assert not errors,errors
    print('PASS')
    browser.close()

