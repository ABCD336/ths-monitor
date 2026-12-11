"""一次性任务：用 Cookie 下载第三位账号最新视频并输出文件名"""
import douyin_browser_monitor as m
from playwright.sync_api import sync_playwright

SEC = "MS4wLjABAAAA2_WXIMiS_jF4JeO2d1it7oeu13Bn_WNfONWzfH1HL2Y"
WANT = "7697856541785013233"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    ctx = browser.new_context(user_agent=m.UA, viewport={"width": 1707, "height": 960}, locale="zh-CN")
    ctx.add_cookies(m.cookie_to_storage(m.DOUYIN_COOKIE))
    posts = m.collect_user_posts(ctx, SEC)
    print(f"抓到 {len(posts)} 条")
    post = [x for x in posts if x["id"] == WANT]
    if not post:
        print(f"WANT {WANT} 不在列表中")
    else:
        path, note = m.download_video(ctx, post[0])
        print(f"RESULT|{path}|{note}")
    browser.close()
