"""抖音主页监控（真实浏览器版）：浏览器生成签名绕过风控，发现新视频先归档再推送。"""

import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

SEC_USER_IDS = [s.strip() for s in os.environ.get("SEC_USER_IDS", "").split(",") if s.strip()] or [
    "MS4wLjABAAAAa_UlbPfRYdg6TNfvYtncjxB9rsNnNqn8nmkpSEwG1z4"
]
DOUYIN_COOKIE = os.environ.get("DOUYIN_COOKIE", "").strip()
WXPUSHER_TOKEN = os.environ.get("WXPUSHER_TOKEN", "")
WXPUSHER_UID = os.environ.get("WXPUSHER_UID", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "ABCD336/ths-monitor")
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")

BASE_DIR = Path(os.environ.get("WORKDIR", "."))
STATE_PATH = BASE_DIR / "douyin_state.json"
ARCHIVE_PATH = BASE_DIR / "douyin_archive.jsonl"
VIDEO_DIR = BASE_DIR / "videos"
MAX_VIDEO_MB = float(os.environ.get("MAX_VIDEO_MB", "60"))
UA = os.environ.get(
    "DOUYIN_UA",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36 Edg/152.0.0.0",
)
SENTINEL_UA = os.environ.get(
    "SENTINEL_UA",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
)


def load_state():
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if not isinstance(data.get("seen"), dict):
                    data["seen"] = {}
                return data
        except Exception:
            pass
    return {"seen": {}, "initialized": False}


def save_state(state):
    for uid in state["seen"]:
        state["seen"][uid] = list(dict.fromkeys(state["seen"][uid]))[-300:]
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def cookie_to_storage(cookie_str):
    cookies = []
    for part in cookie_str.split("; "):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        if name:
            cookies.append({"name": name, "value": value, "domain": ".douyin.com", "path": "/"})
    return cookies


def collect_sentinel(context, sec_uid):
    """游客模式打开 iesdouyin 分享页，拦截移动端作品接口，返回 {aweme_id: desc}。
    不消耗 Cookie，可在数据中心 IP 运行。"""
    found = {}
    page = context.new_page()

    def on_response(response):
        if "/web/api/v2/aweme/post/" in response.url and response.status == 200:
            try:
                data = response.json()
                for item in data.get("aweme_list") or []:
                    aid = item.get("aweme_id")
                    if aid:
                        found[aid] = item.get("desc") or ""
            except Exception:
                pass

    page.on("response", on_response)
    try:
        last_err = None
        for attempt in range(2):
            try:
                page.goto(
                    f"https://www.iesdouyin.com/share/user/{sec_uid}",
                    wait_until="domcontentloaded",
                    timeout=90000,
                )
                last_err = None
                break
            except Exception as exc:
                last_err = exc
        if last_err:
            raise last_err
        # 事件驱动：作品接口一返回就继续（典型 2-4 秒），超时再兜底
        try:
            page.wait_for_response(
                lambda r: "/web/api/v2/aweme/post/" in r.url and r.status == 200,
                timeout=15000,
            )
            page.wait_for_timeout(1500)
        except Exception:
            pass
        if not found:
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(5000)
    finally:
        try:
            page.close()
        except Exception:
            pass
    return found


def pick_url(url_list):
    if isinstance(url_list, str):
        return url_list
    if isinstance(url_list, list):
        for url in reversed(url_list):
            if isinstance(url, str) and url.startswith("http"):
                return url
    return ""


def normalize_post(item):
    aweme_id = str(item.get("aweme_id") or "")
    if not aweme_id:
        return None
    video = item.get("video") or {}
    cover = pick_url((video.get("cover") or {}).get("url_list")) or pick_url(
        (video.get("dynamic_cover") or {}).get("url_list")
    )
    if not cover and item.get("images"):
        first = item["images"][0] if isinstance(item["images"], list) else None
        if isinstance(first, dict):
            cover = pick_url(first.get("url_list"))
    play = pick_url((video.get("play_addr") or {}).get("url_list"))
    if not play and item.get("images"):
        first = item["images"][0] if isinstance(item["images"], list) else None
        if isinstance(first, dict) and isinstance(first.get("video"), dict):
            play = pick_url((first["video"].get("play_addr") or {}).get("url_list"))
    return {
        "id": aweme_id,
        "desc": (item.get("desc") or "").strip(),
        "create_time": item.get("create_time") or 0,
        "cover": cover,
        "play": play,
        "is_image": bool(item.get("images")),
        "url": f"https://www.douyin.com/video/{aweme_id}",
    }


def safe_name(text, limit=40):
    text = re.sub(r"[\\/:*?\"<>|\r\n\t]", "_", text or "").strip()
    text = re.sub(r"_+", "_", text)
    return text[:limit] or "video"


def collect_user_posts(context, sec_uid):
    """打开主页，拦截作品接口响应，返回作品列表。"""
    posts = []
    page = context.new_page()

    def on_response(response):
        if "/aweme/v1/web/aweme/post/" in response.url:
            try:
                data = response.json()
                for item in data.get("aweme_list") or []:
                    post = normalize_post(item)
                    if post and all(p["id"] != post["id"] for p in posts):
                        posts.append(post)
            except Exception:
                try:
                    body = (response.text() or "")[:120].replace("\n", " ")
                    print(
                        f"作品接口非JSON: status={response.status} type={response.headers.get('content-type','')} body={body}",
                        file=sys.stderr,
                    )
                except Exception:
                    print("作品接口响应无法读取", file=sys.stderr)

    page.on("response", on_response)
    try:
        page.goto(f"https://www.douyin.com/user/{sec_uid}", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(8000)
        if not posts:
            page.mouse.wheel(0, 1500)
            page.wait_for_timeout(5000)
        if not posts:
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(10000)
        title = ""
        try:
            title = page.title()
        except Exception:
            pass
        print(f"[{sec_uid[:12]}...] 抓到 {len(posts)} 条 (页面: {title[:40]})")
    finally:
        page.close()
    return posts


def download_video(context, post):
    if not post["play"]:
        return "", "无播放地址"
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{post['id']}_{safe_name(post['desc'], 30)}.mp4"
    dest = VIDEO_DIR / name
    if dest.exists() and dest.stat().st_size > 0:
        return f"videos/{name}", "已归档"
    try:
        resp = context.request.get(
            post["play"],
            headers={"Referer": "https://www.douyin.com/", "User-Agent": UA},
            timeout=120000,
        )
        if resp.status != 200:
            return "", f"下载失败 HTTP {resp.status}"
        body = resp.body()
        if len(body) > MAX_VIDEO_MB * 1024 * 1024:
            return "", f"超过 {MAX_VIDEO_MB}MB 跳过"
        dest.write_bytes(body)
        return f"videos/{name}", "已归档"
    except Exception as exc:
        return "", str(exc)[:120]


def append_archive(post, video_path, note, sec_uid):
    record = dict(post)
    record["sec_uid"] = sec_uid
    record["captured_at"] = datetime.now().isoformat(timespec="seconds")
    record["video_path"] = video_path
    record["video_status"] = note
    with ARCHIVE_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_html(post, video_path, note):
    title = html.escape(post["desc"] or "抖音新视频")
    cover = html.escape(post["cover"])
    parts = [
        "<div style='font-family:-apple-system,BlinkMacSystemFont,sans-serif;font-size:15px;line-height:1.6'>",
        "<h3 style='margin:0 0 10px;color:#222'>抖音新视频提醒</h3>",
    ]
    if cover:
        parts.append(f"<img src='{cover}' style='max-width:100%;border-radius:8px' alt='封面'/><br/>")
    parts.append(f"<p style='margin:10px 0;color:#333'>{title}</p>")
    parts.append(f"<p style='margin:6px 0'><a href='{html.escape(post['url'])}'>打开原视频</a></p>")
    if video_path:
        raw = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{video_path}"
        parts.append(f"<p style='margin:6px 0'><a href='{html.escape(raw)}'>下载归档视频（防删）</a></p>")
        parts.append(f"<p style='margin:6px 0;color:#888;font-size:12px'>归档：{html.escape(note)}</p>")
    elif note:
        parts.append(f"<p style='margin:6px 0;color:#999;font-size:12px'>归档状态：{html.escape(note)}</p>")
    parts.append("</div>")
    return "".join(parts)


def send_health_alert(text):
    if not WXPUSHER_TOKEN or not WXPUSHER_UID:
        print("未配置 WXPUSHER_TOKEN / WXPUSHER_UID，跳过健康告警")
        return
    payload = json.dumps(
        {
            "appToken": WXPUSHER_TOKEN,
            "content": text,
            "summary": text[:60],
            "contentType": 1,
            "uids": [WXPUSHER_UID],
            "verifyPayType": 0,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://wxpusher.zjiecode.com/api/send/message",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        print(f"健康告警推送: {json.dumps(result, ensure_ascii=False)[:120]}")
    except Exception as exc:
        print(f"健康告警推送失败: {exc}", file=sys.stderr)


def send_wxpusher(post, video_path, note):
    if not WXPUSHER_TOKEN or not WXPUSHER_UID:
        print("未配置 WXPUSHER_TOKEN / WXPUSHER_UID，跳过推送")
        return False
    payload = json.dumps(
        {
            "appToken": WXPUSHER_TOKEN,
            "content": build_html(post, video_path, note),
            "summary": (post["desc"] or "抖音新视频")[:80],
            "contentType": 2,
            "uids": [WXPUSHER_UID],
            "url": post["url"],
            "verifyPayType": 0,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://wxpusher.zjiecode.com/api/send/message",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        ok = result.get("success") or result.get("code") == 1000
        print(f"推送结果: {json.dumps(result, ensure_ascii=False)[:200]}")
        return bool(ok)
    except Exception as exc:
        print(f"推送失败: {exc}", file=sys.stderr)
        return False


def run_round(browser):
    """一轮 = 游客哨兵检测 + （仅在确认有新作品时）Cookie 轮完整抓取下载。

    返回状态字符串：sentinel_fail / healthy / cookie_fail / cookie_ok
    """
    state = load_state()
    first = not state.get("initialized") and not any(state["seen"].get(u) for u in SEC_USER_IDS)

    # 1) 哨兵：游客分享页，零 Cookie 消耗
    sentinel_ok = False
    sentinel_results = {}
    sentinel_ctx = browser.new_context(
        user_agent=SENTINEL_UA,
        viewport={"width": 390, "height": 844},
        locale="zh-CN",
    )
    try:
        for sec_uid in SEC_USER_IDS:
            try:
                found = collect_sentinel(sentinel_ctx, sec_uid)
            except Exception as exc:
                print(f"哨兵访问失败 [{sec_uid[:12]}...]: {exc}", file=sys.stderr)
                found = {}
            sentinel_results[sec_uid] = found
            if found:
                sentinel_ok = True
            print(f"[哨兵 {sec_uid[:12]}...] 看到 {len(found)} 条作品")
    finally:
        sentinel_ctx.close()

    if not sentinel_ok:
        return "sentinel_fail", {}

    # 2) 首次运行：以哨兵结果建立基线，不推送
    if first:
        for sec_uid, found in sentinel_results.items():
            state["seen"].setdefault(sec_uid, []).extend(found.keys())
        state["initialized"] = True
        save_state(state)
        print("首次运行：哨兵基线已建立，不推送历史内容")
        return "healthy", {}

    # 3) 与去重状态比对，找出新作品
    pending = {}
    for sec_uid, found in sentinel_results.items():
        if not state["seen"].get(sec_uid):
            # 新增监控目标：先建立该账号基线，不推送历史作品
            state["seen"][sec_uid] = list(found.keys())
            print(f"[新目标 {sec_uid[:12]}...] 基线已建立：{len(found)} 条历史作品不推送")
            continue
        known = set(state["seen"].get(sec_uid, []))
        fresh = {k: v for k, v in found.items() if k not in known}
        if fresh:
            pending[sec_uid] = fresh
            for fid, fdesc in fresh.items():
                print(f"[哨兵 {sec_uid[:12]}...] 发现新作品 {fid} {fdesc[:30]}")

    if not pending:
        print("哨兵：无新作品，本轮不消耗 Cookie")
        return "healthy", {}

    # 4) Cookie 轮：完整抓取 + 下载归档推送
    if not DOUYIN_COOKIE:
        print("发现新作品但未配置 DOUYIN_COOKIE，无法抓取详情", file=sys.stderr)
        return "cookie_fail", pending

    all_new = []
    cookie_ok = True
    cookie_ctx = browser.new_context(
        user_agent=UA,
        viewport={"width": 1707, "height": 960},
        locale="zh-CN",
    )
    try:
        cookie_ctx.add_cookies(cookie_to_storage(DOUYIN_COOKIE))
        for sec_uid in SEC_USER_IDS:
            posts = collect_user_posts(cookie_ctx, sec_uid)
            if not posts:
                print(f"[Cookie 轮 {sec_uid[:12]}...] 抓到 0 条", file=sys.stderr)
                cookie_ok = False
                continue
            known = set(state["seen"].get(sec_uid, []))
            fresh = [dict(x, _sec_uid=sec_uid) for x in posts if x["id"] not in known]
            # 新鲜度闸门：网页接口偶尔返回更深的历史列表，老视频不得推送。
            # 只推 48 小时内发布的作品；更老的静默标记已见，避免误报。
            now_ts = time.time()
            stale = []
            for x in fresh:
                ct = x.get("create_time")
                if ct and now_ts - int(ct) > 48 * 3600:
                    stale.append(x)
                else:
                    all_new.append(x)
            if stale:
                print(
                    f"[Cookie 轮 {sec_uid[:12]}...] 过滤 {len(stale)} 条旧视频"
                    f"（发布超 48h，静默标记不推送）",
                    file=sys.stderr,
                )
            state["seen"].setdefault(sec_uid, []).extend([x["id"] for x in fresh])

        all_new.sort(key=lambda x: x.get("create_time") or 0)
        for post in all_new:
            sec_uid = post.pop("_sec_uid", "")
            ct = post.get("create_time")
            if ct:
                lag = int(time.time() - int(ct))
                print(f"[时效] {post['id']} 发布到检测 {lag//60}m{lag%60:02d}s")
            video_path, note = download_video(cookie_ctx, post)
            append_archive(post, video_path, note, sec_uid)
            send_wxpusher(post, video_path, note)
            print(f"已处理 {post['id']} {post['desc'][:24]} 归档={note}")
    finally:
        save_state(state)
        cookie_ctx.close()

    print(f"本轮完成，新增 {len(all_new)} 条")
    return ("cookie_ok" if cookie_ok else "cookie_fail"), pending


def main():
    repeat = max(1, int(os.environ.get("REPEAT", "1")))
    interval = max(0, int(os.environ.get("INTERVAL_SECONDS", "0")))
    if not DOUYIN_COOKIE:
        print("未配置 DOUYIN_COOKIE：哨兵可运行，但无法抓取视频详情/下载")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        for i in range(repeat):
            status = "sentinel_fail"
            pending = {}
            try:
                status, pending = run_round(browser)
            except Exception as exc:
                status = "sentinel_fail"
                print(f"第 {i + 1} 次检查失败: {exc}", file=sys.stderr)
            state = load_state()
            if status == "sentinel_fail":
                state["sentinel_streak"] = state.get("sentinel_streak", 0) + 1
                if state.get("sentinel_streak", 0) >= 3 and not state.get("sentinel_alert_sent"):
                    send_health_alert(
                        f"抖音监控异常：哨兵通道已连续 {state['sentinel_streak']} 轮无法获取作品列表"
                        "（分享页被风控或网络异常）。检测暂时失效，恢复后会自动通知。"
                    )
                    state["sentinel_alert_sent"] = True
            else:
                if state.get("sentinel_alert_sent"):
                    send_health_alert("抖音监控已恢复：哨兵通道正常。")
                state["sentinel_streak"] = 0
                state["sentinel_alert_sent"] = False
            if status == "cookie_fail":
                if not state.get("cookie_alert_sent"):
                    titles = "、".join(
                        f"《{(v or '无标题')[:20]}》" for ids in pending.values() for v in ids.values()
                    )
                    send_health_alert(
                        f"发现新视频：{titles or '（待确认）'}。但当前 Cookie 已失效，无法下载归档。"
                        "请重新登录抖音网页版并复制新 Cookie 发给助手，换好后会自动补推。"
                    )
                    state["cookie_alert_sent"] = True
            elif status == "cookie_ok":
                if state.get("cookie_alert_sent"):
                    send_health_alert(
                        "Cookie 已更新，抖音监控恢复：本轮成功抓取下载，发现的新视频已自动补推到微信。"
                    )
                state["cookie_alert_sent"] = False
            save_state(state)
            if i < repeat - 1 and interval:
                time.sleep(interval)
        try:
            browser.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
