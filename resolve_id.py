"""一次性：用 Cookie 在 douyin.com 搜索抖音号 30729918972，解析 sec_uid"""
import json, time
import douyin_browser_monitor as m
from playwright.sync_api import sync_playwright

KEY = "30729918972"
results = {}

def walk(o):
    if isinstance(o, dict):
        sec = o.get("sec_uid")
        if sec and (o.get("unique_id") or o.get("short_id") is not None):
            results[sec] = {"unique_id": o.get("unique_id"), "short_id": o.get("short_id"), "nickname": o.get("nickname")}
        for v in o.values():
            walk(v)
    elif isinstance(o, list):
        for v in o:
            walk(v)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    ctx = browser.new_context(user_agent=m.UA, viewport={"width": 1707, "height": 960}, locale="zh-CN")
    ctx.add_cookies(m.cookie_to_storage(m.DOUYIN_COOKIE))
    page = ctx.new_page()
    def on_resp(r):
        if r.status == 200 and '/aweme/v1/' in r.url and 'search' in r.url:
            try:
                walk(r.json())
            except Exception:
                pass
    page.on('response', on_resp)
    try:
        page.goto(f"https://www.douyin.com/search/{KEY}?type=user", timeout=60000, wait_until="domcontentloaded")
        time.sleep(15)
        page.mouse.wheel(0, 1500)
        time.sleep(6)
        title = page.title()
    except Exception as e:
        title = f"ERR {e}"
    print("页面:", title[:50])
    page.close()
    browser.close()

print(f"解析到 {len(results)} 个用户:")
target = None
for sec, info in results.items():
    mark = ""
    if str(info.get('unique_id')) == KEY or str(info.get('short_id')) == KEY:
        target = sec
        mark = "  <== 目标"
    print(f"  {info.get('nickname')} | unique_id={info.get('unique_id')} | {sec}{mark}")
print("\nTARGET_SEC=" + (target or "NOT_FOUND"))
