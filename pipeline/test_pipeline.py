"""Offline contract tests. No operational data or services."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import model
from .workflow import Batch, combine, read, write


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.path = self.root / "input.json"
        self.text = self.root / "notice.txt"
        self.text.write_text("材料说明" * 2000 + "最后一行报名截止", "utf-8")
        self.items = [
            dict(source="mail", id="a", title="纸桥挑战赛报名", desc="交材料，限小组参加。", due="2030-05-01",
                 files=["notice.txt"], articles=[dict(title="纸桥挑战赛", account="社团", url="https://example.org/news")]),
            dict(source="manual", id="b", title="纸桥挑战赛报名通知", desc="队员须自带纸张。"),
            dict(source="wechat", id="c", title="同学周末聚餐闲聊", desc="未组织活动"),
        ]
        write(self.path, self.items)
        self.batch = Batch(self.path)
        self.batch.prepare()
        self.work = self.batch.work
        self.plan_path = self.work / "plan.json"
        self.review_path = self.work / "review.json"
        self.plan = read(self.plan_path)
        self.plan["author"] = "first"
        entries = self.plan["entries"]
        for key, title in zip(self.batch.items, (i["title"] for i in self.items)):
            entries[key].update(action="keep", quotes=[text[:10] for text in self.batch.parts[key]], reason=title + "已核对原文")
        entries["mail:a"]["files"]["notice.txt"].update(status="read", note="已确认附件末尾注明报名截止")
        entries["manual:b"].update(action="merge", target="mail:a")
        entries["wechat:c"].update(action="skip")
        write(self.plan_path, self.plan, replace=True)

    def review(self):
        self.batch.audit()
        r = read(self.review_path)
        r["reviewer"] = "second"
        for key, row in r["decisions"].items():
            row.update(verdict="ok", quote=self.batch.parts[key][0][:10], reason=self.batch.items[key]["title"] + "逐项确认无误")
        write(self.review_path, r, replace=True)
        return r

    def test_complete(self):
        self.assertEqual("最后一行报名截止", self.batch.parts["mail:a"][-1][-8:])
        self.assertGreater(len(self.batch.parts["mail:a"]), 1)
        self.review()
        report = read(self.work / "report.json")
        self.assertIn("报名", report["signals"]["mail:a"])
        self.assertTrue(report["pairs"])
        self.batch.release()
        cards = read(self.batch.output)
        self.assertEqual(len(cards), 2)
        self.assertEqual(cards[1]["merge_into"], "mail:a")
        self.assertEqual(cards[0]["articles"], self.items[0]["articles"])
        self.assertEqual(cards[0]["files"], ["notice.txt"])
        self.assertEqual(len(read(self.batch.history)), 1)
        with self.assertRaises(FileExistsError):
            self.batch.release()

    def test_primary_coverage(self):
        row = self.plan["entries"]["mail:a"]
        row["quotes"].pop()
        write(self.plan_path, self.plan, replace=True)
        with self.assertRaisesRegex(ValueError, "逐块"):
            self.batch.audit()

    def test_source_integrity(self):
        self.review()
        self.text.write_text("替换后的文本", "utf-8")
        with self.assertRaisesRegex(ValueError, "已变化"):
            Batch(self.path).release()
        self.assertFalse(self.batch.output.exists())

    def test_review_failures(self):
        original = self.review()
        for actor, verdict in (("FIRST", "ok"), ("second", "fix")):
            original["reviewer"] = actor
            original["decisions"]["mail:a"]["verdict"] = verdict
            write(self.review_path, original, replace=True)
            with self.assertRaises(ValueError):
                self.batch.release()
        original["decisions"].pop("mail:a")
        write(self.review_path, original, replace=True)
        with self.assertRaises(ValueError):
            self.batch.release()
        self.assertFalse(self.batch.output.exists())

    def test_revision(self):
        self.review()
        self.plan["entries"]["mail:a"]["desc"] = "更正了报名条件"
        write(self.plan_path, self.plan, replace=True)
        with self.assertRaisesRegex(ValueError, "重新复审"):
            self.batch.release()
        self.batch.audit()
        self.assertTrue(list(self.work.glob("prior-*.json")))
        self.assertFalse(read(self.review_path)["reviewer"])

    def test_conflict(self):
        self.plan["entries"]["manual:b"]["due"] = "2030-05-02"
        write(self.plan_path, self.plan, replace=True)
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.batch.audit()

    def test_history(self):
        stats = self.batch.plan()[2]
        write(self.batch.history, [dict(batch="old", stats=dict(stats, mail=30))])
        receipt = self.review()
        self.assertTrue(receipt["alerts"])
        with self.assertRaisesRegex(ValueError, "异常"):
            self.batch.release()
        for row in receipt["alerts"]:
            row.update(verdict="ack", reason="核对输入仅有一封本周比赛通知")
        write(self.review_path, receipt, replace=True)
        self.batch.release()

    def test_path_rejected(self):
        for invalid in ("../outside.txt", "/etc/passwd", "file.txt:foo", r"..\outside.txt"):
            self.items[0]["files"] = [invalid]
            write(self.path, self.items, replace=True)
            with self.assertRaises(ValueError):
                Batch(self.path)

    def test_draft_isolated(self):
        with patch.object(model.http.client, "HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            proposal = dict(action="keep", title="纸桥挑战赛", desc="", due="", time="", reason="test", quote="test")
            response.read.return_value = json.dumps({"choices": [{"message": {"content": json.dumps(proposal)}}]}).encode()
            model.draft(self.batch, "local-model", 11223)
            http.assert_called_with("127.0.0.1", 11223, timeout=120)
            self.assertEqual(http.call_count, sum(len(parts) for parts in self.batch.parts.values()))
        self.assertEqual(read(self.plan_path), self.plan)
        self.assertFalse(self.batch.output.exists())

    def test_combine(self):
        sub = self.root / "data"
        sub.mkdir()
        self.items[0]["id"] = "unique"
        (sub / "notice.txt").write_text("授权的附件", "utf-8")
        write(sub / "mail.json", self.items[:1])
        output = self.root / "all.json"
        combine(output, [self.path, sub / "mail.json"])
        combined = Batch(output)
        self.assertEqual(len(combined.items), 4)
        self.assertEqual(combined.items["mail:unique"]["files"], ["data/notice.txt"])
        with self.assertRaises(ValueError):
            combine(self.root / "duplicate.json", [self.path, self.path])


if __name__ == "__main__":
    unittest.main()
