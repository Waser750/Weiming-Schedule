"""Fictional campus events, generated only on the first start of the demo database."""
from datetime import date, timedelta
from pathlib import Path

from .importer import ingest
from .store import mutate, meta, snapshot


def seed(db, dest):
    if meta(db, "version", 0):
        return
    rows = []

    def item(key, kind, label, title, delta, time, tags, desc, **kw):
        due = (date.today()+timedelta(days=delta)).isoformat() if delta is not None else ""
        rows.append(dict(id=key, source=kind, label=label, title=title, due=due,
                         time=time, tags=tags.split(), desc=desc, **kw))

    item("field", "teaching", "自然观察入门", "提交微型生态观察记录", 0, "16:00", "作业 课程",
         "整理清晨与黄昏两组数据，附一张比较图。提交前检查坐标单位和观察时长。", priority="p1", files=["brief.txt"])
    item("group", "wechat", "观察小组", "生态观察记录提交提醒", 0, "16:00", "作业",
         "报告末尾需要写一条可以用下次观察验证的假设。", merge_into="teaching:field")
    item("print", "mail", "校园艺术中心", "春池版画工作坊报名", 0, "18:30", "报名 活动",
         "在艺术中心前台登记。体验课材料由工作室提供，请自带围裙。")
    item("listen", "mp", "山野放映社", "湖畔放映会 · 寻找城市里的鸟", 0, "20:00", "活动",
         "地点在水岸剧场。若遇降雨则移至玻璃厅，入场前请将手机调至静音。")
    item("vector", "teaching", "图形设计基础", "完成海报的两组配色方案", 1, "12:00", "作业",
         "设计一套日间和夜间可读的配色，并附对比度测试。")
    item("reading", "wechat", "山海读书会", "共读会 · 河流与城市", 1, "19:00", "活动",
         "在南庭小厅集合，每人带来一段喜欢的文字。")
    item("talk", "mp", "校园科学馆", "从一粒沙看海岸的变迁", 2, "14:30", "讲座",
         "科学馆圆厅，凭预约凭证入场。")
    item("gear", "mail", "图书与设备中心", "归还借用的录音设备", 3, "17:00", "通知",
         "检查电池、存储卡与转接线，一并交回器材室。")
    item("quiz", "teaching", "艺术史概论", "艺术史随堂考试", 5, "10:00", "考试",
         "复习图像分析和材料辨识，携带书写工具。", priority="p1")
    item("walk", "wechat", "行走社", "周末徒步集合地点待确认", None, "", "活动",
         "路线因天气调整，等领队确认新集合点。")
    item("done", "teaching", "创意写作", "交短篇故事初稿", -1, "21:00", "作业",
         "故事初稿已提交，等待互评。", submission="submitted")
    item("library", "mail", "图书与设备中心", "预约阅览室", -2, "09:00", "通知", "已完成预约。")
    with db:
        ingest(db, [(rows, Path(__file__).resolve().parents[1]/"examples")], dest)
    with db:
        key = next(e["id"] for e in snapshot(db)["events"] if e["main"]=="mail:library")
        mutate(db, dict(op="state", id=key, state="done", version=meta(db,"version")))
