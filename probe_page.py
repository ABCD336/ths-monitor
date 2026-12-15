"""云端探测 v2：逐条记录 detail 响应的 aweme_id 与状态"""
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
                data = r.json()
                item = data.get('aweme_detail') or {}
                detail_hits.append((r.status, item.get('aweme_id'), item))
            except Exception as e:
                detail_hits.append((r.status, "body_err", str(e)[:60]))
    page.on('response', on_resp)
    try:
        page.goto(f"https://www.douyin.com/video/{VID}", timeout=60000, wait_until="domcontentloaded")
        time.sleep(18)
    except Exception as e:
        print("导航:", e)
    print("最终URL:", page.url[:120])
    print("页面标题:", page.title()[:60])
    page.close()
    browser.close()

print(f"\n拦截到 detail 响应: {len(detail_hits)} 个")
best = None
for status, aid, data in detail_hits:
    if isinstance(data, dict):
        pa = ((data.get('video') or {}).get('play_addr') or {})
        urls = pa.get('url_list') or []
        bit = (data.get('video') or {}).get('bit_rate') or []
        print(f"  status={status} aweme_id={aid} 目标匹配={VID == aid} play={len(urls)} bit_rate={len(bit)}")
        if urls and best is None:
            best = urls[0]
    else:
        print(f"  status={status} {data}")
if best:
    print("\nPAGE_PROBE=SUCCESS")
    print("样例:", best[:140])
else:
    print("\nPAGE_PROBE=FAILED")
