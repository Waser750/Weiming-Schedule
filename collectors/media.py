"""Reconcile local chat image messages against readable image files; report coverage.

Image messages come from the decrypted database (direct images and images inside
merged forwards). Versions are matched by md5 / original digest, never by time.
No network, no UI automation, no session tokens.
"""
import hashlib
import io
import json
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

FORMATS = {"JPEG": "jpg", "PNG": "png", "GIF": "gif", "WEBP": "webp", "BMP": "bmp"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"}


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, bytes):
        data = json.dumps(data, ensure_ascii=False).encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        fh.write(data)
    Path(fh.name).replace(path)


def open_picture(raw):
    from PIL import Image
    image = Image.open(io.BytesIO(raw))
    if image.format not in FORMATS or image.width * image.height > 50_000_000 or max(image.size) > 65535:
        raise ValueError("图片格式或尺寸超出限制")
    return image


def _valid(value):
    return value.lower() if re.fullmatch("[a-fA-F0-9]{32}", value or "") and int(value, 16) else ""


def _decompress(raw):
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    data = bytes(raw)
    if data[:4] == b"\x28\xb5\x2f\xfd":
        try:
            from compression import zstd
            return zstd.decompress(data).decode("utf-8", "replace")
        except Exception:
            pass
        try:
            import zstandard
            return zstandard.ZstdDecompressor().decompress(data, max_output_size=16 * 1024 * 1024).decode("utf-8", "replace")
        except Exception:
            return ""
    return data.decode("utf-8", "replace")


def inventory(message_db, names, since, past, blocked_folders=frozenset()):
    """List image messages (direct + merged forwards) in the time window.

    `names` maps chat-hash (md5 of username) -> display name.
    Returns (pictures, history_forwards, issues, counts).
    """
    from .forward import forward, render
    pictures, history, issues = [], [], []
    counts = Counter()
    db = Path(message_db)
    wal = Path(str(db) + "-wal")
    flags = "?mode=ro" if wal.is_file() and wal.stat().st_size else "?mode=ro&immutable=1"
    with closing(sqlite3.connect(db.resolve().as_uri() + flags, uri=True)) as con:
        for table, in con.execute(
                "select name from sqlite_master where type='table' and name like 'Msg_%'"):
            if not re.fullmatch("Msg_[a-f0-9]{32}", table) or table[4:] in blocked_folders:
                continue
            chat_hash = table[4:]
            chat = names.get(chat_hash) or chat_hash[:8]
            sql = ('SELECT local_id, create_time, local_type, packed_info_data, message_content '
                   'FROM "%s" WHERE create_time>=? AND '
                   '((local_type & 4294967295)=3 OR (local_type>>32)=19)' % table)
            for num, ts, local_type, packed, raw in con.execute(sql, (since,)):
                when = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                label = dict(when=when, chat=chat, chat_hash=chat_hash,
                             source_id="%s:%s:%s" % (chat_hash, num, ts))
                text = _decompress(raw) or ""
                if (local_type >> 32) == 19:
                    entries, gaps = forward(text)
                    counts["forwards"] += 1
                    counts["entries"] += len(entries)
                    if gaps:
                        issues.append(when + " " + chat + " " + "、".join(gaps))
                    if ts < past:
                        history.append(dict(**label, text=render(entries, gaps)))
                    for entry in entries:
                        if entry["kind"] == "2":
                            pictures.append(dict(**label, idx=entry["key"], file_id="",
                                                 digest=entry["digest"], original=""))
                        elif entry["kind"] in ("3", "4"):
                            counts["other_media"] += 1
                    continue
                matches = re.findall(rb"[a-f0-9]{32}", packed or b"")

                def attr(name):
                    hit = re.search(r"\s" + name + r'="([a-fA-F0-9]{32})"', text)
                    return _valid(hit[1]) if hit else ""

                pictures.append(dict(**label, idx="",
                                     file_id=matches[0].decode() if len(matches) == 1 else "",
                                     digest=attr("md5"), original=attr("originsourcemd5")))
    return sorted(pictures, key=lambda x: x["when"], reverse=True), history, issues, dict(counts)


def reconcile(root, build, pictures, rows):
    """Attach each image message to the best readable local version.

    Preference: verified original bytes, non-thumbnail, larger area, status ok, HD.
    Returns (manifest_rows, summary, pending_ids).
    """
    root = Path(root)
    build = Path(build)
    by_code, by_hash, by_source = defaultdict(list), defaultdict(list), defaultdict(list)
    consumed, outputs, seen, pending, used = set(), [], {}, [], set()
    exports = defaultdict(list)
    for path in (build / "media_full").glob("*"):
        if path.suffix.lower() in IMAGE_EXTS:
            exports[path.stem.split("_")[0]].append(path)
    expected = {x[k] for x in pictures for k in ("digest", "original") if x[k]}

    def measure(path):
        if path in seen:
            return seen[path]
        try:
            if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= 48 * 1024**2:
                return None
            raw = path.read_bytes()
            with open_picture(raw) as im:
                im.load()
                value = (hashlib.md5(raw).hexdigest(), im.width * im.height, FORMATS[im.format])
                seen[path] = value
                return value
        except Exception:
            return None

    def candidate(path, level, status="ok"):
        info = measure(path)
        if info is None:
            return
        digest, area, ext = info
        val = (path, level, status, digest, area, ext)
        if digest in expected:
            by_hash[digest].append(val)
        return val

    def output(item):
        path, level, status, digest, area, ext = item
        if path.is_relative_to(build) and path.suffix.lower() == "." + ext:
            return path.relative_to(build.parent).as_posix()
        data = path.read_bytes()
        if hashlib.md5(data).hexdigest() != digest:
            raise ValueError("图片在核对时发生变动")
        saved = build / "image_copies" / (hashlib.sha256(data).hexdigest() + "." + ext)
        if not saved.exists() or saved.read_bytes() != data:
            atomic(saved, data)
        return saved.relative_to(build.parent).as_posix()

    for i, row in enumerate(rows):
        code = Path(row["file"]).stem.split("_")[0]
        by_code[(row.get("chat_hash", ""), code)].append(i)
    for pic in pictures:
        chat_hash, code = pic["chat_hash"], pic["file_id"]
        if not code:
            continue
        versions = []
        for i in by_code.get((chat_hash, code), []):
            row = rows[i]
            consumed.add(i)
            if not row.get("path"):
                continue
            path = (build.parent / row["path"]).resolve()
            if not path.is_relative_to(build.resolve()):
                raise ValueError("图片路径异常")
            used.add(path)
            item = candidate(path, "高清版" if row["file"].endswith("_h.dat") else "普通版", row["status"])
            if item:
                versions.append(item)
        for path in exports.get(code, ()):
            if path in used or path.stem not in (code, code + "_h", code + "_t"):
                continue
            if not path.resolve().is_relative_to(build.resolve()):
                continue
            item = candidate(path.resolve(), "已导出缩略图" if path.stem.endswith("_t") else "历史图片副本", "partial")
            if item:
                versions.append(item)
        _, num, ts = pic["source_id"].split(":")
        month = pic["when"][:7]
        thumb = root / "cache" / month / "Message" / chat_hash / "Thumb" / ("%s_%s_thumb.jpg" % (num, ts))
        if thumb.is_file() and thumb.resolve().is_relative_to(root.resolve()):
            item = candidate(thumb, "缩略图", "partial")
            if item:
                versions.append(item)
        pic["thumbnail_only"] = ((root / "msg/attach" / chat_hash / month / "Img" / (code + "_t.dat")).is_file()
                                 and not versions)
        pic["versions"] = versions
        if pic["digest"]:
            by_source[pic["digest"]].extend(v for v in versions if "缩略" not in v[1] and v[2] == "ok")
    msg_file = root / "msg" / "file"
    if msg_file.is_dir():
        for path in msg_file.glob("*/*"):
            if (path.suffix.lower() in IMAGE_EXTS
                    and path.resolve().is_relative_to(root.resolve())):
                candidate(path, "文件副本")
    for pic in pictures:
        options = list(pic.get("versions", []))
        for key in ("original", "digest"):
            if pic[key]:
                options.extend(by_hash.get(pic[key], []))
        if pic["digest"]:
            options.extend(by_source.get(pic["digest"], []))
        record = {k: pic[k] for k in ("when", "chat", "chat_hash", "source_id")}
        record.update(forward_id=pic["idx"], file=pic["file_id"] or "合并转发图片或标识缺失")
        if options:
            def score(v):
                return (v[3] == pic["original"], "缩略" not in v[1], v[4], v[2] == "ok", v[1] == "高清版")
            best = max(options, key=score)
            original = best[3] == pic["original"]
            level = ("原件摘要匹配" if original else best[1] if best in pic.get("versions", [])
                     else "相同图片副本")
            record.update(path=output(best), status=best[2], version=level, original_verified=original)
        else:
            state = ("仅有缩略缓存，未取到可读图片" if pic.get("thumbnail_only")
                     else "无可读本地图片")
            record.update(status="missing", version=state, original_verified=False)
            pending.append(record["source_id"] + "#" + record["forward_id"])
        outputs.append(record)
    remaining = [row for i, row in enumerate(rows) if i not in consumed]
    summary = dict(
        expected=len(pictures), available=len(pictures) - len(pending), pending=len(pending),
        verified_originals=sum(x["original_verified"] for x in outputs),
        forwarded=sum(bool(x["idx"]) for x in pictures),
        versions=dict(Counter(x["version"] for x in outputs)),
        extra_files=len(remaining))
    if len(outputs) != len(pictures) or len(set(pending)) != len(pending):
        raise ValueError("图片清单对账失败")
    return outputs + remaining, summary, pending


def coverage(dec_root, names, rows, hours, policy=None):
    """Build the coverage record for the current batch. Returns a JSON-ready dict."""
    import datetime as dt
    now = dt.datetime.now()
    started = now.timestamp()
    first = started - max(14 * 86400, hours * 3600)
    past = int(started - hours * 3600) + 1
    blocked = policy.folders if policy else frozenset()
    pictures, history, issues, counts = inventory(
        Path(dec_root) / "message" / "message_0.db", names, first, past, blocked)
    available_from = started - max(7 * 86400, hours * 3600)
    pictures = [x for x in pictures
                if x["idx"] or int(x["source_id"].split(":")[-1]) >= available_from]
    outputs, summary, pending = reconcile(Path(dec_root).parents[1], Path(dec_root).parent, pictures, rows)
    return dict(at=now.isoformat(timespec="seconds"), hours=hours, summary=summary,
                pending_ids=pending, forwards=history, issues=issues, counts=counts), outputs
