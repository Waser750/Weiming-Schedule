"""Opt-in, single-host public pages and bounded HTTPS image retrieval. No login state."""
import datetime as dt
import http.client
import re
import time
from urllib.parse import urlsplit, urljoin
from backend.files import detect
from .content import Page, article_link, title, IMAGES
from .__main__ import record

SITE = "mp.weixin.qq.com"
IMAGE_HOSTS = {"mmbiz.qpic.cn", "mmbiz.qlogo.cn", "mmecoa.qpic.cn"}
IMAGE_TYPES = {i[1:] for i in IMAGES}
PAGE_BYTES = 6 * 1024**2
IMAGE_BYTES = 12 * 1024**2


def fetch(url, picture=False):
    """Do not follow redirects, intercept challenges or read browser cookies."""
    u = urlsplit(url)
    hosts = IMAGE_HOSTS if picture else {SITE}
    if u.scheme != "https" or u.netloc not in hosts or not u.path.startswith("/") or u.path.startswith("//"):
        raise ValueError("来源不在允许范围")
    if not picture and not article_link(url):
        raise ValueError("不是有效的公开文章地址")
    if not url.isascii() or re.search(r"[\s\\\x00-\x1f]", url) or len(url)>8192:
        raise ValueError("链接格式无效")
    conn = http.client.HTTPSConnection(u.netloc, timeout=12)
    try:
        conn.request("GET", u.path+("?"+u.query if u.query else ""), headers={
            "User-Agent":"WeimingSchedule/1.0 (local public article reader)", "Accept-Encoding":"identity"})
        with conn.getresponse() as res:
            mime = res.getheader("Content-Type","").split(";")[0].strip().lower()
            if res.status != 200:
                raise ValueError(f"HTTP {res.status}")
            if not (mime.startswith("image/") if picture else mime=="text/html"):
                raise ValueError("内容类型不符")
            limit = IMAGE_BYTES if picture else PAGE_BYTES
            body = res.read(limit+1)
            if not body or len(body)>limit:
                raise ValueError("响应为空或超过限制")
            return body
    finally:
        conn.close()


def published(page, raw):
    for value in ("".join(page.published), page.meta.get("article:published_time","")):
        m = re.search(r"(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})",value)
        if m:
            try:
                return dt.date(*map(int,m.groups())).isoformat()
            except ValueError:
                pass
    match = re.search(r"""\b(?:ct|publish_time)\s*[:=]\s*["']?([1-2]\d{9})\b""",raw)
    return dt.datetime.fromtimestamp(int(match[1]),dt.timezone(dt.timedelta(hours=8))).date().isoformat() if match else ""


def pull(entry, media, images, budget):
    link = article_link(entry["url"])
    if not link:
        raise ValueError("无效推文")
    raw = fetch(link).decode("utf-8-sig")
    page = Page(raw)
    if not page.post_text:
        raise ValueError("无正文或需要在客户端核对")
    headline = title("".join(page.title) or page.meta.get("og:title") or "".join(page.fallback_title))
    account = title("".join(page.account) or page.meta.get("author"))
    if not headline or not account or account == "None":
        raise ValueError("缺少标题或来源")
    if entry.get("verified") and (account != entry["account"] or headline != title(entry["title"])):
        raise ValueError("来源或标题与主页不一致")
    date = published(page,raw) or entry.get("date","")
    docs, missing, parts, seen = [], [], [], set()
    for x in page.post_text:
        if isinstance(x,str) or x[0]!="image":
            parts.append(x)
            continue
        _, value, alt = x
        remote = urljoin(link, value)
        if remote in seen:
            continue
        seen.add(remote)
        label = f"图 {len(seen)}"
        if not images:
            parts.append(x)
            missing.append(label+" 未启用图片下载")
            continue
        try:
            if (urlsplit(remote).netloc not in IMAGE_HOSTS or budget["left"]<=0 or
                    budget["bytes"] < IMAGE_BYTES or len(seen)>60):
                raise ValueError("不在范围或已达上限")
            budget["left"] -= 1
            time.sleep(.35)
            data = fetch(remote, True)
            budget["bytes"] -= len(data)
            ext = detect(data,"image")
            if ext not in IMAGE_TYPES:
                raise ValueError("不支持的图片类型")
            notes = []
            media.save(label+"."+ext,data,docs,notes)
            parts.append("\n【"+label+"】"+title(alt)+"\n"+"\n".join(notes)+"\n")
            if any("失败" in n or "缺件" in n for n in notes):
                missing.append(label+" 待人工查看")
        except (OSError, ValueError, http.client.HTTPException):
            missing.append(label+" 未取得")
            parts.append(x)
    page.post_text = parts
    text = page.render(media,docs,base=link)
    if not text.strip() and not docs:
        raise ValueError("没有有效材料")
    if "含媒体或小程序" in text:
        missing.append("含未读取媒体或小程序")
    if "动画仅展开静态图层" in text:
        missing.append("动画顺序待核对")
    if date:
        text = "原文发布时间 "+date+"\n"+text
    if missing:
        text += "\n【待核对】"+"、".join(missing)
    row = record("mp",link.split("&chksm=")[0],headline,text,account,media,docs,link,account=account)
    if date:
        row["articles"][0]["published"]=date
    return row, missing
