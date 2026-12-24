"""Link only batch-indexed originals to stable source IDs. Never accept client paths."""
import hashlib, io, re, zipfile
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

MAX=48*1024*1024
IMAGES={'png':'image/png','jpg':'image/jpeg','jpeg':'image/jpeg','webp':'image/webp','gif':'image/gif'}
OFFICE={'docx','doc','pptx','ppt','xlsx','xls'}
TYPES=set(IMAGES)|OFFICE|{'pdf'}
TYPES.add('txt')
def sha(data):return hashlib.sha256(data).hexdigest()
def detect(data,name):
    if data.startswith(b'%PDF-'):return 'pdf'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'png'
    if data.startswith(b'\xff\xd8\xff'):return 'jpg'
    if data.startswith((b'GIF87a',b'GIF89a')):return 'gif'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':return 'webp'
    ext=Path(name).suffix[1:].lower()
    if data.startswith(b'PK\x03\x04') and ext in ('docx','xlsx','pptx'):return ext
    if data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1') and ext in ('doc','xls','ppt'):return ext
    if ext=='txt' and b'\x00' not in data:
        data.decode('utf-8-sig')
        return 'txt'
    return ''
def office_text(data,ext):
    """Plain document text only. No Office process, links, macros or external converters."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts=[x for x in z.infolist() if (x.filename=='word/document.xml' if ext=='docx'
               else re.fullmatch(r'ppt/slides/slide\d+\.xml',x.filename))]
        if not parts or len(parts)>300 or sum(x.file_size for x in parts)>8_000_000:raise ValueError()
        lines=[]
        for info in sorted(parts,key=lambda x:(len(x.filename),x.filename)):
            raw=z.read(info)
            if b'<!' in raw or b'\x00' in raw:raise ValueError()
            root=ET.fromstring(raw)
            if ext=='pptx':lines.append('【'+Path(info.filename).stem+'】')
            for p in root.iter():
                if p.tag.endswith('}p'):
                    line=''.join(t.text or '' for t in p.iter() if t.tag.endswith('}t')).strip()
                    if line:lines.append(line)
        text='\n\n'.join(lines)
        if not text:raise ValueError()
        return text[:160000]+('\n…预览已截断' if len(text)>160000 else '')

def serve(handler,folder,links,digest,op):
    row=next((x for rows in links.values() for x in rows if x['id']==digest),None)
    if not row:return handler.send(404,{})
    try:
        path=folder/digest
        if path.resolve()!=path.absolute() or not 0<path.stat().st_size<=MAX:raise ValueError()
        data=path.read_bytes()
        ext=row['ext']
        if sha(data)!=digest or ext not in TYPES or detect(data,row['name'])!=ext:raise ValueError()
    except (OSError,ValueError):return handler.send(404,dict(error='原件已缺失或变化'))
    if op in ('open','download'):
        inline=op=='open' and (ext=='pdf' or ext in IMAGES)
        mime=IMAGES.get(ext,'application/pdf' if ext=='pdf' else 'application/octet-stream')
        disposition=('inline' if inline else 'attachment')+"; filename*=UTF-8''"+quote(row['name'],safe='')
        return handler.send(200,data,mime,disposition)
    try:
        if op=='preview' and ext in ('docx','pptx'):
            return handler.send(200,dict(text=office_text(data,ext)))
        if op=='preview' and ext=='txt':
            text=data.decode('utf-8-sig')
            return handler.send(200,dict(text=text[:160000]+('\n…预览已截断' if len(text)>160000 else '')))
        return handler.send(404,{})
    except (ValueError, OSError, ET.ParseError, RuntimeError, zipfile.BadZipFile, EOFError):
        return handler.send(422,dict(error='无法生成预览，请下载原件'))
