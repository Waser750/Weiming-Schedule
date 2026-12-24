"""Local SQLite store. Source payloads and manual changes are kept separate."""
import datetime as dt
import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from . import articles

NOW=lambda:dt.datetime.now().isoformat(timespec='seconds')
pack=lambda obj: json.dumps(obj,ensure_ascii=False,separators=(',',':'))
def init(path, demo=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, main TEXT UNIQUE NOT NULL, edits TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'open', parent TEXT REFERENCES events(id));
        CREATE TABLE IF NOT EXISTS sources(ref TEXT PRIMARY KEY, event TEXT REFERENCES events(id), payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS history(seq INTEGER PRIMARY KEY, event TEXT REFERENCES events(id), time TEXT, note TEXT, prior TEXT);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS reviews(event TEXT PRIMARY KEY, signature TEXT);
        CREATE INDEX IF NOT EXISTS by_event ON history(event,seq);
        """)
        if not meta(db, 'info'):
            put(db, 'info', dict(demo=demo, stamp='', count=0, feeds={}))
        if meta(db, 'info').get('demo') != demo:
            raise ValueError("数据库模式不匹配")

def check(ok,why):
    if not ok:raise ValueError(why)
def meta(db,key,default=None):
    r=db.execute('select value from meta where key=?',(key,)).fetchone()
    return json.loads(r[0]) if r else default
def put(db,k,v):db.execute('insert or replace into meta values(?,?)',(k,pack(v)))
def log(db,eid,note,prior=None):
    db.execute('insert into history(event,time,note,prior) values(?,?,?,?)',(eid,NOW(),note,pack(prior)))
def source(db,ref,p,eid=None):
    prev=db.execute('select event,payload from sources where ref=?',(ref,)).fetchone()
    if prev:
        owner,data=prev
        if data!=pack(p):
            prior=json.loads(data)
            if any(prior.get(k)!=p.get(k) for k in (set(prior)|set(p))-{'updated'}):
                log(db,owner,'来源更新 · '+changes(prior,p),prior)
            db.execute('update sources set payload=? where ref=?',(pack(p),ref))
        return owner
    if not eid:
        eid=uuid.uuid4().hex
        db.execute('insert into events(id,main) values(?,?)',(eid,ref))
        log(db,eid,'新建本地事项' if p['source']=='local' else '导入来源事项')
    else:log(db,eid,'关联证据 · '+p['label'])
    db.execute('insert into sources values(?,?,?)',(ref,eid,pack(p)))
    return eid

def changes(before,after):
    fields={'title':'标题','due':'日期','time':'时间','tags':'标签','desc':'正文','label':'来源','archived':'源归档','priority':'优先级','audit':'核对时间','status':'状态','missing':'源缺失'}
    def val(v):return str(v) if v not in (None,'') else '未设'
    def line(k):
        if k=='desc':return '正文有变动'
        if k=='status':return '状态'
        return fields[k]+' '+val(before.get(k))+' → '+val(after.get(k))
    return '，'.join(line(k) for k in fields if before.get(k)!=after.get(k)) or '证据已更新'

def snapshot(db):
    events={}
    owners={}
    for eid,main,edits,status,parent in db.execute('select * from events'):
        owners[eid]=parent or eid
        if not parent:events[eid]=dict(id=eid,main=main,edits=json.loads(edits),local=status,refs=[],history=[])
    for ref,eid,p in db.execute('select * from sources'):
        ev=events[owners[eid]]
        ev['refs'].append(dict(json.loads(p),id=ref,owner=eid))
    for eid,tm,note in db.execute('select event,time,note from history order by seq desc'):
        events[owners[eid]]['history'].append([tm,note])
    reviews=dict(db.execute('select event,signature from reviews'))
    pending=meta(db,'dedup_pending',{})
    links=meta(db,'attachments',{})
    article_links=meta(db,'article_links',{})
    for e in events.values():
        e['articles']=articles.for_event(e,article_links)
        e['files']=list({a['id']:a for r in e['refs'] for a in links.get(r['id'],[])}.values())
        src=next(x for x in e['refs'] if x['id']==e['main'])
        base={k:src.get(k,'') for k in ('title','desc','due','time','priority','keep','label','source','tags','archived')}
        e.update(base)
        e.update(e['edits'])
        e['upstreamArchived']=bool(src.get('archived'))
        e['status']='archived' if e['upstreamArchived'] else e['local']
        if e['status']=='open' and any(r.get('submission')=='submitted' for r in e['refs'] if not r.get('archived')):
            e['status']='submitted'
        dates={i['due'] for i in e['refs'] if i.get('due') and not i.get('archived')}
        times={i['time'] for i in e['refs'] if i.get('time') and not i.get('archived')}
        e['conflict']=bool(len(dates)>1 or len(times)>1 or (dates and e['due'] not in dates) or (times and e['time'] not in times))
        e['reviewed']=reviews.get(e['id'])==signature(e)
        e['dedupNote']=pending.get(e['main'],'')
        e['status']='open' if e['status']=='reopened' else e['status']
    return dict(events=list(events.values()),info=meta(db,'info',{}),version=meta(db,'version',0))

def signature(e):
    data=[e['edits'],sorted(({k:v for k,v in r.items() if k!='updated'} for r in e['refs']),key=lambda r:r['id'])]
    return hashlib.sha256(pack(data).encode()).hexdigest()

STATES={'open':'待处理','done':'已完成','archived':'已归档','submitted':'已提交','reopened':'待处理'}
def fields(o):
    out={k:o.get(k,'').strip() for k in ('title','desc','due','time','priority')}
    check(0<len(out['title'])<=500 and len(out['desc'])<50000,'标题必填，且内容不能过长')
    if out['due']:check(dt.date.fromisoformat(out['due']).isoformat()==out['due'],'日期格式应为 YYYY-MM-DD')
    if out['time']:
        check(out['due'],'时间需要对应的日期')
        check(dt.datetime.strptime(out['time'],'%H:%M').strftime('%H:%M')==out['time'],'时间格式应为 HH:MM')
    check(out['priority'] in ('p0','p1','p2','p3'),'优先级无效')
    out['tags']=list(dict.fromkeys(x.strip() for x in o.get('tags',[]) if x.strip()))
    check(len(out['tags'])<=25 and all(len(x)<=60 for x in out['tags']),'标签过多或过长')
    return out

def mutate(db,d):
    db.execute('begin immediate')
    rev=meta(db,'version',0)
    check(d.get('version')==rev,'数据已更新，请刷新页面')
    op=d['op']
    eid=d.get('id')
    if op=='refresh':return None
    elif op=='create':
        eid=source(db,'local:'+uuid.uuid4().hex,dict(fields(d),source='local',label='本地新建'))
    else:
        byid={x['id']:x for x in snapshot(db)['events']}
        e=byid[eid]
        check(not e['upstreamArchived'] or op=='split','保留历史归档状态')
        if op=='state':
            state=d['state']
            check(state in STATES,'无效状态')
            db.execute('update events set status=? where id=?',(state,eid))
            log(db,eid,STATES[e['status']]+' → '+STATES[state],e['local'])
        elif op=='review':
            db.execute('insert or replace into reviews values(?,?)',(eid,'' if e['reviewed'] else signature(e)))
            log(db,eid,'取消核对标记' if e['reviewed'] else '已人工核对当前版本')
        elif op in ('edit','reset'):
            override={}
            if op=='edit':
                new=fields(d)
                override=dict(e['edits'])
                override.update({k:v for k,v in new.items() if e[k]!=v})
                if 'due' in override:override.update(keep='',time=new['time'])
            db.execute('update events set edits=? where id=?',(pack(override),eid))
            log(db,eid,'恢复来源字段' if op=='reset' else '手动修正 · '+changes(e,new),{k:e[k] for k in fields(e)})
        elif op=='merge':
            other=byid[d['other']]
            check(other['id']!=eid and other['status']=='open' and e['status']=='open','请选两条待处理事项')
            check(all(r['owner']==other['id'] for r in other['refs']),'请先拆分被合并事项')
            db.execute('update events set parent=? where id=?',(eid,other['id']))
            log(db,eid,'合并来源 · '+other['title'])
        elif op=='split':
            child=d['other']
            check(db.execute('update events set parent=null where id=? and parent=?',(child,eid)).rowcount==1,'没有关联项')
            put(db,'split:'+child,True)
            put(db,'split:'+eid,True)
            log(db,eid,'拆分已关联事项')
            log(db,child,'从合并中恢复')
        else:raise ValueError('未知操作')
    put(db,'version',rev+1)
    return eid
