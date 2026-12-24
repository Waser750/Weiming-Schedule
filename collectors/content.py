"""Text, links and images from local documents. No network or script execution."""
import hashlib
import html
import json
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from backend.articles import clean
from backend.files import detect

MIB = 1024 * 1024
MAX_FILE = 48 * MIB
IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
TYPES = IMAGES | {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.txt'}


def https(value):
    """Only forward absolute HTTPS URLs with no embedded credentials."""
    if not isinstance(value, str) or len(value) > 8192 or re.search(r'[\s\\\x00-\x1f\x7f]', value):
        return ''
    try:
        url = urlsplit(value)
        if url.scheme == 'https' and url.hostname and url.username is None and url.port in (443, None):
            return 'https://' + value[8:]
    except ValueError:
        pass
    return ''


def article_link(value):
    return (clean(https(value)) or {}).get('url', '')


def title(s):
    return ' '.join(str(s).split())[:500]


def digest(*parts):
    return hashlib.sha256('\0'.join(map(str, parts)).encode()).hexdigest()[:32]


def limited(path):
    if not path.is_file() or path.stat().st_size > MAX_FILE:
        raise ValueError('输入文件不存在或超过 48 MiB')
    with path.open('rb') as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError('输入文件超过 48 MiB')
    return data


def local_asset(root, reference):
    """Only read relative resources inside an explicitly selected asset directory."""
    ref = urlsplit(reference)
    if ref.scheme or ref.netloc:
        raise ValueError('仅支持本地相对路径')
    name = unquote(ref.path)
    if not name or re.search(r'[:\\\x00]', name) or name.startswith('/') or '..' in name.split('/'):
        raise ValueError('无效的资源相对路径')
    target = root / name
    if target.resolve() != target.absolute() or not target.resolve().is_relative_to(root):
        raise ValueError('不允许链接或目录外文件')
    if target.suffix.lower() not in TYPES:
        raise ValueError('不支持的附件格式')
    return target.name, limited(target)


class Media:
    def __init__(self, destination, ocr=False, qr=False):
        self.directory = destination.parent.resolve() / 'media'
        self.reader = self.barcode = None
        if ocr or qr:
            from PIL import Image
            self.pil = Image
        if ocr:
            from rapidocr_onnxruntime import RapidOCR
            self.reader = RapidOCR()
        if qr:
            import zxingcpp
            self.barcode = zxingcpp

    def save(self, name, data, files, notes):
        suffix = Path(name).suffix.lower()
        if suffix not in TYPES or not 0 < len(data) <= MAX_FILE:
            notes.append('【缺件】' + title(name) + '（格式不支持、空文件或超过 48 MiB）')
            return
        if suffix == '.jpeg':
            suffix = '.jpg'
        try:
            valid = detect(data, name) == suffix[1:]
        except UnicodeError:
            valid = False
        if not valid:
            notes.append('【缺件】' + title(name) + '（内容与扩展名不符，文本须为 UTF-8）')
            return
        key = hashlib.sha256(data).hexdigest()
        slug = re.sub(r'[^\w.-]', '_', Path(name).stem)[:32] or 'file'
        path = self.directory / (key + '-' + slug + suffix)
        self.directory.mkdir(parents=True, exist_ok=True)
        if path.resolve() != path or self.directory.resolve() != self.directory:
            raise ValueError('资源输出路径不能是链接')
        if not path.exists():
            # A stopped background reader must never leave a truncated cache entry.
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
                stream.write(data)
            Path(stream.name).replace(path)
        elif limited(path) != data:
            raise ValueError('已存文件与内容指纹不符')
        ref = 'media/' + path.name
        if ref in files:
            return
        files.append(ref)
        if suffix not in IMAGES or not (self.reader or self.barcode):
            return
        try:
            with self.pil.open(path) as src:
                if src.width * src.height > 24_000_000:
                    raise ValueError('图像像素超限')
                if getattr(src, 'is_animated', False):
                    notes.append('【动图仅识别第一帧】' + title(name))
                image = src.convert('RGB')
            if self.barcode:
                for code in self.barcode.read_barcodes(image):
                    notes.append('【图内码，未访问】' + str(code.text))
            if self.reader:
                result, _ = self.reader(image)
                lines = [('≈' if score < 0.8 else '') + text for _, text, score in result or []]
                notes.append('【图片 OCR，待核对】' + title(name) + '\n' + ('\n'.join(lines) or '未识别出文字'))
        except Exception as error:
            notes.append('【图片识别失败】' + title(name) + ' ' + type(error).__name__)


class Page(HTMLParser):
    """A tolerant saved-page reader, including lazy images, SVG labels and table cells."""
    BLOCK = {'p', 'div', 'section', 'article', 'header', 'h1', 'h2', 'h3', 'tr', 'li', 'br', 'blockquote', 'text'}
    VOID = {'img', 'source', 'input', 'br', 'hr', 'meta', 'link', 'base', 'area', 'wbr', 'col', 'track', 'embed', 'param'}

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.all_text, self.body_text, self.post_text = [], [], []
        self.title, self.account, self.fallback_title = [], [], []
        self.published = []
        self.meta = {}
        self.feed(text)
        self.close()
        # Read only public literal fields. No execution of scripts or embedded widgets.
        for field, dest in (("nickname",self.account),("msg_title",self.title)):
            if not "".join(dest).strip():
                hit=re.search(r"\bvar\s+"+field+r"""\s*=\s*(?:htmlDecode\()?["']([^"'<>\r\n]{1,500})["']""",text)
                if hit: dest.append(html.unescape(hit[1]))
        if any(self.account) and re.search(r"""\bvar\s+mid\s*=\s*["']?\d+""",text):
            for match in re.finditer(r"\b(?:picture_page_info_list|picture_page_info|image_list_info)\s*=\s*",text):
                try:
                    rows,_=json.JSONDecoder().raw_decode(text[match.end():match.end()+2*1024*1024])
                except (ValueError, RecursionError):
                    continue
                if isinstance(rows,dict):
                    rows=rows.get("picture_page_info_list") or rows.get("image_list")
                if not isinstance(rows,list) or not 0<len(rows)<=160:continue
                for row in rows:
                    if not isinstance(row,dict):continue
                    src=row.get("cdn_url") or row.get("image_url") or row.get("url")
                    if isinstance(src,str) and https(src):
                        self.post_text.append(("image",html.unescape(src),"图集"))
                        caption=row.get("content") or row.get("desc")
                        if isinstance(caption,str):self.post_text.append("\n"+caption+"\n")
                break
        if self.post_text:
            more=re.search(r"""\bmsg_source_url\s*=\s*(?:htmlDecode\()?["']([^"'\r\n]{1,8192})["']""",text)
            if more:
                url=html.unescape(more[1].replace(r"\/","/").replace(r"\x26","&").replace(r"\u0026","&"))
                if https(url):self.post_text.extend(["\n阅读原文",("link",url,"")])

    def add(self, value):
        self.all_text.append(value)
        if any(tag == 'body' for tag, _ in self.stack):
            self.body_text.append(value)
        if any(key == 'js_content' for _, key in self.stack):
            self.post_text.append(value)

    def handle_starttag(self, tag, attrs):
        attrs = {key: val or '' for key, val in attrs}
        if tag == 'meta':
            self.meta[attrs.get('property') or attrs.get('name')] = attrs.get('content', '')
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.meta['canonical'] = attrs.get('href')
        if any(t in ('script', 'style', 'template') for t, _ in self.stack):
            return
        if tag not in self.VOID:
            if len(self.stack) >= 256:
                raise ValueError('HTML 嵌套超过限制')
            self.stack.append((tag, attrs.get('id')))
        if tag in self.BLOCK:
            self.add('\n')
        elif tag in ('td', 'th'):
            self.add(' | ')
        if tag == 'a' and (attrs.get('href') or attrs.get('data-href')):
            self.add(('link', attrs.get('href') or attrs['data-href'], ''))
        if tag in ('img', 'image'):
            alt = attrs.get('alt') or attrs.get('title') or ''
            link = attrs.get('data-src') or attrs.get('data-original') or attrs.get('data-lazy-src') or attrs.get('src') or attrs.get('xlink:href') or attrs.get('href')
            local = attrs.get('src', '')
            if local and not local.startswith(('/', '#')) and not urlsplit(local).scheme:
                link = local
            self.add(('image', link or '', alt))
        if tag in ('animate','set','animatetransform','animatemotion'):
            self.add('\n【动画仅展开静态图层，顺序待核对】\n')
            for key in ('values','to','from'):
                for ref in attrs.get(key,'').split(';'):
                    if ref.strip().startswith(('https://','//')):self.add(('image',ref.strip(),'动画图层'))
        if tag in ('audio', 'video', 'iframe', 'mpvoice', 'mpvideo') or tag.startswith(('mp-','wx-')) or attrs.get('data-miniprogram-appid'):
            self.add('\n【含媒体或小程序，内容未读取】' + title(attrs.get('title', '')) + '\n')
            for key in ('poster','data-cover','data-poster','data-coverurl','data-cover-url','cover','data-imgurl'):
                if attrs.get(key):
                    self.add(('image',attrs[key],'封面'))
                    break
        for key in ('style', 'data-background'):
            for path in re.findall(r'url\(\s*["\']?([^"\')]+)', attrs.get(key, ''), re.I):
                self.add(('image', path, '背景图'))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break
        if tag in self.BLOCK:
            self.add('\n')

    def handle_data(self, text):
        if any(t in ('script', 'style', 'template') for t, _ in self.stack):
            return
        if any(k == 'activity-name' for _, k in self.stack):
            self.title.append(text)
        if any(k == 'js_name' for _, k in self.stack):
            self.account.append(text)
        if any(k == 'publish_time' for _, k in self.stack):
            self.published.append(text)
        if any(t == 'title' for t, _ in self.stack):
            self.fallback_title.append(text)
        self.add(text)

    def render(self, media, files, assets=None, base=''):
        parts = []
        for item in self.post_text or self.body_text or self.all_text:
            if isinstance(item, str):
                parts.append(item)
                continue
            kind, ref, alt = item
            if ref.startswith('#'):
                continue
            remote = https(urljoin(base, ref)) if base or ref.startswith('https://') else ''
            if kind == 'link':
                if remote:
                    parts.append(' [' + (article_link(remote) or remote) + '] ')
                continue
            parts.append('\n【图片】' + title(alt))
            if assets and ref and not urlsplit(ref).scheme and not ref.startswith('/'):
                try:
                    name, data = local_asset(assets, ref)
                    media.save(name, data, files, parts)
                except (OSError, ValueError):
                    parts.append('（本地图片缺失或路径受限）')
            elif remote:
                parts.append('（远程图未下载）' + remote)
            else:
                parts.append('（未取得图像）')
            parts.append('\n')
        return '\n'.join(' '.join(line.split()) for line in ''.join(parts).splitlines() if line.strip())
