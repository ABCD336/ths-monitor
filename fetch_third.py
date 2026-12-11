"""一次性任务v2：预热 + 重试，用 Cookie 下载炒饭加火腿最新视频"""
import time
import douyin_browser_monitor as m
from playwright.sync_api import sync_playwright

SEC = "MS4wLjABAAAA2_WXIMiS_jF4JeO2d1it7oeu13Bn_WNfONWzfH1HL2Y"
WANT = "7697856541785013233"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    ctx = browser.new_context(user_agent=m.UA, viewport={"width": 1707, "height": 960}, locale="zh-CN")
    ctx.add_cookies(m.cookie_to_storage(m.DOUYIN_COOKIE))
    # 预热：先访问主页建立风控信任
    warm = ctx.new_page()
    try:
        warm.goto("https://www.douyin.com/?recommend=1", timeout=60000, wait_until="domcontentloaded")
        time.sleep(8)
    except Exception as e:
        print("warmup:", e)
    warm.close()

    posts = []
    for attempt in range(3):
        page = ctx.new_page()
        posts = m.collect_user_posts(page if False else ctx, SEC)  # 保持原签名
        page.close()
        print(f"尝试{attempt+1}: 抓到 {len(posts)} 条")
        if posts:
            break
        time.sleep(6)

    post = [x for x in posts if x["id"] == WANT]
    if post:
        path, note = m.download_video(ctx, post[0])
        print(f"RESULT|{path}|{note}")
    else:
        print(f"WANT {WANT} 未获取；列表样例: {[x['id'] for x in posts[:5]]}")
    browser.close()
