"""Filesystem handoff. Only the input and successful releases feed the next audit."""
import collections
import datetime as dt
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
from statistics import median
import tempfile
import unicodedata

SIGNAL = re.compile(r"报名|提交|作业|测验|评教|考试|缴费|申请|征集|选课|考场|讲座|签到|答辩|补交|取消|延期|改期|截止|截至|最晚|今晚|本周|明天|周[一二三四五六日天]|\d{1,2}[月:/：]\d{1,2}|deadline|\bddl\b|assignment|\bexam\b", re.I)
SOURCES = {"external", "mail", "wechat", "mp", "teaching", "manual"}
FIELDS = ("title", "desc", "due", "time")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "JSON 中有重复键")
    return obj


def read(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique)


def write(path, data, replace=False):
    require(not path.is_symlink(), f"拒绝链接 {path.name}")
    raw = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if not replace:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(raw)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw.encode())
    Path(tmp.name).replace(path)


def digest(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def check_fields(item):
    for field in FIELDS:
        require(isinstance(item.get(field, ""), str), f"{field} 必须是字符串")
    require(item.get("title", "").strip(), "标题为空")
    if item.get("due"):
        require(dt.date.fromisoformat(item["due"]).isoformat() == item["due"], "日期格式应为 YYYY-MM-DD")
    if item.get("time"):
        require(item.get("due") and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", item["time"]), "时间应有日期且为 HH:MM")


def attachment(root, name):
    require(isinstance(name, str) and name and not PureWindowsPath(name).anchor and
            ":" not in name and ".." not in PureWindowsPath(name).parts, "附件路径必须在输入文件目录中")
    path = root / name
    require(path.resolve() == path and path.is_file() and 0 < path.stat().st_size <= 48 * 1024**2,
            f"附件缺失、为链接、为空或超过 48 MiB，{name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tokens(title):
    s = unicodedata.normalize("NFKC", title).casefold()
    for long, short in (("期末笔试", "期末考试"), ("报名通知", "报名"), ("课程作业", "作业"), ("递交", "提交")):
        s = s.replace(long, short)
    s = re.sub(r"[\W_]+", "", s)
    return {s[i:i+2] for i in range(max(1, len(s)-1))}


def suggest(items):
    # Bigrams and a short inverted index keep comparisons bounded for chat exports.
    index = collections.defaultdict(lambda: collections.deque(maxlen=60))
    seen, pairs = {}, []
    for key, item in items.items():
        words = tokens(item["title"][:200])
        others = collections.Counter(k for w in words for k in index[w])
        for other, count in sorted(others.items(), key=lambda x: (-x[1], x[0]))[:8]:
            score = 2 * count / (len(words) + len(seen[other]))
            if score >= .52:
                a, b = item.get("due"), items[other].get("due")
                pairs.append(dict(keys=[other, key], similarity=round(score, 3), date_conflict=bool(a and b and a != b)))
        for word in words:
            index[word].append(key)
        seen[key] = words
    return pairs


def quote_ok(quote, text):
    return isinstance(quote, str) and min(4, len(text.strip())) <= len(quote.strip()) <= 100 and quote.strip() in text


def identity(actor):
    require(isinstance(actor, str) and actor.strip(), "请填写独立操作者或会话标识")
    return unicodedata.normalize("NFKC", actor.strip()).casefold()


def reason(note):
    return isinstance(note, str) and 8 <= len(note.strip()) <= 500 and len(set(note.strip())) >= 5


def warnings(stats, history):
    alerts = []
    if not stats["kept"]:
        alerts.append("未保留任何事项，请确认确实没有待办")
    if stats["total"] >= 10 and stats["skipped"] > stats["total"] * .8:
        alerts.append("超过八成来源被排除，核查易遗漏的通知")
    if stats["pairs"] >= 3 and not stats["merged"]:
        alerts.append("多组相似标题均未合并，核对各组对象及场次")
    if stats["unreadable"]:
        alerts.append(f"有 {stats['unreadable']} 个附件无法读取，确认是否缺少关键证据")
    for key in ("total", "kept", "chars", "files", *sorted(SOURCES)):
        if not history:
            break
        values = [entry[key] for entry in history if key in entry]
        if not values:
            continue
        baseline = median(values)
        if baseline >= 3 and stats[key] < .45 * baseline:
            alerts.append(f"{key} 由近期中位数 {baseline:g} 降为 {stats[key]}")
    return alerts


def combine(output, paths):
    """Combine exports inside a common directory without moving any attachments."""
    dest = Path(output).absolute()
    require(dest.resolve() == dest and dest.suffix == ".json", "输出须为新 JSON 文件且无链接")
    records, seen = [], set()
    for path in paths:
        file = Path(path).resolve(strict=True)
        require(file.is_relative_to(dest.parent), "输入均须位于输出目录内")
        raw = read(file)
        require(isinstance(raw, list), "每个来源应是数组")
        for item in raw:
            key = (item["source"], item["id"])
            require(key not in seen, "来源重复，请核对 " + str(key))
            seen.add(key)
            if "files" in item:
                require(isinstance(item["files"], list), "files 必须为数组")
                relative = []
                for name in item["files"]:
                    attachment(file.parent, name)
                    relative.append((file.parent / name.replace("\\", "/")).relative_to(dest.parent).as_posix())
                item["files"] = relative
            records.append(item)
    require(records, "所有输入均为空")
    write(dest, records)
    print(f"已汇总 {len(records)} 条来源，保存在 {dest}")


class Batch:
    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        root = self.path.parent
        require(self.path.suffix.lower() == ".json" and self.path.stat().st_size <= 32 * 1024**2,
                "输入须为不超过 32 MiB 的 JSON 文件")
        self.work = root / (".review-" + self.path.stem)
        self.output = root / (self.path.stem + ".approved.json")
        self.history = root / ".review-history.json"
        require(self.work.resolve() == self.work and self.history.resolve() == self.history, "拒绝链接目录或历史")
        raw = read(self.path)
        require(isinstance(raw, list) and raw, "输入必须是非空 JSON 数组")
        self.items, self.parts, self.files, self.signals = {}, {}, {}, {}
        for item in raw:
            require(isinstance(item, dict) and item.get("source") in SOURCES and
                    isinstance(item.get("id"), str) and item["id"].strip() and item["id"].strip() == item["id"],
                    "来源或 id 无效")
            key = item["source"] + ":" + item["id"]
            require(key not in self.items, "重复来源 " + key)
            require("merge_into" not in item, "请提供未合并的原始记录")
            check_fields(item)
            self.items[key] = item
            text = (item["title"] + "\n" + item.get("desc", "")).strip()
            names = item.get("files", [])
            require(isinstance(names, list), "files 必须为列表")
            for name in names:
                if name not in self.files:
                    self.files[name] = attachment(root, name)
                if Path(name).suffix.lower() in {".txt", ".md", ".csv"}:
                    text += "\n" + (root / name).read_text("utf-8-sig", errors="replace")
            # Slice between Unicode code points, without dropping long individual lines.
            self.parts[key] = [text[i:i+4800] for i in range(0, len(text), 4800) if text[i:i+4800].strip()]
            found = list(dict.fromkeys(m.group() for m in SIGNAL.finditer(text)))
            if found or names or item.get("due") or item["source"] in ("teaching", "mail"):
                self.signals[key] = found
        self.batch = digest([raw, self.files])

    def chunks(self):
        for index, (key, parts) in enumerate(self.parts.items(), 1):
            for number, part in enumerate(parts, 1):
                yield f"{index:05d}-{number:03d}.json", dict(key=key, part=number, text=part)

    def prepare(self):
        require(not self.output.exists(), "已有输出，请为新批次使用其他文件名")
        self.work.mkdir()
        (self.work / "chunks").mkdir()
        entries = {}
        for name, chunk in self.chunks():
            write(self.work / "chunks" / name, chunk)
        for key, item in self.items.items():
            entries[key] = dict(action="", target="", reason="", quotes=[""] * len(self.parts[key]),
                                files={n: {"status": "", "note": ""} for n in item.get("files", [])},
                                **{k: item.get(k, "") for k in FIELDS})
        write(self.work / "plan.json", dict(batch=self.batch, author="", entries=entries))
        write(self.work / "sources.json", dict(signals=self.signals, pairs=suggest(self.items), files=self.files))
        print(f"{len(entries)} 条来源，{sum(map(len, self.parts.values()))} 块。请填写 {self.work / 'plan.json'}")

    def plan(self):
        data = read(self.work / "plan.json")
        require(data["batch"] == self.batch, "输入或附件已变化，请重新准备")
        identity(data["author"])
        for name, chunk in self.chunks():
            require(read(self.work / "chunks" / name) == chunk, "分块发生变化 " + name)
        entries = data["entries"]
        require(entries.keys() == self.items.keys(), "整理清单没有逐项覆盖来源")
        cards, counts = [], collections.Counter()
        for key, item in self.items.items():
            row = entries[key]
            action = row["action"]
            require(action in ("keep", "merge", "skip") and reason(row["reason"]), "缺少决定或具体理由 " + key)
            quotes = row["quotes"]
            require(isinstance(quotes, list) and len(quotes) == len(self.parts[key]) and
                    all(quote_ok(q, part) for q, part in zip(quotes, self.parts[key])), "逐块原文引句无效 " + key)
            require(set(row["files"]) == set(item.get("files", [])), "附件未逐项覆盖 " + key)
            for file in row["files"].values():
                require(file["status"] in ("read", "irrelevant", "unreadable") and reason(file["note"]), "缺附件说明 " + key)
                counts["unreadable"] += file["status"] == "unreadable"
            counts[action] += 1
            target = row["target"]
            require(action == "merge" or not target, "非合并项不能指定目标 " + key)
            if action == "skip":
                continue
            card = dict(item, **{k: row[k] for k in FIELDS})
            check_fields(card)
            if action == "merge":
                require(target in entries and entries[target]["action"] == "keep", "必须直接合并至保留项 " + key)
                for field in ("due", "time"):
                    left, right = row[field], entries[target][field]
                    require(not left or left == right, "合并日期或时间冲突，或主项缺少时间信息 " + key)
                card["merge_into"] = target
            cards.append(card)
        stats = dict(total=len(entries), kept=counts["keep"], skipped=counts["skip"], merged=counts["merge"],
                     files=len(self.files), unreadable=counts["unreadable"], pairs=len(suggest(self.items)),
                     chars=sum(len(part) for parts in self.parts.values() for part in parts))
        stats.update({k: sum(v["source"] == k for v in self.items.values()) for k in sorted(SOURCES)})
        return data, cards, stats


    def report(self):
        data, cards, stats = self.plan()
        history = read(self.history) if self.history.exists() else []
        require(isinstance(history, list), "历史数据损坏")
        recent = [x["stats"] for x in history if x["batch"] != self.batch][-7:]
        alerts = warnings(stats, recent)
        repeated = collections.Counter(re.sub(r"\d+|\s+", "", r["reason"]) for r in data["entries"].values())
        if repeated.most_common(1)[0][1] >= 4:
            alerts.append("至少四条整理理由重复，核实是否逐项阅读")
        report = dict(batch=self.batch, plan_hash=digest(data), baseline=recent, stats=stats,
                      alerts=alerts, signals=self.signals, pairs=suggest(self.items), cards=cards)
        return report, data, history

    def audit(self):
        report, _, _ = self.report()
        template = dict(report_hash=digest(report), reviewer="",
                        decisions={k: dict(verdict="", quote="", reason="") for k in self.items},
                        alerts=[dict(alert=a, verdict="", reason="") for a in report["alerts"]])
        path = self.work / "review.json"
        if path.exists():
            previous = read(path)
            require(previous["report_hash"] != template["report_hash"], "复审文件已存在，请继续该版本")
            backup = self.work / ("prior-" + digest(previous) + ".json")
            if not backup.exists():
                write(backup, previous)
        write(self.work / "report.json", report, replace=True)
        write(path, template, replace=True)
        print(f"重点来源 {len(self.signals)}，异常 {len(report['alerts'])}。由独立复审者填写 {path}")

    def release(self):
        report, plan, history = self.report()
        receipt = read(self.work / "review.json")
        require(read(self.work / "report.json") == report and receipt["report_hash"] == digest(report),
                "输入、计划、报告或历史已变化，请重新复审")
        require(identity(receipt["reviewer"]) != identity(plan["author"]), "整理者不能自审")
        decisions = receipt["decisions"]
        require(decisions.keys() == self.items.keys(), "复审未覆盖全部来源")
        notes = collections.Counter()
        for key, row in decisions.items():
            require(row["verdict"] == "ok" and reason(row["reason"]) and
                    any(quote_ok(row["quote"], part) for part in self.parts[key]), "缺少复审、引文无效或须修正 " + key)
            notes[re.sub(r"\d+|\s+", "", row["reason"])] += 1
        require(notes.most_common(1)[0][1] < 4, "至少四条复审理由重复，请逐条检查")
        require([r["alert"] for r in receipt["alerts"]] == report["alerts"], "异常清单发生变化")
        for row in receipt["alerts"]:
            require(row["verdict"] == "ack" and reason(row["reason"]), "异常尚未排除 " + row["alert"])
        write(self.output, report["cards"])
        # History is optional for the next batch. It contains only aggregate numbers.
        history = [x for x in history if x["batch"] != self.batch]
        history.append(dict(batch=self.batch, stats=report["stats"]))
        try:
            write(self.history, history[-7:], replace=True)
        except OSError as exc:
            print("已经导出，但近期统计更新失败。", exc)
        print(f"复审通过，导出 {len(report['cards'])} 项至 {self.output}")
