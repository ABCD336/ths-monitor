"""云端探测：游客浏览器打开 douyin.com 视频页，能否拿到详情+播放地址"""
import time
from playwright.sync_api import sync_playwright

VID = "7719476952117930362"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"

detail_hits = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    ctx = browser.new_context(user_agent=UA, viewport={"width": 1707, "height": 960}, locale="zh-CN")
    page = ctx.new_page()
    def on_resp(r):
        if '/aweme/v1/web/aweme/detail/' in r.url:
            try:
                detail_hits.append((r.status, r.json()))
            except Exception as e:
                detail_hits.append((r.status, f"body_err:{e}"))
    page.on('response', on_resp)
    try:
        page.goto(f"https://www.douyin.com/video/{VID}", timeout=60000, wait_until="domcontentloaded")
        time.sleep(15)
    except Exception as e:
        print("导航:", e)
    print("页面标题:", page.title()[:60])
    page.close()
    browser.close()

print(f"\n拦截到 detail 响应: {len(detail_hits)} 个")
best = None
for status, data in detail_hits:
    print(f"  status={status}")
    if isinstance(data, dict):
        item = (data.get('aweme_detail') or {})
        pa = ((item.get('video') or {}).get('play_addr') or {})
        urls = pa.get('url_list') or []
        print(f"  desc: {(item.get('desc') or '')[:40]} | play url: {len(urls)}")
        if urls and best is None:
            best = urls[0]
if best:
    print("\nPAGE_PROBE=SUCCESS")
    print("样例:", best[:140])
else:
    print("\nPAGE_PROBE=FAILED")
