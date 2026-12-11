"""补推第三位账号最新视频"""
import json
import douyin_browser_monitor as m

VID = "7697856541785013233"
post = {
    "id": VID,
    "desc": "#街头特斯拉 #飞行汽车#中国人能飞 #搞笑视频（炒饭加火腿最新视频）",
    "cover": "",
    "url": f"https://www.douyin.com/video/{VID}",
}
m.send_wxpusher(post, "videos/7697856541785013233_#街头特斯拉 #飞行汽车#中国人能飞 #搞笑视频.mp4", "已归档")
