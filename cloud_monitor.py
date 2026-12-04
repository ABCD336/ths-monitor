#!/usr/bin/env python3
"""Cloud version: check a Tonghuashun user's posts and push via WeCom group robot webhook."""

import json
import os
import re
import sys
import urllib.request
import urllib.parse
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_URL = "https://c.10jqka.com.cn/user_center/open/api/content/v2/get_by_uid"
STATE_PATH = Path(os.environ.get("STATE_FILE", "state.json"))
ARCHIVE_PATH = Path(os.environ.get("ARCHIVE_FILE", "archive.jsonl"))
USER_CODE = os.environ.get("USER_CODE", "yyktkkw6cx88m6b2056ca")
WEBHOOK = os.environ.get("WECOM_WEBHOOK", "")
SERVERCHAN_KEY = os.environ.get("SERVERCHAN_KEY", "")
WXPUSHER_TOKEN = os.environ.get("WXPUSHER_TOKEN", "")
WXPUSHER_UID = os.environ.get("WXPUSHER_UID", "")
CN_TZ = timezone(timedelta(hours=8))
TYPE_LABELS = {"post": "发言", "short": "短帖", "article": "文章", "notice": "公告", "answer": "回答"}


def load_state():
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"seen_ids": [], "initialized": False}


def save_state(state):
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch_posts():
    body = json.dumps({"user_code": USER_CODE, "page": 1}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Referer": f"https://c.10jqka.com.cn/lgt/user_page/?user_code={USER_CODE}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("status_code") != 0:
        raise RuntimeError(f"接口异常：{data.get('status_msg')}")
    return data.get("data", {}).get("contents", [])


def clean_text(text):
    text = re.sub(r"<[^>]+>", "", text or "")
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def archive_posts(posts):
    if not posts:
        return
    captured_at = datetime.now(CN_TZ).isoformat(timespec="seconds")
    lines = []
    for post in posts:
        info = post.get("info", {})
        abstract = post.get("abstract", {})
        lines.append(json.dumps({
            "id": str(info.get("id")),
            "ctime": info.get("ctime"),
            "type": info.get("type"),
            "content": clean_text(abstract.get("content") or abstract.get("title") or ""),
            "url": info.get("jump_url") or info.get("pc_jump_url"),
            "images": (post.get("image", {}) or {}).get("urls", []),
            "captured_at": captured_at,
        }, ensure_ascii=False))
    with ARCHIVE_PATH.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def format_post(post):
    info = post.get("info", {})
    abstract = post.get("abstract", {})
    content = clean_text(abstract.get("content") or abstract.get("title") or "") or "[图片或附件动态]"
    if len(content) > 500:
        content = content[:500] + "…"
    ctime = info.get("ctime", 0) / 1000
    when = datetime.fromtimestamp(ctime, CN_TZ).strftime("%Y-%m-%d %H:%M") if ctime else "未知时间"
    kind = TYPE_LABELS.get(info.get("type"), "动态")
    url = info.get("jump_url") or info.get("pc_jump_url") or ""
    message = f"**同花顺新动态 · {kind} · {when}**\n\n{content}"
    if url:
        message += f"\n\n[查看原文]({url})"
    for image_url in (post.get("image", {}) or {}).get("urls", []):
        message += f"\n\n![]({image_url})"
    return message


def build_html(post):
    info = post.get("info", {})
    abstract = post.get("abstract", {})
    content = clean_text(abstract.get("content") or abstract.get("title") or "") or "[图片或附件动态]"
    if len(content) > 500:
        content = content[:500] + "…"
    ctime = info.get("ctime", 0) / 1000
    when = datetime.fromtimestamp(ctime, CN_TZ).strftime("%Y-%m-%d %H:%M") if ctime else "未知时间"
    kind = TYPE_LABELS.get(info.get("type"), "动态")
    url = info.get("jump_url") or info.get("pc_jump_url") or ""
    parts = [f"<h3>同花顺新动态 · {kind} · {when}</h3>", f"<p>{content}</p>"]
    if url:
        parts.append(f'<p><a href="{url}">查看原文</a></p>')
    for image_url in (post.get("image", {}) or {}).get("urls", []):
        parts.append(f'<p><img src="{image_url}" style="max-width:100%"></p>')
    return "".join(parts)


def send_wxpusher(post, title):
    if not WXPUSHER_TOKEN or not WXPUSHER_UID:
        return False
    payload = json.dumps({
        "appToken": WXPUSHER_TOKEN,
        "content": build_html(post),
        "summary": title,
        "contentType": 2,
        "uids": [WXPUSHER_UID],
        "verifyPayType": 0,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        "https://wxpusher.zjiecode.com/api/send/message",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if result.get("code") != 1000:
        raise RuntimeError(f"WxPusher 推送失败：{result}")
    return True


def send_serverchan(title, content):
    if not SERVERCHAN_KEY:
        return False
    endpoint = f"https://sctapi.ftqq.com/{SERVERCHAN_KEY}.send"
    payload = f"title={urllib.parse.quote(title)}&desp={urllib.parse.quote(content)}".encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if result.get("code") != 0:
        raise RuntimeError(f"Server酱推送失败：{result}")
    return True


def send_wecom(content):
    if not WEBHOOK:
        raise RuntimeError("缺少 WECOM_WEBHOOK 环境变量")
    payload = json.dumps({"msgtype": "markdown", "markdown": {"content": content}}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(WEBHOOK, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if result.get("errcode") != 0:
        raise RuntimeError(f"企业微信推送失败：{result}")
    return result


def run_check():
    state = load_state()
    posts = fetch_posts()
    current_ids = [str(p["info"]["id"]) for p in posts if p.get("info", {}).get("id")]

    if not state.get("initialized"):
        archive_posts(posts)
        state = {"seen_ids": current_ids[:300], "initialized": True,
                 "last_check": datetime.now(CN_TZ).isoformat(timespec="seconds")}
        save_state(state)
        print(f"初始化：记录 {len(current_ids)} 条已有动态，不推送")
        return

    seen = set(state.get("seen_ids", []))
    new_posts = [p for p in posts if str(p["info"]["id"]) not in seen]
    new_posts.sort(key=lambda p: p.get("info", {}).get("ctime", 0), reverse=True)
    archive_posts(new_posts)

    for post in new_posts[:5]:
        message = format_post(post)
        title = f"同花顺新动态 {datetime.fromtimestamp(post['info'].get('ctime', 0) / 1000, CN_TZ).strftime('%m-%d %H:%M')}"
        if not send_wxpusher(post, title) and not send_serverchan(title, message):
            send_wecom(message)
        print(f"已推送 {post['info']['id']}")

    state = {
        "seen_ids": list(dict.fromkeys(current_ids + [str(p["info"]["id"]) for p in new_posts]))[:300],
        "initialized": True,
        "last_check": datetime.now(CN_TZ).isoformat(timespec="seconds"),
    }
    save_state(state)
    print(f"检查完成：新动态 {len(new_posts)} 条，本轮推送 {min(len(new_posts), 5)} 条")


def main():
    repeat = max(1, int(os.environ.get("REPEAT", "1")))
    interval = max(0, int(os.environ.get("INTERVAL_SECONDS", "0")))
    for i in range(repeat):
        try:
            run_check()
        except Exception as exc:
            print(f"第 {i + 1} 次检查失败：{exc}", file=sys.stderr)
        if i < repeat - 1 and interval:
            time.sleep(interval)


if __name__ == "__main__":
    main()
