"""抖音主页监控：发现新作品 -> 归档视频 -> 微信推送封面和链接。"""

import asyncio
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from f2.apps.douyin.handler import DouyinHandler

SEC_USER_ID = os.environ.get("SEC_USER_ID", "MS4wLjABAAAAa_UlbPfRYdg6TNfvYtncjxB9rsNnNqn8nmkpSEwG1z4")
DOUYIN_COOKIE = os.environ.get("DOUYIN_COOKIE", "").strip()
WXPUSHER_TOKEN = os.environ.get("WXPUSHER_TOKEN", "")
WXPUSHER_UID = os.environ.get("WXPUSHER_UID", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "ABCD336/ths-monitor")
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")

BASE_DIR = Path(os.environ.get("WORKDIR", "."))
STATE_PATH = BASE_DIR / "douyin_state.json"
ARCHIVE_PATH = BASE_DIR / "douyin_archive.jsonl"
VIDEO_DIR = BASE_DIR / "videos"
MAX_POSTS = int(os.environ.get("MAX_POSTS", "10"))
MAX_VIDEO_MB = float(os.environ.get("MAX_VIDEO_MB", "60"))
DOWNLOAD_VIDEO = os.environ.get("DOWNLOAD_VIDEO", "1") == "1"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"


def load_state():
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("seen", [])
                return data
        except Exception:
            pass
    return {"seen": [], "initialized": False}


def save_state(state):
    state["seen"] = list(dict.fromkeys(state["seen"]))[-500:]
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_name(text, limit=60):
    text = re.sub(r"[\\/:*?\"<>|\r\n\t]", "_", text or "").strip()
    text = re.sub(r"_+", "_", text)
    return text[:limit] or "post"


def pick_url(url_list):
    if isinstance(url_list, str):
        return url_list
    if isinstance(url_list, list):
        for url in reversed(url_list):
            if isinstance(url, str) and url.startswith("http"):
                return url
    return ""


def normalize_post(item):
    if not isinstance(item, dict):
        return None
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


async def fetch_posts():
    kwargs = {
        "headers": {
            "User-Agent": UA,
            "Referer": "https://www.douyin.com/",
            "Cookie": DOUYIN_COOKIE,
        },
        "proxies": {"http://": None, "https://": None},
        "timeout": 20,
        "cookie": DOUYIN_COOKIE,
        "max_retries": 3,
    }
    posts = []
    async for batch in DouyinHandler(kwargs).fetch_user_post_videos(
        SEC_USER_ID, 0, 0, min(MAX_POSTS, 20), MAX_POSTS
    ):
        try:
            raw = batch._to_raw()
        except Exception:
            raw = {}
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                raw = {}
        if not isinstance(raw, dict):
            continue
        for item in raw.get("aweme_list") or []:
            post = normalize_post(item)
            if post and post not in posts:
                posts.append(post)
        if len(posts) >= MAX_POSTS:
            break
    return posts[:MAX_POSTS]


def download_file(url, dest):
    if not url:
        return False, "没有可下载地址"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": "https://www.douyin.com/",
            "Accept": "*/*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            length = int(resp.headers.get("Content-Length") or 0)
            if length and length > MAX_VIDEO_MB * 1024 * 1024:
                return False, f"视频超过 {MAX_VIDEO_MB}MB，跳过下载"
            data = resp.read(int(MAX_VIDEO_MB * 1024 * 1024) + 1)
            if len(data) > MAX_VIDEO_MB * 1024 * 1024:
                return False, f"视频超过 {MAX_VIDEO_MB}MB，跳过下载"
        dest.write_bytes(data)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def archive_video(post):
    """返回 (仓库内相对路径, 说明)。失败不影响推送。"""
    if not DOWNLOAD_VIDEO or not post["play"]:
        return "", "未下载"
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{post['id']}_{safe_name(post['desc'], 30)}.mp4"
    dest = VIDEO_DIR / name
    if dest.exists() and dest.stat().st_size > 0:
        return f"videos/{name}", "已归档"
    ok, reason = download_file(post["play"], dest)
    if not ok:
        if dest.exists():
            dest.unlink(missing_ok=True)
        return "", reason
    return f"videos/{name}", "已归档"


def append_archive(post, video_path, note):
    record = dict(post)
    record["captured_at"] = datetime.now().isoformat(timespec="seconds")
    record["video_path"] = video_path
    record["video_status"] = note
    with ARCHIVE_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_html(post, video_path, note):
    title = html.escape(post["desc"] or "抖音新视频")
    cover = html.escape(post["cover"])
    raw_url = (
        f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{video_path}"
        if video_path
        else ""
    )
    parts = [
        "<div style='font-family:-apple-system,BlinkMacSystemFont,sans-serif;font-size:15px;line-height:1.6'>",
        "<h3 style='margin:0 0 10px;color:#222'>抖音新视频提醒</h3>",
    ]
    if cover:
        parts.append(
            f"<img src='{cover}' style='max-width:100%;border-radius:8px' alt='封面'/><br/>"
        )
    parts.append(f"<p style='margin:10px 0;color:#333'>{title}</p>")
    parts.append(
        f"<p style='margin:6px 0'><a href='{html.escape(post['url'])}'>打开原视频</a></p>"
    )
    if raw_url:
        parts.append(
            f"<p style='margin:6px 0'><a href='{html.escape(raw_url)}'>下载归档视频（博主删了也能看）</a></p>"
        )
        parts.append(
            f"<p style='margin:6px 0;color:#888;font-size:12px'>归档状态：{html.escape(note)}</p>"
        )
    elif note:
        parts.append(
            f"<p style='margin:6px 0;color:#999;font-size:12px'>归档状态：{html.escape(note)}</p>"
        )
    parts.append("</div>")
    return "".join(parts)


def send_wxpusher(post, video_path, note):
    if not WXPUSHER_TOKEN or not WXPUSHER_UID:
        print("未配置 WXPUSHER_TOKEN / WXPUSHER_UID，跳过推送")
        return False
    summary = (post["desc"] or "抖音新视频")[:80]
    payload = json.dumps(
        {
            "appToken": WXPUSHER_TOKEN,
            "content": build_html(post, video_path, note),
            "summary": summary,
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
        success = result.get("success") or result.get("code") == 1000
        print(f"推送结果: {json.dumps(result, ensure_ascii=False)[:300]}")
        return bool(success)
    except Exception as exc:
        print(f"推送失败: {exc}", file=sys.stderr)
        return False


def run_check():
    if not DOUYIN_COOKIE:
        print("未配置 DOUYIN_COOKIE，抖音接口会返回 403，请先添加该 Secret")
        return
    state = load_state()
    posts = asyncio.run(fetch_posts())
    if not posts:
        print("没有抓到作品，可能是 Cookie 失效或接口风控")
        return
    seen = set(state["seen"])
    fresh = [p for p in posts if p["id"] not in seen]
    if not state.get("initialized"):
        state["initialized"] = True
        state["seen"] = [p["id"] for p in posts]
        save_state(state)
        print(f"首次运行：记录 {len(posts)} 条已存在作品，不推送历史内容")
        return
    for post in reversed(fresh):
        video_path, note = archive_video(post)
        append_archive(post, video_path, note)
        send_wxpusher(post, video_path, note)
        state["seen"].append(post["id"])
        save_state(state)
        print(f"已处理 {post['id']} {post['desc'][:30]} 归档={note}")
    if fresh:
        print(f"本次新增 {len(fresh)} 条")


def main():
    repeat = max(1, int(os.environ.get("REPEAT", "1")))
    interval = max(0, int(os.environ.get("INTERVAL_SECONDS", "0")))
    for i in range(repeat):
        try:
            run_check()
        except Exception as exc:
            print(f"第 {i + 1} 次检查失败: {exc}", file=sys.stderr)
        if i < repeat - 1 and interval:
            time.sleep(interval)


if __name__ == "__main__":
    main()
