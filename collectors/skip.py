"""Optional per-chat exclusion policy for the local WeChat path.

Config file (runtime/wechat-skip.json, optional) holds `skip_chats` (names) and
`pinned_groups` ({stable group id: [aliases]}). A pinned id is excluded by id even
after the group is renamed; an unpinned name only matches when no id is provided,
so a different group that happens to share the name is still collected.
"""
import hashlib
import json
from pathlib import Path

from pipeline.workflow import require

CONFIG = "wechat-skip.json"


def directory_id(username):
    return hashlib.md5(username.encode("utf8")).hexdigest()


class SkipPolicy:
    def __init__(self, path=None, names=None, pinned=None):
        self.ids = frozenset()
        self.folders = set()
        self.names = set()
        self.unbound = set()
        self.fingerprint = ""
        if path is None and names is None and pinned is None:
            return
        if path is not None:
            path = Path(path)
            if not path.is_file():
                return
            raw = path.read_bytes()
            data = json.loads(raw.decode("utf-8-sig"))
            require(isinstance(data, dict), "微信排除配置格式错误")
            names = data.get("skip_chats", [])
            pinned = data.get("pinned_groups", {})
            require(set(data) <= {"skip_chats", "pinned_groups", "note"}, "微信排除配置含未知字段")
            self.fingerprint = hashlib.sha256(raw).hexdigest()
        names = list(names or [])
        pinned = dict(pinned or {})
        require(isinstance(pinned, dict) and isinstance(names, list), "微信排除配置格式错误")
        require(all(isinstance(n, str) and n.strip() for n in names), "排除群名无效")
        bound = set()
        for uid, aliases in pinned.items():
            require(isinstance(uid, str) and uid.strip() and isinstance(aliases, list) and aliases
                    and all(isinstance(n, str) and n in names for n in aliases),
                    "固定排除群 ID 或别名无效")
            bound.update(aliases)
        self.ids = frozenset(pinned)
        self.folders = {directory_id(uid) for uid in self.ids}
        self.names = set(names)
        self.unbound = self.names - bound
        if not self.fingerprint:
            self.fingerprint = hashlib.sha256(
                json.dumps(dict(skip_chats=sorted(self.names), pinned_groups=pinned),
                           ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    def blocked(self, uid="", name=""):
        return uid in self.ids or name in (self.unbound if uid else self.names)

    def record(self, row):
        return self.blocked(row.get("chat_id", ""), row.get("chat") or row.get("label", ""))

    def blocked_folders(self, names):
        return self.folders | {directory_id(uid) for uid, name in names.items()
                               if uid and name in self.unbound}

    def check_rows(self, rows, source):
        """Defense in depth: refuse a batch that still contains an excluded chat."""
        for row in rows:
            chat_hash = row.get("chat_hash")
            if chat_hash in self.folders or (not chat_hash and self.record(row)):
                raise ValueError("微信排除规则未生效，已中止本批次 " + source)

    def check_export(self, file, source):
        with Path(file).open(encoding="utf-8-sig") as handle:
            if source == "wechat":
                rows = [json.loads(line) for line in handle if line.strip()]
            else:
                rows = json.load(handle)
        self.check_rows(rows, source)
