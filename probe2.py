"""probe2: 游客分享页拿完整列表 + 尝试下载最新视频"""
import json, time, datetime
from playwright.sync_api import sync_playwright

SEC = "MS4wLjABAAAAjoG0q686OVKqPnPYAhZVaVl5Y6Ul8gbWprwF52ualFY"
MOBILE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
CN = datetime.timezone(datetime.timedelta(hours=8))

captured = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    context = browser.new_context(user_agent=MOBILE_UA, viewport={"width": 390, "height": 844}, locale="zh-CN",
)
    page = context.new_page()
    def on_resp(resp):
        if '/web/api/v2/aweme/post/' in resp.url and resp.status == 200:
            try:
                captured.append(resp.json())
            except Exception as e:
                print("json err:", e)
    page.on('response', on_resp)
    for attempt in range(3):
        try:
            page.goto(f"https://www.iesdouyin.com/share/user/{SEC}", timeout=90000, wait_until="domcontentloaded")
            break
        except Exception as e:
            print(f"goto 尝试 {attempt+1} 失败: {e}")
            if attempt == 2:
                raise
    time.sleep(10)
    # 滚动触发更多加载
    page.mouse.wheel(0, 3000)
    time.sleep(5)

    print(f"捕获 API 响应: {len(captured)} 次")
    all_posts = {}
    for data in captured:
        for it in (data.get('aweme_list') or []):
            if it.get('aweme_id'):
                all_posts[it['aweme_id']] = it
    print(f"作品总数: {len(all_posts)}")
    posts = sorted(all_posts.values(), key=lambda x: x.get('create_time') or 0, reverse=True)
    for it in posts[:6]:
        dt = datetime.datetime.fromtimestamp(it['create_time'], CN).strftime('%m-%d %H:%M') if it.get('create_time') else '?'
        print(f"  {it['aweme_id']} | {dt} | {(it.get('desc') or '')[:40]}")

    # 尝试下载最新视频
    if posts:
        newest = posts[0]
        va = ((newest.get('video') or {}).get('play_addr') or {})
        urls = va.get('url_list') or []
        print(f"\n最新视频 play_addr 候选: {len(urls)} 个")
        for i, u in enumerate(urls):
            print(f"  [{i}] {u[:120]}")
        ok = False
        for i, u in enumerate(urls):
            for ref in ("https://www.iesdouyin.com/", "https://www.douyin.com/", None):
                try:
                    headers = {"User-Agent": MOBILE_UA}
                    if ref:
                        headers["Referer"] = ref
                    r = context.request.get(u, headers=headers, timeout=60000)
                    body = r.body()
                    head = body[:16]
                    is_mp4 = b'ftyp' in head
                    print(f"  尝试[{i}] Referer={ref}: status={r.status} size={len(body)/1e6:.2f}MB mp4头={is_mp4} type={r.headers.get('content-type','')}")
                    if r.status == 200 and is_mp4 and len(body) > 500000:
                        open('probe_video.mp4', 'wb').write(body)
                        print(f"  => 下载成功: probe_video.mp4 ({len(body)/1e6:.2f} MB)")
                        ok = True
                        break
                except Exception as e:
                    print(f"  尝试[{i}] Referer={ref}: 异常 {e}")
            if ok:
                break
        print("\n视频下载验证:", "成功" if ok else "失败")
    browser.close()
