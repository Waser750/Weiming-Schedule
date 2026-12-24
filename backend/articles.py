"""Public WeChat post links, tied to individual evidence IDs across merges/splits."""
import hashlib, html, re
from urllib.parse import urlsplit,parse_qs

LINK=re.compile(r'https?://mp\.weixin\.qq\.com/s(?:\?[A-Za-z0-9_=%&+.:;/-]+|/[A-Za-z0-9_-]+)',re.I)
def clean(url):
    """Rebuild the public link, excluding tracking fields, login material and redirects."""
    if not isinstance(url,str) or len(url)>8192 or re.search(r'[\x00-\x20\\]',url):return None
    try:
        p=urlsplit(html.unescape(url))
        if p.scheme not in ('http','https') or p.netloc.lower()!='mp.weixin.qq.com':return None
        if re.fullmatch(r'/s/[-_a-zA-Z0-9]{5,128}',p.path):
            raw,path=p.path,p.path
        elif p.path in ('/s','/s/'):
            q=parse_qs(p.query,keep_blank_values=True,max_num_fields=100)
            values=[]
            for key,pattern in [('__biz',r'[A-Za-z0-9_+/=-]{5,90}'),('mid',r'\d{1,20}'),('idx',r'\d{1,3}'),('sn',r'[0-9a-fA-F]{32}')]:
                if len(q.get(key,[]))!=1 or not re.fullmatch(pattern,q[key][0]):return None
                values.append(q[key][0])
            raw=':'.join(values[:3])
            path='/s?__biz=%s&mid=%s&idx=%s&sn=%s'%tuple(values)
            chksm=q.get('chksm',[''])[0]
            if re.fullmatch(r'[0-9a-fA-F]{8,100}',chksm):path+='&chksm='+chksm
        else:return None
        return {'id':hashlib.sha256(raw.encode()).hexdigest()[:24],'url':'https://mp.weixin.qq.com'+path}
    except (TypeError,ValueError):return None

def article(row):
    item=clean(row.get('url'))
    if not item:return None
    return dict(item,account=str(row.get('account') or '')[:100],title=html.unescape(str(row.get('title') or '微信推文'))[:500],
                date=str(row.get('published') or row.get('date') or row.get('time') or '')[:10])

def for_event(event,bindings):
    found={}
    for r in event['refs']:
        for saved in bindings.get(r['id'],[]):
            a=article(saved)
            if a:found[a['id']]=a
    for r in event['refs']+[event.get('edits',{})]:
        for field in ('link','desc'):
            for url in LINK.findall(r.get(field) or ''):
                a=article(dict(url=url,title=r.get('title') or '微信推文',account=r.get('label','')))
                if a:found.setdefault(a['id'],a)
    return list(found.values())


def library(events, home=None):
    found = {item["id"]: item for event in events for item in event["articles"]}
    reports={}
    partial=False
    if home is not None:
        import json
        settings=home/"wechat-settings.json"
        index=home/"wechat-sync"/"library.json"
        if (settings.resolve()==settings and index.resolve()==index and settings.is_file() and index.is_file()
                and json.loads(settings.read_text("utf-8-sig")).get("enabled") is True):
            data=json.loads(index.read_text("utf8"))
            for row in data["items"]:
                item=article(row)
                if item:found[item["id"]]=item
            reports={a["name"]:a for a in data["accounts"]}
            partial=data["partial"]
    names = sorted(set(reports)|{a["account"] for a in found.values() if a["account"]})
    return dict(accounts=[reports.get(n,dict(name=n,status="本地收录，未核对主页",gaps=0,at="")) for n in names],
                items=sorted(found.values(), key=lambda a:a["date"], reverse=True),partial=partial)
