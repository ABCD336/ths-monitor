"""云端游客探测：哪些通道能不登录看到作品列表"""
import re, json, time
from playwright.sync_api import sync_playwright

SEC = "MS4wLjABAAAAjoG0q686OVKqPnPYAhZVaVl5Y6Ul8gbWprwF52ualFY"  # 全能的野人
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
MOBILE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"

def scan_ids(text):
    # 各种可能的作品 ID 字段名
    pats = [r'aweme_id["\s:]+(\d{18,19})', r'awemeId["\s:]+(\d{18,19})', r'item_id["\s:]+(\d{18,19})',
            r'"(\d{19})"', r'/video/(\d{18,19})']
    ids = []
    for p in pats:
        ids += re.findall(p, text)
    return list(dict.fromkeys(ids))

def probe(page_factory, label, url, ua):
    print(f"\n===== {label} =====")
    print(f"url: {url}")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        context = browser.new_context(user_agent=ua, viewport={"width": 390, "height": 844}, locale="zh-CN")
        page = context.new_page()
        api_hits = []
        def on_resp(resp):
            u = resp.url
            if any(k in u for k in ('aweme/post', 'aweme/list', 'post/publish', '/web/api/')):
                body = ''
                try:
                    body = resp.text()[:150].replace('\n', ' ')
                except Exception:
                    pass
                api_hits.append(f"  {resp.status} {u[:110]} body={body!r}")
        page.on('response', on_resp)
        try:
            resp = page.goto(url, timeout=45000)
            print(f"goto status: {resp.status if resp else 'None'}")
            time.sleep(8)
            html = page.content()
            print(f"HTML 长度: {len(html)}, title: {page.title()[:50]!r}")
            ids = scan_ids(html)
            print(f"HTML 中作品 ID: {len(ids)} 个, 样例: {ids[:6]}")
        except Exception as e:
            print(f"访问失败: {e}")
        if api_hits:
            print("相关接口响应:")
            for h in api_hits[:8]:
                print(h)
        else:
            print("（无 aweme 相关接口请求）")
        browser.close()

probe(None, "A. iesdouyin 分享页 · 移动UA", f"https://www.iesdouyin.com/share/user/{SEC}", MOBILE_UA)
probe(None, "B. iesdouyin 分享页 · 桌面UA", f"https://www.iesdouyin.com/share/user/{SEC}", DESKTOP_UA)
probe(None, "C. douyin.com 主页 · 桌面UA（对照）", f"https://www.douyin.com/user/{SEC}", DESKTOP_UA)
