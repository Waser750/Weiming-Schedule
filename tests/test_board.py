import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from backend import demo, importer, store, articles
from pipeline.extract import document, extract


class Board(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.path = self.root / "board.sqlite"
        store.init(self.path)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.dest = self.root/"attachments"
        self.one = dict(source="mail", id="notice", title="版画课报名", due="2099-01-04")
        self.two = dict(source="mp", id="print", title="版画课报名通知", merge_into="mail:notice")

    def ingest(self, *records, **kwargs):
        with self.db:
            return importer.ingest(self.db, [(records and list(records) or [], self.root)], self.dest, **kwargs)

    def events(self):
        return store.snapshot(self.db)["events"]

    def action(self, eid, op, **rest):
        with self.db:
            return store.mutate(self.db, dict(version=store.meta(self.db, "version"), op=op, id=eid, **rest))

    def test_reimport_preserves_personal_state(self):
        self.ingest(self.one)
        e = self.events()[0]
        self.action(e["id"], "edit", **dict(store.fields(e), title="带上围裙"))
        self.action(e["id"], "state", state="archived")
        self.ingest(dict(self.one, title="新版通知"))
        e, = self.events()
        self.assertEqual((e["title"],e["status"],e["refs"][0]["title"]), ("带上围裙","archived","新版通知"))

    def test_split_protected_and_associations_follow_owner(self):
        (self.root/"test.txt").write_text("合成通知", encoding="utf8")
        second = dict(self.two, files=["test.txt"], articles=[dict(title="报名",account="版画社",
                     url="https://mp.weixin.qq.com/s/sample_article?from=ignore")])
        self.ingest(self.one, second)
        self.ingest(self.one, second)
        e, = self.events()
        self.assertEqual(len(e["files"]),1)
        self.assertEqual(e["articles"][0]["url"], "https://mp.weixin.qq.com/s/sample_article")
        other = next(x["owner"] for x in e["refs"] if x["owner"]!=e["id"])
        self.action(e["id"],"split",other=other)
        self.assertEqual(self.ingest(self.one,second)["merged"],0)
        self.assertEqual(len(self.events()),2)
        self.assertTrue(next(x["dedupNote"] for x in self.events() if x["files"]))
        self.assertEqual(len(articles.library(self.events())["items"]),1)

    def test_conflict_and_atomicity(self):
        self.assertEqual(self.ingest(self.one, dict(self.two,due="2099-01-05"))["pending"],1)
        with self.assertRaises(ValueError):
            self.ingest(dict(self.one,title="不得保存"),dict(self.two,time="25:31"))
        self.assertIn("版画课报名", [e["title"] for e in self.events()])
        with self.assertRaises(ValueError):
            self.ingest(self.one, self.one)

    def test_preview_and_path_scope(self):
        self.ingest(self.one, dry_run=True)
        self.assertEqual(self.events(),[])
        for path in ["../outside.txt","/absolute.txt","missing.pdf"]:
            with self.assertRaises(ValueError):
                self.ingest(dict(self.one,files=[path]))
        with self.assertRaises(ValueError):
            self.ingest(dict(self.one,link="file:///tmp/local"))
        self.assertEqual(self.events(),[])

    def test_demo_and_mode(self):
        other = self.root/"demo.sqlite"
        store.init(other, True)
        with self.assertRaises(ValueError):
            store.init(other, False)
        db=sqlite3.connect(other)
        self.addCleanup(db.close)
        demo.seed(db,self.dest)
        demo.seed(db,self.dest)
        self.assertEqual(len(store.snapshot(db)["events"]),11)
        self.assertFalse(self.events())

    def test_docx_reading_copy(self):
        with zipfile.ZipFile(self.root/"note.docx","w") as z:
            z.writestr("word/document.xml",'<w:body xmlns:w="urn:demo"><w:p><w:r><w:t>提交版画</w:t></w:r></w:p></w:body>')
        file = self.root/"example.json"
        file.write_text(json.dumps([dict(self.one,files=["note.docx"])]), encoding="utf8")
        extract(file)
        rows, folder = importer.load(self.root/"example.with-text.json")
        self.assertIn("提交版画",(folder/rows[0]["files"][1]).read_text("utf8"))
        self.ingest(*rows)
        self.assertEqual(len(self.events()[0]["files"]),2)

    def test_optional_pdf(self):
        try:
            import pypdf
        except ImportError:
            self.skipTest("pypdf not installed")
        buf=io.BytesIO()
        pdf=pypdf.PdfWriter()
        pdf.add_blank_page(width=100,height=100)
        pdf.write(buf)
        self.assertIn("可提取文字过少",document(buf.getvalue(),"pdf"))
