"""Synthetic regression fixtures. No connection to a user profile or the internet."""
import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.articles import library
from backend.importer import file_record
from pipeline.workflow import read,write,Batch
from . import desktop, public_post
from .sync import sync

URL="https://mp.weixin.qq.com/s/sample_annual_notice"
HTML="""<html><head><meta property="og:title" content="春季展览"></head><body>
<div id="js_name">模拟画室</div><span id="publish_time">2032年3月15日</span>
<div id="js_content"><table><tr><td>地点</td><td>玻璃厅</td></tr></table>
<img data-src="https://mmbiz.qpic.cn/sample/image" alt="报名海报">
<a href="https://example.org/register">报名</a></div></body></html>""".encode()


class SyncTest(unittest.TestCase):
    def setUp(self):
        stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.proc=stack.enter_context(patch.object(desktop,"invoke",side_effect=AssertionError("unexpected desktop")))
        self.fetch=stack.enter_context(patch.object(public_post,"fetch",side_effect=AssertionError("unexpected network")))
        stack.enter_context(patch.object(public_post.time,"sleep"))
        self.settings=self.root/"wechat-settings.json"

    def configure(self,**values):
        write(self.settings,dict({"enabled":True},**values),replace=True)

    def test_closed(self):
        with self.assertRaises(ValueError):sync(self.root)
        for v in [False,1,"yes"]:
            self.configure(enabled=v)
            with self.assertRaises(ValueError):sync(self.root)
        self.configure()
        for option in ("use_desktop","online","history"):
            with self.assertRaises(ValueError):sync(self.root,**{option:True})
        self.assertFalse((self.root/"wechat-sync").exists())
        self.assertFalse(self.proc.called or self.fetch.called)

    def test_updates_and_files(self):
        self.configure(exports=[{"path":"chat.json","assets":"files"}])
        path=self.root/"chat.json"
        (self.root/"files").mkdir()
        original=self.root/"files"/"notice.txt"
        original.write_text("春季展览详情",encoding="utf8")
        row=dict(id="a",chat="班级",text="本周报名",files=["notice.txt"])
        write(path,[row])
        out,report=sync(self.root)
        self.assertFalse(report["partial"])
        self.assertEqual(report["changed"],1)
        one,=read(out)
        self.assertEqual(len(Batch(out).files),1)
        self.assertEqual(sync(self.root)[1]["changed"],0)
        original.write_text("变更后的通知",encoding="utf8")
        updated,=read(sync(self.root)[0])
        self.assertEqual(one["id"],updated["id"])
        self.assertNotEqual(one["files"],updated["files"])
        self.assertEqual(len(read(sync(self.root,repeat=True)[0])),1)
        self.configure(exports=[dict(path="../outside.json")])
        with self.assertRaises(ValueError):sync(self.root)

    def test_online_selection_retry_and_library(self):
        self.configure(network=True,images=True,articles=[dict(url=URL)])
        out,partial=sync(self.root)
        self.assertTrue(partial["partial"])
        self.assertFalse(self.fetch.called)
        first,=read(out)
        self.fetch.side_effect=[ValueError("blocked"),HTML,b"\x89PNG\r\n\x1a\nexample"]
        self.assertTrue(sync(self.root,online=True)[1]["partial"])
        out,report=sync(self.root,online=True)
        self.assertFalse(report["partial"])
        post,=read(out)
        self.assertEqual(post["id"],first["id"])
        self.assertEqual(post["label"],"模拟画室")
        self.assertIn("玻璃厅",post["desc"])
        self.assertIn("https://example.org/register",post["desc"])
        self.assertEqual(post["articles"][0]["published"],"2032-03-15")
        self.assertEqual(file_record(out.parent,post["files"][0],None,"演示",True)["ext"],"png")
        self.assertEqual(library([],self.root)["items"][0]["title"],"春季展览")
        self.assertFalse(library([])["items"])
        self.assertEqual(sync(self.root,online=True)[1]["changed"],0)
        self.assertEqual(self.fetch.call_count,3)
        self.configure(enabled=False)
        self.assertFalse(library([],self.root)["items"])

    def test_visible_chat_overlap(self):
        self.configure(desktop=True,session=12,chats=["班级"])
        def proc(items):
            return SimpleNamespace(stdout=json.dumps([dict(name="班级",status="loaded",items=items)]))
        self.proc.side_effect=[proc(["模拟甲","模拟乙"]),proc(["模拟乙","模拟丙"]),proc(["断档"])]
        self.assertEqual(sync(self.root,use_desktop=True)[1]["changed"],2)
        out,report=sync(self.root,use_desktop=True)
        self.assertEqual([r["desc"] for r in read(out)],["模拟丙"])
        self.assertFalse(report["partial"])
        self.assertTrue(sync(self.root,use_desktop=True)[1]["partial"])

    def test_profile_coverage(self):
        self.configure(desktop=True,network=True,session=12,profiles=[{"name":"模拟画室"}])
        def invoke(session,task,script,*args):
            self.assertEqual(script,"profile.ps1")
            self.assertIn("-History",args)
            self.assertEqual(read(task)["name"],"模拟画室")
            data=dict(reports={"profile":dict(at="2032-03-15",status="已核对可见列表",titles=["春季展览"],
                      gaps=[],new=1,overlap=True)},articles={"item":dict(title="春季展览",url=URL)})
            write(task.parent/"profile.json",data)
            return SimpleNamespace(returncode=0)
        self.proc.side_effect=invoke
        self.fetch.side_effect=[HTML.replace("模拟画室".encode(),"另一画室".encode())]
        out,report=sync(self.root,use_desktop=True,online=True,history=True)
        self.assertTrue(report["partial"])
        self.assertNotIn("玻璃厅",read(out)[0]["desc"])
        self.assertEqual(library([],self.root)["accounts"][0]["listed"],1)

    def test_shared_requires_opt_in(self):
        write(self.root/"chat.json",[dict(id="q",text="参观 "+URL)])
        config=dict(network=True,exports=[dict(path="chat.json")])
        self.configure(**config)
        self.assertEqual(sync(self.root,online=True)[1]["articles"],0)
        self.configure(**config,follow_shared=True)
        self.fetch.side_effect=[HTML]
        self.assertEqual(sync(self.root,online=True)[1]["articles"],1)
        self.configure(**config)
        self.assertEqual(sync(self.root,online=True,repeat=True)[1]["articles"],0)
        self.assertEqual(self.fetch.call_count,1)

    def test_qr_and_ocr_do_not_grant_network_access(self):
        assets=self.root/"files"
        assets.mkdir()
        (assets/"sample.png").write_bytes(b"fixture")
        write(self.root/"chat.json",[dict(text="活动",files=["sample.png"])])
        self.configure(network=True,follow_shared=True,exports=[dict(path="chat.json",assets="files")])
        def recognize(name,data,files,notes):
            notes.extend(["【图内码，未访问】"+URL,"【图片 OCR，待核对】"+URL])
        with patch("collectors.content.Media.save",side_effect=recognize):
            out,report=sync(self.root,online=True)
        self.assertIn(URL,read(out)[0]["desc"])
        self.assertEqual(report["articles"],0)
        self.fetch.assert_not_called()

    def test_removed_export_revokes_shared_link(self):
        write(self.root/"first.json",[dict(text=URL)])
        write(self.root/"second.json",[dict(text="仅本地")])
        self.configure(network=True,follow_shared=True,exports=[dict(path="first.json")])
        self.fetch.side_effect=[ValueError("blocked")]
        self.assertTrue(sync(self.root,online=True)[1]["partial"])
        self.configure(network=True,follow_shared=True,exports=[dict(path="second.json")])
        _,report=sync(self.root,online=True,repeat=True)
        self.assertEqual(report["articles"],0)
        self.assertEqual(self.fetch.call_count,1)

    def test_url_scope(self):
        # Test the URL filter with an inert HTTP stub.
        with patch("http.client.HTTPSConnection") as conn:
            for url in ("https://example.org/s/testtest","https://mp.weixin.qq.com/other",
                         "https://mp.weixin.qq.com.evil.invalid/s/sample", "http://mp.weixin.qq.com/s/sample"):
                with self.assertRaises(ValueError):
                    self.real_fetch(url)
            conn.assert_not_called()

    def test_literal_gallery_and_reading_page(self):
        self.configure(articles=[dict(url=URL)],network=True,images=True)
        doc="""<script>var mid='12345'; var nickname="模拟作者";var msg_title="画展";
        var picture_page_info_list=[{"cdn_url":"https://mmecoa.qpic.cn/example/1","content":"报名截止周一"}];
        var msg_source_url="https://example.org/info";</script>"""
        self.fetch.side_effect=[doc.encode(),b"\x89PNG\r\n\x1a\nfixture"]
        out,report=sync(self.root,online=True)
        page=(out.parent/report["reading"]).read_text("utf8")
        self.assertNotIn("<script",page)
        self.assertIn("报名截止周一",page)
        self.assertIn("https://example.org/info",page)
        self.assertIn('src="media/',page)
        self.assertNotIn('src="https:',page)

    real_fetch = staticmethod(public_post.fetch)


class LocalTest(unittest.TestCase):
    """Offline tests for the local WeChat database path. No real client data."""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.settings = self.root / "wechat-settings.json"
        from . import wechat_local
        self.wechat_local = wechat_local

    def configure(self, **values):
        write(self.settings, dict({"enabled": True}, **values), replace=True)

    def test_local_default_closed(self):
        from .sync import sync
        self.configure()
        with self.assertRaises(ValueError):
            sync(self.root, use_local=True)
        self.configure(local=True)
        out, report = sync(self.root)
        self.assertTrue(report["partial"])
        self.assertTrue(any("未启用本地库读取" in x for x in report["issues"]))
        self.assertEqual(read(out), [])
        self.assertFalse((self.root / "wechat-sync" / "local").exists())

    def test_days_and_db_string_validated(self):
        from .sync import sync
        for bad in ({"local_days": 0}, {"local_days": 31}, {"local_db": 123}):
            self.configure(local=True, **bad)
            with self.assertRaises(ValueError):
                sync(self.root, use_local=True)

    def test_scan_rows_and_incremental(self):
        from .direct import export_messages
        dec = self.root / "dec"
        for rel in ("contact/contact.db", "session/session.db", "message/message_0.db"):
            (dec / rel).parent.mkdir(parents=True, exist_ok=True)
        import sqlite3
        room = "sample-room"
        con = sqlite3.connect(dec / "contact/contact.db")
        con.execute("create table contact(username text, nick_name text, remark text)")
        con.execute("create table chat_room_info_detail(username_ text, announcement_ text, "
                    "announcement_editor_ text, announcement_publish_time_ integer)")
        con.execute("insert into contact values(?, '群名', '')", (room,))
        con.execute("insert into chat_room_info_detail values(?, '周末考试提醒', "
                    "'管理员', strftime('%s','now'))", (room,))
        con.commit()
        con.close()
        con = sqlite3.connect(dec / "session/session.db")
        con.execute("create table SessionTable(username text)")
        con.commit()
        con.close()
        con = sqlite3.connect(dec / "message/message_0.db")
        con.execute("create table Name2Id(user_name text)")
        import hashlib
        table = "Msg_" + hashlib.md5(room.encode()).hexdigest()
        con.execute('create table "%s"(local_id integer, local_type integer, sort_seq integer, '
                    'real_sender_id integer, create_time integer, message_content text, '
                    'WCDB_CT_message_content integer, packed_info_data blob)' % table)
        con.execute('insert into "%s" values(1,1,1,0,strftime("%%s","now"),"周六上午补课",0,null)' % table)
        con.commit()
        con.close()
        rows = export_messages(dec, 24, root=None)
        self.assertTrue(any(r["kind"] == "announcement" and "周末考试提醒" in r["text"] for r in rows))
        self.assertTrue(any(r["kind"] == "text" and "周六上午补课" in r["text"] for r in rows))
        self.assertEqual(len({r["id"] for r in rows}), len(rows))

    def test_image_container_roundtrip(self):
        from . import wechat_db
        # Minimal PNG-like payload wrapped in a V2 container.
        payload = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        aes_key = b"0123456789abcdef"
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        pad = 16 - len(payload) % 16
        raw = payload + b"P" * pad
        enc = Cipher(algorithms.AES(aes_key), modes.ECB()).encryptor()
        body = enc.update(raw) + enc.finalize()
        data = b"\x07\x08V2\x08\x07" + (len(payload)).to_bytes(4, "little") + (0).to_bytes(4, "little") + b"\x01" + body
        got = wechat_db.decrypt_image(data, aes_key, 0x37)
        self.assertTrue(got.startswith(b"\x89PNG"))
        self.assertEqual(wechat_db.image_kind(got), "png")
        # Wrong container must be rejected.
        with self.assertRaises(ValueError):
            wechat_db.decrypt_image(b"not-v2", aes_key, 0x37)

    def test_image_key_format(self):
        from . import wechat_db
        cache = self.root / "image-key.json"
        wechat_db.save_image_key(cache, "0123456789abcdef", 55)
        key, xor = wechat_db.load_image_key(cache)
        self.assertEqual(key, b"0123456789abcdef")
        self.assertEqual(xor, 55)
        cache.write_text(json.dumps({"aes_key": "deadbeef", "xor_key": 1}), encoding="utf-8")
        self.assertEqual(wechat_db.load_image_key(cache), (None, None))

    def test_config_key_blob_decode(self):
        from . import wechat_db
        # A config blob whose decoded literal holds a 64-hex key + 32-hex salt.
        key_hex = bytes(range(32)).hex()
        salt_hex = bytes(range(16)).hex()
        plain = ("x'" + key_hex + salt_hex + "'").encode()
        mask = wechat_db.CONFIG_XOR_MASK
        blob = bytes(plain[i] ^ mask[i % len(mask)] for i in range(len(plain)))
        cands = wechat_db.config_key_candidates(blob)
        self.assertIn((key_hex, salt_hex), cands)

    def test_forward_nested_and_broken(self):
        from .forward import forward, render
        text = ('<msg><appmsg><recorditem><![CDATA[<recordinfo><datalist count="2">'
                '<dataitem datatype="17"><recordxml><recordinfo><datalist>'
                '<dataitem datatype="1"><datadesc>周五签字</datadesc></dataitem>'
                '</datalist></recordinfo></recordxml></dataitem>'
                '<dataitem datatype="8"><datatitle>表.pdf</datatitle><datasize>6</datasize>'
                '<cdndatakey>never</cdndatakey></dataitem>'
                '</datalist></recordinfo>]]></recorditem></appmsg></msg>')
        rows, gaps = forward(text)
        self.assertEqual(len(rows), 3)
        self.assertFalse(gaps)
        self.assertIn("周五签字", render(rows, gaps))
        self.assertNotIn("never", render(rows, gaps))
        self.assertEqual([(r["kind"], r["title"], r["size"]) for r in rows if r["kind"] == "8"],
                         [("8", "表.pdf", 6)])
        self.assertTrue(forward("<msg><recorditem>broken")[1])

    def test_skip_policy(self):
        from .skip import SkipPolicy, directory_id
        room = "9999-room"
        policy = SkipPolicy(names=["闲聊群", "别名群"], pinned={room: ["别名群"]})
        self.assertTrue(policy.blocked(room, "改了名"))
        self.assertTrue(policy.blocked("", "闲聊群"))
        # A bound alias must not block a different group that shares the display name.
        self.assertFalse(policy.blocked("1111-room", "别名群"))
        self.assertIn(directory_id(room), policy.blocked_folders({}))
        self.assertEqual(policy.ids, {room})
        self.assertEqual(policy.unbound, {"闲聊群"})

    def test_image_reconcile(self):
        from .media import reconcile
        from PIL import Image
        build = self.root / "build"
        (build / "media_full").mkdir(parents=True)
        key = "a" * 32
        pic = build / "media_full" / (key + ".png")
        Image.new("RGB", (8, 8), "red").save(pic)
        digest = __import__("hashlib").md5(pic.read_bytes()).hexdigest()
        base = dict(chat_hash="abc", source_id="abc:123:1", chat="课程群",
                    when="2026-12-23 20:00", file_id=key, idx="", digest=digest, original=digest)
        pictures = [base, dict(base, file_id="", idx="1", original=""),
                    dict(base, file_id="", idx="2", digest="", original="")]
        rows = [dict(file=key + ".dat", chat_hash="abc", path="build/media_full/" + pic.name, status="ok")]
        out, summary, pending = reconcile(self.root, build, pictures, rows)
        self.assertEqual((len(out), summary["available"], summary["verified_originals"], len(pending)),
                         (3, 2, 1, 1))
        self.assertEqual(out[1]["path"], out[0]["path"])
        self.assertNotIn("path", out[2])

    def test_local_file_md5_binding(self):
        from .direct import resolve_local_file
        folder = self.root / "msg" / "file" / "2026-12"
        folder.mkdir(parents=True)
        a = folder / "表 (1).pdf"
        b = folder / "表 (2).pdf"
        a.write_bytes(b"good")
        b.write_bytes(b"good")
        index = {}
        for path in (a, b):
            index.setdefault(path.name.casefold(), []).append(path)
        import hashlib
        good = hashlib.md5(b"good").hexdigest()
        self.assertIsNone(resolve_local_file(index, "表.pdf", 4))
        self.assertEqual(resolve_local_file(index, "表.pdf", 4, good), a)
        a.write_bytes(b"fake")
        self.assertEqual(resolve_local_file(index, "表.pdf", 4, good), b)
        self.assertIsNone(resolve_local_file(index, "表.pdf", 4, "a" * 32))


