"""Contract and recovery tests with fictional inputs. No real desktop or network."""
from contextlib import closing,redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from backend import importer, store
from backend.server import external_summary
from pipeline.workflow import Batch, read, write, warnings
from tools.prepare import prepare
from . import external
from .inbox import inbox, publish


class ExternalTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.home=self.root/"runtime"
        self.home.mkdir()
        self.cfg=self.home/"external-settings.json"
        self.src=inbox("studio",self.home)
        self.assets=self.src/"assets"
        self.assets.mkdir(parents=True)
        self.row=dict(id="a",conversation="模拟读书会",sender="小林",text="周五前报名",kind="公告",
                      timestamp="2032-01-01 09:30",link="https://mp.weixin.qq.com/s/sample_annual_notice?from=demo")
        self.configure()

    def configure(self,**opts):
        data=dict(enabled=True,sources=["studio"])
        write(self.cfg,dict(data,**opts),replace=True)

    def send(self,n,*rows,name="studio"):
        return publish(name,n,rows,home=self.home)

    def poll(self):
        return external.sync(self.home)["sources"]["studio"]

    def prepare(self,stamp,allow=False):
        args=SimpleNamespace(batch=stamp,external=True,allow_incomplete_external=allow,
                             chat=False,posts=False,sync=False,mail=False,teaching=False)
        with redirect_stdout(io.StringIO()):
            prepare(args,self.root)
        return self.home/f"day-{stamp}.json"

    def test_disabled_and_scope(self):
        self.cfg.unlink()
        with self.assertRaises(ValueError):
            self.poll()
        for args in (dict(enabled=False),dict(enabled=1),dict(sources=["../other"]),
                     dict(url="https://example.org/"),dict(sources=["con"]),dict(interval=0)):
            self.configure(**args)
            with self.assertRaises(ValueError):
                self.poll()
        self.assertFalse((self.home/"external").exists())
        self.configure(enabled=False)
        self.assertIsNone(external_summary(self.home))

    def test_page_contract(self):
        for change in (dict(id=""),dict(due="2031-02-29"),dict(link="http://example.org"),
                       dict(source="manual"),dict(files=["../notice.txt"]),dict(files=["file.txt:other"]),
                       dict(files=["//other/a.png"]),dict(files=["https://example.org/file.pdf"]),
                       dict(files=["NUL.txt"]),dict(files=["run.exe"])):
            with self.assertRaises(ValueError):
                self.send(1,dict(self.row,**change))
        with self.assertRaises(ValueError):
            self.send(1,self.row,self.row)
        first=self.send(1,self.row)
        self.assertEqual(first,self.send(1,self.row))
        with self.assertRaises(ValueError):
            self.send(1,dict(self.row,text="新文本"))

    def test_out_of_order_and_invalid(self):
        self.send(2,dict(self.row,id="b"))
        self.assertIn("缺少第 1 页",self.poll()["problem"])
        bad=self.src/"000000000001.json"
        bad.write_text('{"version":1,"sequence":1,"messages":[{"id":"a","id":"b","text":"bad"}]}',"utf8")
        self.assertEqual(self.poll()["cursor"],0)
        bad.unlink()
        self.send(1,self.row)
        self.assertEqual(self.poll()["cursor"],2)
        self.assertEqual(len(read(self.prepare("abc"))),2)
        self.assertFalse(self.prepare("idle").exists())
        self.assertEqual(self.poll()["ready"],0)

    def test_late_assets_dont_block_other_rows(self):
        text="地点变更为展厅".encode()
        expected=sha256(text).hexdigest()
        self.send(1,self.row,dict(self.row,id="b",files=[dict(path="new.txt",sha256=expected)]))
        self.assertEqual(self.poll()["pending"],1)
        with self.assertRaisesRegex(ValueError,"缺口"):
            self.prepare("blocked")
        self.assertEqual(len(read(self.prepare("partial",True))),1)
        (self.assets/"new.txt").write_text("未完成","utf8")
        self.assertIn("摘要",self.poll()["issues"][0]["reason"])
        (self.assets/"new.txt").write_bytes(text)
        self.assertEqual(self.poll()["pending"],0)
        result=self.prepare("fixed")
        row,=read(result)
        self.assertEqual((result.parent/row["files"][0]).read_bytes(),text)
        self.assertIn("地点变更",next(iter(Batch(result).parts.values()))[0])

    def test_rollback_and_repair(self):
        self.send(1,self.row)
        with patch.object(Batch,"prepare",side_effect=OSError("simulated disk full")):
            with self.assertRaises(OSError):
                self.prepare("failed")
        self.assertEqual(self.poll()["ready"],1)
        self.assertEqual(len(read(self.prepare("retry"))),1)
        self.assertEqual(self.poll()["ready"],0)

    def test_board_reimport_and_attachment_revisions(self):
        database=self.root/"demo.sqlite"
        store.init(database)
        notice=self.assets/"notice.txt"
        row=dict(self.row,files=["notice.txt"])
        with closing(sqlite3.connect(database)) as db:
            for n,body in enumerate(("第一版","第二版"),1):
                notice.write_text(body,"utf8")
                self.send(n,row)
                path=self.prepare(f"r{n}")
                with db:
                    stats=importer.ingest(db,[importer.load(path)],self.root/"attachments")
                self.assertEqual(stats["added"],int(n==1))
                event,=store.snapshot(db)["events"]
                self.assertIn("小林",event["desc"])
                self.assertEqual(event["refs"][0]["source"],"external")
                self.assertEqual(len(event["articles"]),1)
                self.assertNotIn("from=",event["articles"][0]["url"])
                self.assertEqual(len(next(iter(store.meta(db,"attachments").values()))),n)
        self.send(3,row)
        self.assertEqual(self.poll()["changed"],0)
        self.assertEqual(self.poll()["ready"],0)

    def test_multi_source_and_removal(self):
        self.configure(sources=["studio","club"])
        self.send(1,self.row,name="club")
        self.send(1,self.row)
        self.poll()
        summary=external_summary(self.home)
        self.assertEqual(summary["ready"],2)
        self.assertNotIn("studio",json.dumps(summary))
        self.configure()
        self.assertTrue(external_summary(self.home)["waiting"])
        first,=read(self.prepare("one"))
        self.configure(sources=["club"])
        second,=read(self.prepare("two"))
        self.assertNotEqual(first["id"],second["id"])
        self.configure(enabled=False)
        self.assertIsNone(external_summary(self.home))

    def test_full_text_and_document(self):
        self.configure(documents=True)
        with ZipFile(self.assets/"details.docx","w") as z:
            z.writestr("word/document.xml","<doc xmlns='urn:test'><p><t>缴费地点在模拟展厅</t></p></doc>".encode())
        self.send(1,dict(self.row,text="文"*49000+"最后一行",files=["details.docx"]))
        path=self.prepare("long")
        batch=Batch(path)
        self.assertEqual(len(batch.files),3)
        all_text="".join(next(iter(batch.parts.values())))
        self.assertIn("缴费地点",all_text)
        self.assertIn("最后一行",all_text)

    def test_corrupt_cache_not_acknowledged(self):
        (self.assets/"brief.txt").write_text("简报","utf8")
        self.send(1,dict(self.row,files=["brief.txt"]))
        self.poll()
        origin,=(self.home/"external"/"media").glob("*.txt")
        origin.write_text("改过","utf8")
        with self.assertRaisesRegex(ValueError,"损坏"):
            self.prepare("changed")
        self.assertEqual(self.poll()["ready"],1)

    def test_limits_and_superseded_update(self):
        self.configure(batch_size=1)
        self.send(1,self.row,dict(self.row,id="b"))
        self.send(2,dict(self.row,text="延期至下周",files=["late.pdf"]))
        self.assertEqual(self.poll()["pending"],1)
        self.send(3,dict(self.row,text="再次延期"))
        first,=read(self.prepare("small1"))
        second,=read(self.prepare("small2"))
        self.assertIn("再次延期",second["desc"])
        self.assertNotEqual(first["id"],second["id"])
        self.assertEqual(self.poll()["ready"],0)

    def test_failed_page_does_not_advance(self):
        self.send(1,self.row)
        with patch.object(external,"process",side_effect=RuntimeError("stopped")):
            with self.assertRaises(RuntimeError):
                self.poll()
        self.assertEqual(self.poll()["received"],1)

    def test_legacy_review_history(self):
        stats=dict(total=2,kept=1,skipped=1,pairs=0,merged=0,chars=90,files=0,unreadable=0,
                   manual=1,mp=0,mail=0,wechat=0,teaching=0)
        self.assertEqual(warnings(dict(stats,external=0),[stats]),[])
