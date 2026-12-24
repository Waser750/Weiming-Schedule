"""Run from the repository root with python -m collectors."""
import argparse
import datetime as dt
import imaplib
import json
import os
import re
import ssl
import sys
import tempfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

from .content import MAX_FILE, Media, Page, article_link, digest, https, limited, local_asset, title


def record(source, key, subject, text, label, media, files, link='', date='', clock='', account=''):
    headline = title(subject).replace('\x00', '�') or '无标题'
    desc = text.strip().replace('\x00', '�')
    if len(desc) > 48000:
        notes = []
        encoded = desc.encode('utf-8')
        if len(encoded) > MAX_FILE:
            raise ValueError('单条文本超过 48 MiB，请拆分后再导入')
        media.save('全文.txt', encoded, files, notes)
        desc = desc[:48000] + '\n【正文过长，完整内容见全文附件】'
    post = article_link(link)
    articles = [dict(title=headline, account=title(account or label), url=post)] if post else []
    return dict(id=source + '-' + digest(key), source=source, title=headline, desc=desc,
                label=title(label)[:150].replace('\x00', '�'), link=post or https(link), due=date, time=clock, files=files, articles=articles)


def wechat(args, media, shared_text=None):
    text = limited(args.path).decode('utf-8-sig')
    rows = ([json.loads(x) for x in text.splitlines() if x.strip()]
            if args.path.suffix.lower() == '.jsonl' else json.loads(text))
    if isinstance(rows, dict):
        rows = rows.get('messages')
    if not isinstance(rows, list):
        raise ValueError('导出格式应为 JSON 数组、messages 数组或 JSONL')
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f'第 {i} 项不是对象')
        label = title(row.get('chat') or row.get('label') or '微信导出')
        when = title(row.get('t') or row.get('timestamp') or '')
        body = str(row.get('text') or row.get('content') or row.get('desc') or '')
        link = row.get('link') or row.get('url') or ''
        subject = row.get('title') or title(body)[:88] or label
        refs = row.get('files') or []
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
            raise ValueError(f'第 {i} 项 files 应为相对路径数组')
        if not (body.strip() or row.get('title') or row.get('article_text') or refs or https(link)):
            raise ValueError(f'第 {i} 项缺少可识别内容，请先转换导出格式')
        files, notes = [], []
        for ref in refs:
            if not args.assets:
                notes.append('【未导入附件，需指定 --assets】' + title(Path(ref).name))
                continue
            try:
                name, data = local_asset(args.assets, ref)
                media.save(name, data, files, notes)
            except (OSError, ValueError):
                notes.append('【附件缺失或路径受限】' + title(Path(ref).name))
        date, clock = row.get('due') or '', row.get('time') or ''
        if date:
            date = dt.date.fromisoformat(date).isoformat()
        if clock:
            if not date or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', clock):
                raise ValueError(f'第 {i} 项 time 需配合 due，格式 HH:MM')
        sender = title(row.get('sender') or '')
        kind = {'announcement':'群公告', 'appmsg':'卡片', 'media':'媒体',
                'compressed_unreadable':'消息不可读'}.get(row.get('kind'), '')
        # Only explicit fields and original message text may supply article links.
        if shared_text is not None:
            shared_text.append((link,body))
        msg = '\n'.join(x for x in [when, kind, sender, body, row.get('article_text'), *notes] if x)
        key = row.get('id') or row.get('msg_id') or digest(when, sender, body, link, refs, subject)
        yield record('wechat', digest(label, key), subject, msg, label, media, files, link,
                     date, clock, row.get('account'))


def articles(args, media):
    if args.url and (len(args.paths) != 1 or not https(args.url)):
        raise ValueError('--url 仅适用于单个文件，请填写 HTTPS 原文地址')
    for path in args.paths:
        page = Page(limited(path).decode('utf-8-sig'))
        name = title(''.join(page.title) or page.meta.get('og:title') or ''.join(page.fallback_title) or path.stem)
        account = args.account or title(''.join(page.account)) or '公众号'
        url = args.url or https(page.meta.get('og:url')) or https(page.meta.get('canonical'))
        files = []
        body = page.render(media, files, args.assets, url)
        if not body and not files:
            raise ValueError('页面没有可读取的正文，请核对 HTML 导出')
        published = title(''.join(page.published) or page.meta.get('article:published_time') or '')
        if published:
            body = '原文发布时间 ' + published + '\n' + body
        key = article_link(url).split('&chksm=')[0] or url or digest(account, name, body)
        post = record('mp', key, name, body, account, media, files, url, account=account)
        if post['articles'] and re.match(r'^\d{4}-\d\d-\d\d', published):
            post['articles'][0]['published'] = published[:10]
        yield post


def message(raw, uid, media):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    files, notes = [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        kind = part.get_content_type()
        name = part.get_filename()
        if name or part.get_content_disposition() == 'attachment' or kind.startswith('image/'):
            ext = {'image/jpeg': 'jpg', 'image/png': 'png', 'application/pdf': 'pdf',
                   'text/plain': 'txt', 'image/gif': 'gif', 'image/webp': 'webp'}.get(kind, 'bin')
            media.save(name or ('mail.' + ext), part.get_payload(decode=True) or b'', files, notes)
        elif kind in ('text/plain', 'text/html'):
            try:
                text = part.get_content()
            except (LookupError, UnicodeError):
                text = (part.get_payload(decode=True) or b'').decode('utf-8', 'replace')
                notes.append('【邮件字符编码未知，需核对原文】')
            body = Page(text).render(media, files) if kind == 'text/html' else text
            if body.strip() and body.strip() not in notes:
                notes.append(body.strip())
        else:
            notes.append('【未读取 MIME 内容】' + kind)
    meta = '\n'.join(str(msg.get(key, '')) for key in ('From', 'Date'))
    body = meta + '\n' + ('\n'.join(notes) or '【未取得正文，请核对原件】')
    return record('mail', uid, msg.get('Subject', '无主题'), body, '邮件', media, files)


def success(response):
    status, rows = response
    if status != 'OK':
        raise ValueError('IMAP 请求失败，已停止生成新清单')
    return rows


def mail(args, media):
    host, user, password = (os.environ.get('WM_IMAP_' + k) for k in ('HOST', 'USER', 'PASSWORD'))
    if not (host and user and password):
        raise ValueError('需要 WM_IMAP_HOST、WM_IMAP_USER 和 WM_IMAP_PASSWORD 环境变量')
    if not 1 <= args.days <= 366:
        raise ValueError('--days 取值范围为 1 到 366')
    day = dt.date.today() - dt.timedelta(days=args.days - 1)
    month = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[day.month - 1]
    since = f'{day.day:02d}-{month}-{day.year}'
    port = int(os.environ.get('WM_IMAP_PORT', '993'))
    with imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=30) as client:
        success(client.login(user, password))
        success(client.select('INBOX', readonly=True))
        validity = client.response('UIDVALIDITY')[1][0]
        if not validity or not validity.isdigit():
            raise ValueError('未获得 UIDVALIDITY，无法稳定标识邮件')
        uids = success(client.uid('SEARCH', None, 'SINCE', since))[0].split()
        for uid in uids:
            if not uid.isdigit():
                raise ValueError('无法识别 UID')
            meta = success(client.uid('FETCH', uid, '(RFC822.SIZE)'))
            size = re.search(rb'RFC822\.SIZE\s+([0-9]+)', b' '.join(x for x in meta if isinstance(x, bytes)))
            if not size or int(size[1]) > MAX_FILE:
                raise ValueError('有邮件过大或尺寸未知，已停止，请缩小日期范围并另行处理')
            response = success(client.uid('FETCH', uid, '(BODY.PEEK[])'))
            parts = [v[1] for v in response if isinstance(v, tuple)]
            if len(parts) != 1 or len(parts[0]) != int(size[1]):
                raise ValueError('邮件内容不完整，已停止生成清单')
            yield message(parts[0], digest(host, port, user, validity, uid), media)


def main(argv=None):
    parser = argparse.ArgumentParser(description='生成供本地日程导入的 UTF-8 清单')
    modes = parser.add_subparsers(dest='source', required=True)
    for mode, entry in [('wechat', wechat), ('mp', articles), ('mail', mail)]:
        cmd = modes.add_parser(mode)
        cmd.set_defaults(entry=entry)
        cmd.add_argument('-o', '--output', type=Path, default=Path('runtime') / (mode + '.json'))
        cmd.add_argument('--ocr', action='store_true')
        cmd.add_argument('--qr', action='store_true')
        if mode != 'mail':
            cmd.add_argument('--assets', type=Path, help='允许读取本地附件的独立目录')
        if mode == 'mp':
            cmd.add_argument('paths', type=Path, nargs='+')
            cmd.add_argument('--account')
            cmd.add_argument('--url')
        elif mode == 'wechat':
            cmd.add_argument('path', type=Path)
        else:
            cmd.add_argument('--days', type=int, default=2)
    args = parser.parse_args(argv)
    target = args.output
    paths = getattr(args, 'paths', [getattr(args, 'path', None)])
    if target.suffix.lower() != '.json' or target.resolve() in {p.resolve() for p in paths if p}:
        raise ValueError('输出应为独立 JSON 文件，不能覆盖输入')
    if getattr(args, 'assets', None) is not None:
        args.assets = args.assets.resolve(strict=True)
        if not args.assets.is_dir():
            raise ValueError('--assets 需指定专用目录')
    rows = list(args.entry(args, Media(target, args.ocr, args.qr)))
    if len(set(row['id'] for row in rows)) != len(rows):
        raise ValueError('存在重复标识，请检查文章链接或为每条消息提供唯一 id')
    payload = json.dumps(rows, ensure_ascii=False, indent=2).encode('utf-8')
    if len(payload) > 32 * 1024 * 1024:
        raise ValueError('输出超过 32 MiB，请缩小输入范围')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(payload)
            out.close()
            tmp.replace(target)
        finally:
            out.close()
            tmp.unlink(missing_ok=True)
    print(f'{args.source} 共 {len(rows)} 条，附件 {sum(len(r["files"]) for r in rows)} 份。请先核对再导入。')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, TypeError, KeyError, IndexError, ImportError, imaplib.IMAP4.error) as error:
        if type(error) is ValueError:
            hint = str(error) if str(error).startswith(('邮件', '输出', '有邮件', '第 ', '存在', '需要', '页面', '--', '导出', '未', 'IMAP', '输入', '单条', '资源')) else '请检查输入和选项'
        elif isinstance(error, ImportError):
            hint = '缺少选装识别组件，请参阅 collectors/README.md'
        else:
            hint = '请检查输入、邮箱授权或网络连接'
        print(f'采集失败（{type(error).__name__}）{hint}', file=sys.stderr)
        raise SystemExit(1)
