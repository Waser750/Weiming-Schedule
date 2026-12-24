"""Turn decrypted WeChat 4.x databases into the same export rows the JSON importer accepts.

Sources: message_0.db / biz_message_0.db (text, appmsg cards, merged forwards, file
messages), contact.db (display names, group announcements), session.db (chat names).
Read-only: opens copied plaintext databases with mode=ro, never the original client files.

License: project code MIT (see LICENSE). The merged-forward XML layout and image
container handling follow the public algorithms in chatlog v0.0.31 (Apache-2.0,
third_party/LICENSE-chatlog.txt); this file is an independent rewrite.
"""
import datetime as dt
import hashlib
import html
import re
import sqlite3
from pathlib import Path

from .forward import forward as expand_forward, render as render_forward
from .wechat_db import (dat_key_matches, decode_dat, find_dat_sample, load_image_key,
                        save_image_key, scan_image_key)

TYPE_TEXT = 1
TYPE_APPMSG = 49
TYPE_FORWARD = (19,)
TITLE_RE = re.compile(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", re.S)
URL_RE = re.compile(r"<url>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</url>", re.S)
TOTAL_RE = re.compile(r"<totallen>(\d+)</totallen>")
FILE_TYPE_RE = re.compile(r"<type>(6|74)</type>")
MD5_RE = re.compile(r"<md5>\s*(?:<!\[CDATA\[)?([a-fA-F0-9]{32})")
KIND_LABEL = {3: "图片", 34: "语音", 43: "视频", 47: "表情", 48: "位置", 49: "链接/文件",
              10000: "系统消息", 10002: "系统消息"}


def _decompress(raw):
    """WCDB column compression (zstd, magic 28 b5 2f fd) -> text; '' on failure."""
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


def text_kind(local_type):
    return local_type & 0xFFFFFFFF


def _open(path):
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True)


def names_map(dec_root):
    """contact.db -> {username: display name}."""
    names = {}
    path = Path(dec_root) / "contact" / "contact.db"
    if not path.is_file():
        return names
    try:
        con = _open(path)
        try:
            for username, nick, remark in con.execute("select username, nick_name, remark from contact"):
                names[username] = (remark or "").strip() or (nick or "").strip()
        finally:
            con.close()
    except sqlite3.Error:
        pass
    return names


def chat_map(dec_root, names):
    """md5(username) -> (username, display name) for Msg_<md5> tables."""
    users = set(names)
    try:
        con = _open(Path(dec_root) / "session" / "session.db")
        try:
            users |= {row[0] for row in con.execute("select username from SessionTable")}
        finally:
            con.close()
    except sqlite3.Error:
        pass
    return {hashlib.md5(user.encode()).hexdigest(): (user, names.get(user) or user) for user in users}


def _card_fields(raw):
    title_hit = TITLE_RE.search(raw)
    url_hit = URL_RE.search(raw)
    title = html.unescape(title_hit[1]).strip() if title_hit else ""
    url = html.unescape(url_hit[1]).strip() if url_hit else ""
    return title, url


def _file_meta(raw):
    """Return (name, size, md5) for a file appmsg, else None."""
    if not FILE_TYPE_RE.search(raw):
        return None
    title_hit = TITLE_RE.search(raw)
    if not title_hit:
        return None
    size_hit = TOTAL_RE.search(raw)
    md5_hit = MD5_RE.search(raw)
    return (html.unescape(title_hit[1]).strip(),
            int(size_hit[1]) if size_hit else 0,
            md5_hit[1].lower() if md5_hit else "")


def _rows_from_db(db_path, cutoff, cmap, names, policy):
    """Yield message dicts from every Msg_* table newer than cutoff (epoch seconds)."""
    if not Path(db_path).is_file():
        return
    blocked = policy.folders if policy else set()
    try:
        con = _open(db_path)
    except sqlite3.Error:
        return
    try:
        m2id = {}
        try:
            for rid, user in con.execute("select rowid, user_name from Name2Id"):
                m2id[rid] = user
        except sqlite3.Error:
            pass
        tables = [row[0] for row in con.execute(
            "select name from sqlite_master where type='table' and name like 'Msg_%'")]
        for table in tables:
            digest_part = table[4:]
            if digest_part.lower() in blocked:
                continue
            chat_id, chat = cmap.get(digest_part, ("", "未知会话:" + digest_part[:8]))
            try:
                rows = con.execute(
                    'select create_time, local_type, real_sender_id, message_content, '
                    'WCDB_CT_message_content, packed_info_data from "%s" where create_time >= ? '
                    'order by create_time' % table, (cutoff,)).fetchall()
            except sqlite3.Error:
                continue
            for ct, local_type, sender_id, body, ctag, packed in rows:
                when = dt.datetime.fromtimestamp(ct).strftime("%Y-%m-%d %H:%M:%S")
                sender_user = m2id.get(sender_id, "")
                sender = names.get(sender_user, "") or sender_user
                base = text_kind(local_type)
                row = dict(t=when, chat=chat, chat_id=chat_id, chat_hash=digest_part.lower(),
                           sender=sender, kind="text", text="")
                if base == TYPE_TEXT:
                    text = _decompress(body)
                    if not text:
                        row.update(text="（压缩文本解码失败，需检查原始消息）", kind="compressed_unreadable")
                    else:
                        if sender_user and text.startswith(sender_user + ":"):
                            text = text[len(sender_user) + 1:].lstrip("\r\n")
                        text = text.strip()
                        if not text:
                            continue
                        row["text"] = text
                elif base == TYPE_APPMSG:
                    raw = _decompress(body)
                    if (local_type >> 32) in TYPE_FORWARD or "<recorditem" in raw:
                        entries, gaps = expand_forward(raw)
                        row.update(kind="appmsg", text=render_forward(entries, gaps),
                                   forward_count=len(entries), forward_gaps=gaps)
                        files = []
                        for entry in entries:
                            if entry["kind"] == "8":
                                files.append(dict(name=entry["title"] or "未命名文件",
                                                  size=entry["size"], md5=entry["digest"],
                                                  forward_id=entry["key"]))
                        if files:
                            row["forward_files"] = files
                        row["forward_links"] = [dict(title=e["title"], url=e["url"])
                                                for e in entries if e["url"]]
                    else:
                        title, url = _card_fields(raw)
                        if title or url:
                            row.update(kind="appmsg", text=title or "（卡片）", link=url)
                            meta = _file_meta(raw)
                            if meta:
                                row["file_title"], row["file_size"], row["file_md5"] = meta
                        else:
                            row.update(kind="media", text=KIND_LABEL.get(base, "其他(%d)" % base))
                else:
                    row.update(kind="media", text=KIND_LABEL.get(base, "其他(%d)" % base))
                row["id"] = hashlib.sha256(
                    ("%s|%s|%s|%s" % (chat_id, ct, sender, row["text"])).encode()).hexdigest()[:24]
                yield row
    finally:
        con.close()


def announcements(dec_root, cutoff, names, policy=None):
    """Group announcements live in contact.db:chat_room_info_detail, not the message stream."""
    path = Path(dec_root) / "contact" / "contact.db"
    if not path.is_file():
        return
    try:
        con = _open(path)
        try:
            rows = con.execute(
                "select username_, announcement_, announcement_editor_, announcement_publish_time_ "
                "from chat_room_info_detail where announcement_ is not null and length(announcement_) > 5"
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return
    blocked_ids = policy.ids if policy else set()
    blocked_names = policy.unbound if policy else set()
    for username, announcement, editor, ts in rows:
        if username in blocked_ids:
            continue
        if names.get(username) in blocked_names:
            continue
        if not ts or ts < cutoff:
            continue
        text = html.unescape(str(announcement)).replace("\r", "").strip()
        when = dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
        yield dict(
            id=hashlib.sha256(("ann|%s|%s|%s" % (username, ts, text[:80])).encode()).hexdigest()[:24],
            t=when, chat=names.get(username) or username, chat_id=username,
            chat_hash=hashlib.md5(username.encode()).hexdigest(),
            sender=(editor or "")[:20], text=text, kind="announcement")


def _checksum(path, method="md5"):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, method).hexdigest()


def _local_file_index(root):
    index = {}
    base = Path(root) / "msg" / "file"
    if not base.is_dir():
        return index
    for path in base.rglob("*"):
        if path.is_file():
            index.setdefault(path.name.casefold(), []).append(path)
    return index


def resolve_local_file(index, name, size, expected=""):
    """Bind a message's file to a downloaded copy; verify by message md5 when present."""
    hits = index.get(name.casefold(), [])
    suffix = Path(name).suffix.casefold()
    if expected:
        if not re.fullmatch("[a-f0-9]{32}", expected):
            return None
        candidates = list(hits)
        if size:
            candidates.extend(q for files in index.values() for q in files
                              if q.suffix.casefold() == suffix and q.stat().st_size == size)
        matches = sorted({q for q in candidates if (not size or q.stat().st_size == size)
                          and _checksum(q) == expected},
                         key=lambda q: (q.name.casefold() != name.casefold(), str(q)))
        if len(matches) > 1 and len({_checksum(q, "sha256") for q in matches}) != 1:
            return None
        return matches[0] if matches else None
    if size:
        hits = [f for f in hits if f.stat().st_size == size]
    if len(hits) == 1:
        return hits[0]
    if hits or not size:
        return None
    pattern = re.compile(re.escape(Path(name).stem) + r"\s*[\(（]\d+[\)）]" + re.escape(Path(name).suffix), re.I)
    matches = [f for k, paths in index.items() if pattern.fullmatch(k) for f in paths if f.stat().st_size == size]
    return matches[0] if len(matches) == 1 else None


def export_messages(dec_root, hours, root=None, policy=None):
    """Export messages and announcements from the last `hours` hours.

    When `root` is given, already-downloaded attachments under msg/file are bound to
    their messages (md5-verified where the message carries one).
    """
    cutoff = (dt.datetime.now() - dt.timedelta(hours=hours)).timestamp()
    dec_root = Path(dec_root)
    names = names_map(dec_root)
    cmap = chat_map(dec_root, names)
    rows = []
    for rel in ("message/message_0.db", "message/biz_message_0.db"):
        rows.extend(_rows_from_db(dec_root / rel, cutoff, cmap, names, policy))
    rows.extend(announcements(dec_root, cutoff, names, policy))
    if root:
        _bind_files(rows, Path(root))
    rows.sort(key=lambda r: r.get("t", ""))
    return rows


def _bind_files(rows, root):
    index = _local_file_index(root)
    for row in rows:
        title = row.pop("file_title", None)
        size = row.pop("file_size", 0)
        expected = row.pop("file_md5", "")
        if title:
            hit = resolve_local_file(index, title, size, expected)
            if hit:
                row["file_local"] = str(hit)
            else:
                row["file_missing"] = title
        for entry in row.pop("forward_files", []):
            hit = (resolve_local_file(index, entry["name"], entry["size"], entry["md5"])
                   if entry["md5"] else None)
            if hit:
                row.setdefault("forward_local", []).append(dict(forward_id=entry["forward_id"],
                                                                name=entry["name"], local=str(hit)))
            else:
                row.setdefault("forward_missing", []).append(dict(forward_id=entry["forward_id"],
                                                                  name=entry["name"]))
    return rows


def _sys_platform():
    import sys
    return sys.platform


def export_images(root, dec_root, out_dir, cache_file, days=7, policy=None, ffmpeg=None,
                  explicit_key=None, explicit_xor=None):
    """Decrypt recent .dat images under msg/attach/*/*/Img into out_dir.

    The AES key is session-persistent on disk but not always present in process memory
    (WeChat caches it), so: use an explicit key -> cached key (if it still opens a
    sample .dat) -> scan Weixin.exe memory as a last resort.
    Returns (rows, warning).
    """
    root = Path(root)
    out_dir = Path(out_dir)
    blocked = policy.folders if policy else set()
    aes_key, xor_key = load_image_key(cache_file)
    if explicit_key:
        raw = explicit_key.encode("ascii") if isinstance(explicit_key, str) else bytes(explicit_key)
        if len(raw) == 16:
            aes_key, xor_key = raw, explicit_xor if explicit_xor is not None else xor_key
    sample, block = find_dat_sample(root)
    if aes_key is not None and block and dat_key_matches(aes_key, block):
        pass
    elif _sys_platform() == "win32":
        try:
            found, found_xor = scan_image_key(root)
        except ValueError:
            found, found_xor = None, None
        if found:
            aes_key = found.encode("ascii")
            xor_key = found_xor if found_xor is not None else 0x37
            save_image_key(cache_file, found, xor_key)
        elif aes_key is not None and block and not dat_key_matches(aes_key, block):
            aes_key = None
    if aes_key is None:
        return [], "未取得图片密钥（需在微信中先点开图片，或设置 local_image_key，再运行 --local）"
    xor_key = xor_key if xor_key is not None else 0x37
    names = names_map(dec_root)
    by_hash = {hashlib.md5(u.encode()).hexdigest(): u for u in names}
    cutoff = (dt.datetime.now() - dt.timedelta(days=days)).timestamp()
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    attach = root / "msg" / "attach"
    if not attach.is_dir():
        return rows, ""
    for chat_dir in sorted(attach.iterdir()):
        if not chat_dir.is_dir() or chat_dir.name.lower() in blocked:
            continue
        user = by_hash.get(chat_dir.name, "")
        chat = names.get(user, chat_dir.name[:8])
        for path in sorted(chat_dir.glob("*/Img/*.dat")):
            if path.name.endswith("_t.dat"):
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime < cutoff:
                continue
            try:
                result, kind, status, std = decode_dat(path, aes_key, xor_key, out_dir, ffmpeg)
            except Exception as exc:
                rows.append(dict(chat=chat, chat_hash=chat_dir.name.lower(),
                                 when=dt.datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M"),
                                 file=path.name, status="fail", why=str(exc)[:60]))
                continue
            rows.append(dict(chat=chat, chat_hash=chat_dir.name.lower(),
                             when=dt.datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M"),
                             file=path.name, kind=kind, path=str(result),
                             bottom_std=std, status=status))
    return rows, ""
