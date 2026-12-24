"""Offline fixtures. No live IMAP server, browser session or user files."""
import contextlib
import io
import json
from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.importer import normalize, file_record
from .__main__ import main
from .content import article_link, local_asset, https


class Adapters(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.out = self.folder / 'output.json'
        self.assets = self.folder / 'assets'
        self.assets.mkdir()

    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            main([*map(str, args), '-o', str(self.out)])
        data = json.loads(self.out.read_text('utf8'))
        for row in data:
            normalize(row)
            for path in row['files']:
                file_record(self.folder, path, None, row['label'], True)
        return data

    def test_chat(self):
        src = self.folder / 'input.jsonl'
        (self.assets / '题目.txt').write_text('习题原文', encoding='utf-8')
        row = dict(id='a', chat='模拟课程', text='下课后讨论', due='2099-03-01',
                   files=['题目.txt', '../private.txt'])
        src.write_text(json.dumps(row), encoding='utf8')
        args = ('wechat', src, '--assets', self.assets)
        event, = self.run_cli(*args)
        self.assertIn('路径受限', event['desc'])
        self.assertEqual(len(event['files']), 1)
        key = event['id']
        row['text'] = '更新内容' * 15000
        src.write_text(json.dumps(row), encoding='utf8')
        event, = self.run_cli(*args)
        self.assertEqual(key, event['id'])
        full = (self.folder / event['files'][-1]).read_text('utf8')
        self.assertEqual(full.splitlines()[0], row['text'])
        self.assertIn('路径受限', full)
        prior = self.out.read_bytes()
        src.write_text(json.dumps(row) + '\n' + json.dumps(row), encoding='utf8')
        with self.assertRaises(ValueError):
            self.run_cli(*args)
        self.assertEqual(self.out.read_bytes(), prior)

    def test_article(self):
        saved = self.folder / 'post.html'
        saved.write_text("""<title>模拟活动</title><body><span id="js_name">示例协会</span>
            <div id="js_content"><a href="/read">详细</a><table><tr><td>闭幕</td><td>17:00</td></tr></table>
            <script>do_not_execute()</script><img data-src="https://example.org/remote.jpg">
            <img src="poster.png" alt="海报"><mpvoice></mpvoice></div>导航信息</body>""", encoding='utf8')
        (self.assets / 'poster.png').write_bytes(b'\x89PNG\r\n\x1a\nmock')
        row, = self.run_cli('mp', saved, '--url', 'https://example.org/post', '--assets', self.assets)
        self.assertEqual(row['label'], '示例协会')
        self.assertEqual(len(row['files']), 1)
        self.assertEqual(row['articles'], [])
        for s in ('闭幕', '17:00', '远程图未下载', '媒体', 'https://example.org/read'):
            self.assertIn(s, row['desc'])
        for s in ('导航信息', 'do_not_execute'):
            self.assertNotIn(s, row['desc'])

    def test_guards(self):
        for ref in ('/a.txt', '../a.txt', '%2e%2e/a.txt', 'https://example.org/f.txt', 'a.txt:stream'):
            with self.assertRaises(ValueError):
                local_asset(self.assets, ref)
        self.assertFalse(https('https://user@example.org/s'))
        self.assertFalse(article_link('https://mp.weixin.qq.com.example.org/s/abcde'))
        post = 'https://mp.weixin.qq.com/s/abcde'
        self.assertEqual(article_link(post + '?scene=1'), post)

    def test_read_only_mail(self):
        msg = EmailMessage()
        msg['Subject'] = '样例课通知'
        msg.set_content('报名截止时间另行通知')
        msg.add_alternative('<p>来自 HTML 的补充</p>', subtype='html')
        msg.add_attachment(b'%PDF-mock', maintype='application', subtype='pdf', filename='报名.pdf')
        raw = msg.as_bytes()
        with patch.dict('os.environ', WM_IMAP_HOST='example.org', WM_IMAP_USER='sample',
                        WM_IMAP_PASSWORD='dummy', WM_IMAP_PORT='993'), \
                patch('imaplib.IMAP4_SSL') as ssl:
            client = ssl.return_value.__enter__.return_value
            client.login.return_value = client.select.return_value = ('OK', [])
            client.response.return_value = ('UIDVALIDITY', [b'99'])
            client.uid.side_effect = [('OK', [b'17']), ('OK', [b'1 (RFC822.SIZE %d)' % len(raw)]),
                                      ('OK', [(b'1', raw), b')'])]
            row, = self.run_cli('mail')
            client.select.assert_called_once_with('INBOX', readonly=True)
            client.uid.assert_called_with('FETCH', b'17', '(BODY.PEEK[])')
            self.assertIn('另行通知', row['desc'])
            self.assertIn('HTML 的补充', row['desc'])
            self.assertEqual(len(row['files']), 1)
            self.assertNotIn('dummy', self.out.read_text('utf8'))


if __name__ == '__main__':
    unittest.main()
