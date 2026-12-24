"""Expand WeChat merged-forward messages (recorditem) into visible, bounded rows.

Read only visible fields. Never fetch links, never execute scripts, never expose account ids.
"""
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

MAX_XML = 16 * 1024 * 1024
MAX_ITEMS = 2000
MAX_DEPTH = 6
DTYPES = {"1": "文本", "2": "图片", "3": "语音", "4": "视频", "5": "链接", "6": "位置",
          "8": "文件", "17": "合并转发", "37": "表情"}


def parse(text):
    if len(text) > MAX_XML or re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError("合并转发过大或存在实体")
    return ET.fromstring(text)


def visible(node, name):
    return (node.findtext(name) or "").strip()


def record_of(node):
    embedded = node.find("recordinfo")
    return embedded if embedded is not None else parse((node.text or "").strip())


def public(url):
    try:
        parsed = urlsplit(url)
        return (parsed.scheme in ("https", "http") and parsed.hostname
                and not parsed.username and not parsed.password and len(url) < 8192)
    except ValueError:
        return False


def _walk_datalist(items, level, prefix, rows, gaps):
    if level > MAX_DEPTH:
        raise ValueError("转发嵌套超过 %d 级" % MAX_DEPTH)
    children = items.findall("dataitem")
    if not children or items.get("count", str(len(children))) != str(len(children)):
        gaps.append(prefix + "转发条数不符或空记录")
    for idx, item in enumerate(children, 1):
        if len(rows) >= MAX_ITEMS:
            raise ValueError("合并转发超过 %d 项" % MAX_ITEMS)
        key = prefix + str(idx)
        kind = item.get("datatype", "")
        title = visible(item, "datatitle")
        summary = visible(item, "datadesc")
        size = visible(item, "datasize")
        digest = visible(item, "fullmd5").lower()
        label = DTYPES.get(kind, "其他类型 " + kind)
        url = visible(item, "link") or visible(item, "weburlitem/link")
        desc = " ".join(dict.fromkeys(v for v in (title, summary) if v))
        if kind == "6":
            loc = item.find("locitem")
            if loc is not None:
                desc += " " + (loc.get("poiname") or loc.get("label") or "")
        if kind == "1" and not desc:
            gaps.append(key + " 无可见文字")
        if kind in ("2", "3", "4", "8") or label.startswith("其他"):
            desc += "【仅消息信息，是否取得附件另见清单】"
        rows.append(dict(
            key=key, kind=kind, label=label, title=title, desc=desc,
            sender=visible(item, "sourcename"), when=visible(item, "sourcetime"),
            url=url if public(url) else "",
            size=int(size) if re.fullmatch("[0-9]{1,16}", size) else 0,
            digest=digest if re.fullmatch("[a-f0-9]{32}", digest) else ""))
        if kind == "17":
            sub = item.find("recordxml")
            if sub is None:
                gaps.append(key + " 嵌套内容未附带")
            else:
                try:
                    _walk_datalist(record_of(sub).find("datalist"), level + 1, key + ".", rows, gaps)
                except (ValueError, ET.ParseError, AttributeError):
                    gaps.append(key + " 嵌套转发不完整")


def forward(text):
    """Parse one recorditem payload -> (rows, gaps). Bounded and tolerant of malformed input."""
    rows, gaps = [], []
    try:
        root = parse(text[text.index("<msg"):])
        record = root.find(".//recorditem")
        if record is None:
            raise ValueError("无记录正文")
        datalist = record_of(record).find("datalist")
        if datalist is None:
            raise ValueError("缺少记录列表")
        _walk_datalist(datalist, 0, "", rows, gaps)
    except (ValueError, ET.ParseError, OverflowError, AttributeError):
        gaps.append("合并转发无法完整展开")
    return rows, gaps


def render(rows, gaps):
    lines = ["【合并转发原文，以下为转述，按原消息日期核实】"]
    for row in rows:
        lines.append(" ".join(a for a in ("#" + row["key"], row["label"], row["when"],
                                          row["sender"], row["desc"], row["url"]) if a))
    lines.extend("【转发缺口】" + gap for gap in gaps)
    return "\n".join(lines)
