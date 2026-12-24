"""Opt-in local WeChat 4.x collection: decrypted databases, messages, files and images.

Enabled only when the config sets `local: true` and the CLI passes `--local`.
The client must be logged in for key extraction; every call is read-only.
"""
import hashlib
import json
import re
from pathlib import Path

from pipeline.workflow import require
from .content import digest, title
from .__main__ import record
from . import wechat_db
from .direct import export_images, export_messages, names_map, _local_file_index
from .media import inventory, reconcile
from .skip import SkipPolicy

CACHE = "local"
KEYS = "keys.json"
IMAGE_KEYS = "image-key.json"
DECRYPTED = "decrypted"
TEXTUAL = {".txt", ".md", ".csv", ".py", ".json", ".log", ".tex", ".c", ".cpp", ".h"}


def resolve_root(home, cfg):
    """Return the db_storage path: explicit local_db or auto-detected from config ini."""
    value = cfg.get("local_db") or ""
    if value:
        path = Path(value).expanduser()
        require(path.is_absolute() and path.is_dir(), "local_db 需为存在的绝对路径")
        return path
    auto = wechat_db.auto_db_dir()
    require(auto is not None, "未能自动定位微信数据目录，请在配置中填写 local_db")
    return Path(auto)


def ensure_keys(base, db_dir):
    cache = base / CACHE / KEYS
    try:
        keys = json.loads(cache.read_text("utf-8"))
        if keys.get("_db_dir") == str(db_dir):
            return keys
    except (OSError, ValueError):
        pass
    return wechat_db.discover_keys(db_dir, cache)


def policy_for(cfg):
    return SkipPolicy(names=cfg.get("skip_chats", []), pinned=cfg.get("skip_groups", {}))


def _extract_text(path, ext):
    """Bounded text extraction for downloaded chat files. No macros or external converters."""
    try:
        if ext == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                return ""
            reader = PdfReader(str(path))
            return "\n".join((page.extract_text() or "") for page in reader.pages[:40])
        if ext == ".docx":
            from backend.files import office_text
            return office_text(path.read_bytes(), "docx")
        if ext == ".xlsx":
            import openpyxl
            book = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
            out = []
            for sheet in book.worksheets[:3]:
                out.append("## " + sheet.title)
                for row in sheet.iter_rows(max_row=200, values_only=True):
                    cells = [str(c) for c in row if c is not None]
                    if cells:
                        out.append(" | ".join(cells))
            return "\n".join(out)
        if ext in TEXTUAL:
            return path.read_text(encoding="utf-8", errors="replace")[:200_000]
    except Exception:
        return ""
    return ""


def _normalize_text(text):
    if re.search(r"[\ud800-\udfff]", text):
        text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return text, text.count("\ufffd")


def _file_entries(item):
    """Flatten one exported message into file-manifest entries."""
    when, chat = item.get("t", ""), item.get("chat", "")
    chat_hash, sender = item.get("chat_hash", ""), item.get("sender", "")
    base_info = dict(when=when, chat=chat, chat_hash=chat_hash, sender=sender)
    entries = []
    if item.get("file_missing"):
        entries.append(dict(**base_info, name=item["file_missing"], status="missing",
                            forward_id="", local=None,
                            ext=Path(item["file_missing"]).suffix.lower()))
    if item.get("file_local"):
        entries.append(dict(**base_info, name=Path(item["file_local"]).name, status="local",
                            forward_id="", local=item["file_local"],
                            ext=Path(item["file_local"]).suffix.lower()))
    for forward in item.get("forward_local", []):
        entries.append(dict(**base_info, name=forward["name"], status="local",
                            forward_id=forward["forward_id"], local=forward["local"],
                            ext=Path(forward["name"]).suffix.lower()))
    for forward in item.get("forward_missing", []):
        entries.append(dict(**base_info, name=forward["name"], status="missing",
                            forward_id=forward["forward_id"], local=None,
                            ext=Path(forward["name"]).suffix.lower()))
    return entries


def _write_files_manifest(work, entries, policy):
    """Write the file manifest with bounded text extraction for local copies."""
    text_dir = work / "text"
    for entry in entries:
        if entry["status"] != "local":
            continue
        try:
            text = _extract_text(Path(entry["local"]), entry["ext"])
        except OSError:
            continue
        if not text.strip():
            continue
        text, damaged = _normalize_text(text)
        out = text_dir / (hashlib.sha256(str(entry["local"]).encode()).hexdigest()[:24] + ".txt")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        entry["text"] = str(out)
        entry["text_chars"] = len(text)
        if damaged:
            entry["unreadable_glyphs"] = damaged
    manifest = sorted(entries, key=lambda r: r.get("when", ""), reverse=True)
    policy.check_rows(manifest, "local-files")
    (work / "files-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def _image_coverage(work, db_dir, cfg, policy, media_rows):
    """Reconcile image messages from the database with the decrypted local images."""
    dec_root = work / DECRYPTED
    names = names_map(dec_root)
    by_hash = {hashlib.md5(user.encode()).hexdigest(): name for user, name in names.items()}
    hours = max(1, int(cfg.get("local_days", 1)) * 24)
    import datetime as dt
    started = dt.datetime.now().timestamp()
    since = started - max(14 * 86400, hours * 3600)
    past = int(started - hours * 3600) + 1
    pictures, history, issues, counts = inventory(
        dec_root / "message" / "message_0.db", by_hash, since, past, policy.folders)
    available_from = started - max(7 * 86400, hours * 3600)
    pictures = [x for x in pictures
                if x["idx"] or int(x["source_id"].split(":")[-1]) >= available_from]
    # The manifest rows were written relative to the sync root by _relativize_path.
    rows = [dict(row) for row in media_rows]
    output, summary, pending = reconcile(db_dir.parent, work, pictures, rows)
    record_data = dict(at=dt.datetime.now().isoformat(timespec="seconds"), hours=hours,
                       summary=summary, pending_ids=pending, forwards=history,
                       issues=issues, counts=counts)
    (work / "image-coverage.json").write_text(
        json.dumps(record_data, ensure_ascii=False, indent=1), encoding="utf-8")
    (work / "images-manifest.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8")
    return record_data


def scan(base, cfg, media):
    """Collect local messages, announcements, file refs and decoded images.

    `base` is the wechat-sync directory; returns (rows, reports, issues, refreshed).
    """
    work = base / CACHE
    work.mkdir(exist_ok=True)
    db_dir = resolve_root(work, cfg)
    keys = ensure_keys(base, db_dir)
    refreshed = wechat_db.refresh_databases(keys, work / DECRYPTED)
    hours = max(1, int(cfg.get("local_days", 1)) * 24)
    policy = policy_for(cfg)
    exported = export_messages(work / DECRYPTED, hours, root=db_dir.parent, policy=policy)
    rows, reports, issues = [], [], []
    file_entries = []
    for item in exported:
        files, notes = [], []
        refs = []
        if item.get("file_local"):
            refs.append(item["file_local"])
        for forward in item.get("forward_local", []):
            refs.append(forward["local"])
        for ref in refs:
            try:
                data = Path(ref).read_bytes()
                media.save(Path(ref).name, data, files, notes)
            except (OSError, ValueError):
                notes.append("【附件缺失】" + title(Path(ref).name))
        if item.get("file_missing"):
            notes.append("【未下载附件，需在微信里点开】" + title(item["file_missing"]))
        for forward in item.get("forward_missing", []):
            notes.append("【转发内未下载附件】" + title(forward["name"]))
        for problem in item.get("forward_gaps", []):
            issues.append(item.get("id", "") + " 转发缺口 " + problem)
        if cfg.get("local_files"):
            file_entries.extend(_file_entries(item))
        when = item.get("t", "")
        sender = item.get("sender", "")
        kind = {"announcement": "群公告", "appmsg": "卡片", "media": "媒体",
                "compressed_unreadable": "消息不可读"}.get(item.get("kind"), "")
        body = "\n".join(part for part in (when, kind, sender, item.get("text", ""),
                                             *notes) if part)
        subject = title(item.get("text", ""))[:88] or title(item.get("chat", ""))
        rows.append(record("wechat", item["id"], subject, body, item.get("chat", "微信"),
                           media, files, item.get("link", "")))
    reports.append(dict(name="微信本地库", status="只读本地库", loaded=len(rows),
                        skipped_groups=len(policy.ids), policy=policy.fingerprint))
    if cfg.get("local_files"):
        manifest = _write_files_manifest(work, file_entries, policy)
        reports[-1]["files"] = dict(total=len(manifest),
                                    local=sum(1 for r in manifest if r["status"] == "local"),
                                    missing=sum(1 for r in manifest if r["status"] == "missing"))
    if cfg.get("local_images"):
        image_rows, warning = decrypt_images(base, db_dir, cfg, policy)
        if warning:
            issues.append(warning)
        image_rows = [_relativize_path(work, row) for row in image_rows]
        for image in image_rows:
            if image["status"] == "fail":
                issues.append("图片解密失败 " + image["file"])
                continue
            path = base / image["path"]
            files, notes = [], []
            try:
                media.save(path.name, path.read_bytes(), files, notes)
            except (OSError, ValueError):
                issues.append("图片附件保存失败 " + path.name)
                continue
            when = image.get("when", "")
            body = "\n".join(part for part in ("【微信图片】" + when, image.get("chat", ""),
                                                notes[0] if notes else "") if part)
            rows.append(record("wechat", "img-" + digest(image.get("chat", ""), image.get("file", ""), when),
                               "微信图片 " + when, body, image.get("chat", ""), media, files))
            if image["status"] != "ok":
                issues.append("图片可能不完整 " + image.get("file", ""))
        try:
            coverage = _image_coverage(work, db_dir, cfg, policy, image_rows)
            reports[-1]["images"] = coverage["summary"]
        except (OSError, ValueError) as exc:
            issues.append("图片覆盖对账失败 " + type(exc).__name__)
    return rows, reports, issues, refreshed


def _relativize_path(work, row):
    """Store image paths relative to the wechat-sync directory (work.parent)."""
    row = dict(row)
    path = row.get("path")
    if path:
        target = Path(path).resolve()
        root = Path(work).parent.resolve()
        if target.is_relative_to(root):
            row["path"] = target.relative_to(root).as_posix()
    return row


def decrypt_images(base, db_dir, cfg, policy):
    root = db_dir.parent
    cache = base / CACHE / IMAGE_KEYS
    out_dir = base / CACHE / "images"
    rows, warning = export_images(root, base / CACHE / DECRYPTED, out_dir, cache,
                                  days=max(7, int(cfg.get("local_days", 1))), policy=policy,
                                  explicit_key=cfg.get("local_image_key") or None)
    return rows, warning
