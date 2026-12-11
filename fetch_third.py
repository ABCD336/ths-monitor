"""v3: Cookie直打play端点 + 诊断douyin.com接口对账号3的返回"""
import time, json
import douyin_browser_monitor as m
from playwright.sync_api import sync_playwright

SEC = "MS4wLjABAAAA2_WXIMiS_jF4JeO2d1it7oeu13Bn_WNfONWzfH1HL2Y"
WANT = "7697856541785013233"
VIDEO_PATH = None

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    ctx = browser.new_context(user_agent=m.UA, viewport={"width": 1707, "height": 960}, locale="zh-CN")
    ctx.add_cookies(m.cookie_to_storage(m.DOUYIN_COOKIE))

    # 1) 直打 play 端点（带 Cookie）
    for u in [f"https://www.douyin.com/aweme/v1/play/?aweme_id={WANT}&ratio=1080p&line=0",
              f"https://www.iesdouyin.com/aweme/v1/play/?aweme_id={WANT}&ratio=1080p&line=0",
              f"https://www.douyin.com/aweme/v1/play/?aweme_id={WANT}&ratio=720p&line=0"]:
        try:
            r = ctx.request.get(u, timeout=60000, headers={"Referer": "https://www.douyin.com/"})
            body = r.body()
            print(f"play端点 {u[:70]} status={r.status} size={len(body)/1e6:.2f}MB mp4={b'ftyp' in body[:16]} ct={r.headers.get('content-type','')[:40]}")
            if b'ftyp' in body[:16] and len(body) > 300000:
                fn = f"disanwei_{WANT}.mp4"
                open(fn, 'wb').write(body)
                print(f"RESULT|{fn}|play端点直下")
                break
        except Exception as e:
            print(f"play端点 {u[:70]} 异常: {e}")

    # 2) 诊断 douyin.com 用户页接口
    import os
    if not os.path.exists(f"disanwei_{WANT}.mp4"):
        page = ctx.new_page()
        hits = []
        def on_resp(resp):
            if '/aweme/post/' in resp.url:
                try:
                    hits.append((resp.status, resp.url[:120], resp.text()[:200]))
                except Exception as e:
                    hits.append((resp.status, resp.url[:120], f"body-err:{e}"))
        page.on('response', on_resp)
        try:
            page.goto(f"https://www.douyin.com/user/{SEC}", timeout=60000, wait_until="domcontentloaded")
            time.sleep(12)
        except Exception as e:
            print("goto:", e)
        for s, u, b in hits:
            print(f"API诊断 status={s} {u}\n  body: {b[:180]}")
        page.close()

        # 3) 常规抓取下载
        posts = m.collect_user_posts(ctx, SEC)
        print(f"collect: {len(posts)} 条")
        post = [x for x in posts if x["id"] == WANT]
        if post:
            path, note = m.download_video(ctx, post[0])
            print(f"RESULT|{path}|{note}")
    else:
        import os as _os
        print("RESULT|disanwei_" + WANT + ".mp4|play端点直下")
    browser.close()
