"""Import local UTF-8 feeds. No network access or implicit remote downloads."""
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from . import articles, files
from .store import NOW, check, fields, log, meta, pack, put, snapshot, source

LABELS = dict(external="外部消息", mail="邮箱", wechat="微信", teaching="教学网", mp="公众号", manual="导入")
MAX_INPUT = 32 * 1024 * 1024


def text(row, key, maximum):
    value = row.get(key, "")
    check(isinstance(value, str) and len(value) <= maximum and "\x00" not in value,
          f"{key} 应为不超过 {maximum} 字符的字符串")
    return value.strip()


def file_record(folder, relative, dest, label, dry_run):
    check(folder is not None, "附带本地原件的清单请使用命令行导入")
    check(isinstance(relative, str) and relative and ":" not in relative and
          not relative.startswith(("/", "\\")), "附件须为相对路径")
    path = Path(relative.replace("\\", "/"))
    check(not path.is_absolute() and ".." not in path.parts, "附件不能跨目录")
    path = folder / path
    check(path.resolve() == path and path.is_file() and 0 < path.stat().st_size <= files.MAX,
          "附件不存在、路径不安全或超过 48 MiB")
    data = path.read_bytes()
    ext = files.detect(data, path.name)
    check(ext in files.TYPES and path.suffix.lower()[1:].replace("jpeg","jpg") == ext,
          "请核对附件类型及扩展名，仅支持 PDF、图片、Office 和 UTF-8 文本")
    digest = files.sha(data)
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
        final = dest / digest
        check(final.resolve() == final, "附件目录包含链接")
        if not final.exists():
            with tempfile.NamedTemporaryFile(dir=dest, delete=False) as tmp:
                tmp.write(data)
            os.replace(tmp.name, final)
        else:
            check(files.sha(final.read_bytes()) == digest, "已有文件摘要不一致")
    return dict(id=digest, name=path.name, ext=ext, size=len(data), source=label, partial=False)


def normalize(row):
    check(isinstance(row, dict), "每项须为对象")
    kind = text(row, "source", 24) or "manual"
    key = text(row, "id", 512)
    check(kind in LABELS and key, "来源无效或缺少稳定 id")
    ref = f"{kind}:{key}"
    tags = row.get("tags", [])
    check(isinstance(tags, list) and all(isinstance(t, str) for t in tags), "标签应为字符串数组")
    title = text(row, "title", 500)
    if not tags:
        tags = [tag for tag in ("作业", "考试", "活动", "报名", "讲座", "通知") if tag in title]
    values = fields(dict(title=title, desc=text(row, "desc", 49999), tags=tags or ["日程"],
                         due=text(row, "due", 10), time=text(row, "time", 5),
                         priority=text(row, "priority", 2) or "p2"))
    url = text(row, "link", 8192)
    if url:
        parsed = urlsplit(url)
        check(parsed.scheme == "https" and url.startswith("https://") and parsed.hostname
              and not parsed.username and not parsed.password and "\\" not in url
              and not any(ord(c) <= 32 for c in url), "只接受无凭据的 HTTPS 链接")
        if parsed.hostname == "mp.weixin.qq.com" and articles.clean(url):
            url = articles.clean(url)["url"]
    values.update(label=text(row, "label", 150) or LABELS[kind], source=kind, link=url,
                  submission="submitted" if row.get("submission") == "submitted" else "")
    return ref, values


def load(path):
    path = Path(path).resolve(strict=True)
    check(path.is_file() and path.stat().st_size <= MAX_INPUT, "请选择 32 MiB 以内的 JSON 清单")
    return json.loads(path.read_text("utf-8-sig")), path.parent


def ingest(db, batches, dest, *, dry_run=False, version=None):
    """Every supplied list shares one transaction. A missing record never deletes a source."""
    db.execute("begin immediate")
    rev = meta(db, "version", 0)
    check(version is None or version == rev, "数据已更新，请刷新页面")
    stamp = NOW()
    info = meta(db, "info")
    attachments, posts = meta(db, "attachments", {}), meta(db, "article_links", {})
    pending = meta(db, "dedup_pending", {})
    seen, merges = set(), {}
    before = {ref:json.loads(p) for ref, p in db.execute("SELECT ref,payload FROM sources")}
    for records, folder in batches:
        check(isinstance(records, list), "清单必须是 JSON 数组")
        for n, row in enumerate(records, 1):
            try:
                ref, payload = normalize(row)
                check(ref not in seen, "同批有重复的 source:id")
                seen.add(ref)
                for key in ("articles", "files"):
                    check(isinstance(row.get(key, []), list), f"{key} 应为数组")
                linked = {a["id"]:a for a in posts.get(ref, [])}
                for raw in row.get("articles", []):
                    check(isinstance(raw, dict), "推文必须是对象")
                    item = articles.article(raw)
                    check(item, "无效的微信推文链接")
                    linked[item["id"]] = item
                if linked:
                    posts[ref] = list(linked.values())
                docs = {a["id"]:a for a in attachments.get(ref, [])}
                for name in row.get("files", []):
                    doc = file_record(folder, name, dest, payload["label"], dry_run)
                    docs[doc["id"]] = doc
                if docs:
                    attachments[ref] = list(docs.values())
                payload["assets"] = [list(docs), list(linked)]
                previous = before.get(ref, {})
                unchanged = payload == {k:v for k,v in previous.items() if k != "updated"}
                payload["updated"] = previous["updated"] if unchanged else stamp
                source(db, ref, payload)
                info["feeds"][LABELS[payload["source"]]] = stamp
                target = text(row, "merge_into", 550)
                if target:
                    merges[ref] = target if ":" in target else payload["source"] + ":" + target
            except (ValueError, TypeError, OSError) as exc:
                raise ValueError(f"第 {n} 项导入失败，{exc}") from exc

    check(seen, "清单为空，未改变看板")
    put(db, "attachments", attachments)
    put(db, "article_links", posts)
    groups = {e["main"]:e for e in snapshot(db)["events"]}
    merged = 0
    for child, target in merges.items():
        check(target in seen and target not in merges and target != child, "合并目标必须是当批独立主项")
        # Do not override an existing grouping or a user's explicit split.
        if child not in groups or target not in groups:
            owners = dict(db.execute("SELECT main,parent FROM events"))
            check(target in groups and owners.get(child) == groups[target]["id"],
                  "合并关系已变，请手动核对")
            continue
        a, b = groups[child], groups[target]
        if (any(e["status"] != "open" or e["edits"] or e["reviewed"] or e["conflict"] or
                meta(db, "split:"+e["id"]) for e in (a, b))
                or len(a["refs"]) != 1
                or any(len({r.get(k) for r in a["refs"]+b["refs"] if r.get(k)}) > 1
                       for k in ("due","time"))
                or any(a.get(k) and not b.get(k) for k in ("due", "time"))):
            pending[child] = "未自动合并，请核对「"+b["title"]+"」的日期和人工修改记录。"
            continue
        db.execute("UPDATE events SET parent=? WHERE id=?", (b["id"], a["id"]))
        b["refs"].extend(a["refs"])
        log(db, b["id"], "导入时合并来源 · "+a["title"])
        pending.pop(child, None)
        merged += 1
    put(db, "dedup_pending", pending)
    info.update(stamp=stamp, count=len(seen), merged=merged)
    put(db, "info", info)
    put(db, "version", rev+1)
    result = dict(count=len(seen), added=len(seen-before.keys()), merged=merged,
                  pending=len(pending), dry_run=dry_run)
    if dry_run:
        db.rollback()
    return result
