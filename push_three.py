"""一次性：把三位账号的最新视频推送到微信"""
import json
import douyin_browser_monitor as m

WANT = ["7717619478003183464", "7717572860097410703", "7697856541785013233"]
found = {}
for line in open("douyin_archive.jsonl", encoding="utf-8"):
    d = json.loads(line)
    for k in (d.get("aweme_id"), d.get("id"), d.get("video_id")):
        if k in WANT:
            found[k] = d
print("匹配到", len(found), "条:", list(found.keys()))
for vid in WANT:
    d = found.get(vid)
    if not d:
        print(f"{vid}: 归档中无记录，跳过")
        continue
    post = {
        "id": vid,
        "desc": d.get("desc") or "抖音视频",
        "cover": d.get("cover") or d.get("cover_url") or "",
        "url": d.get("url") or f"https://www.douyin.com/video/{vid}",
    }
    print("字段:", {k: (v or '')[:60] for k, v in d.items() if k in ('cover','url','video_path','video_status','note')})
    m.send_wxpusher(post, d.get("video_path") or "", d.get("video_status") or d.get("note") or "")
