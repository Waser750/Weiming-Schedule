"""Poll authorized drop folders into a durable local queue. Never publish to the board."""
import argparse
from contextlib import closing, contextmanager
import datetime as dt
from hashlib import sha256
import json
from functools import lru_cache
import re
import sqlite3
import time

from backend.articles import clean
from backend.importer import normalize
from pipeline.extract import document
from pipeline.workflow import read,write,require,digest
from .content import Media, limited, MAX_FILE
from .inbox import HOME, PAGE_LIMIT, MAX_SEQ, component, asset, message, safe, inbox, page_path, decode

OPTIONS={"enabled","sources","batch_size","interval","ocr","qr","documents"}
SCHEMA="""
CREATE TABLE IF NOT EXISTS progress(source TEXT PRIMARY KEY, cursor INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS messages(
  id TEXT PRIMARY KEY, source TEXT NOT NULL, seq INTEGER NOT NULL, ordinal INTEGER NOT NULL,
  raw TEXT, result TEXT, revision TEXT, prepared TEXT, issue TEXT, attempts INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS waiting ON messages(source, attempts, seq) WHERE raw IS NOT NULL;
CREATE INDEX IF NOT EXISTS changes ON messages(source,seq) WHERE raw IS NULL AND revision IS NOT prepared;
"""


def settings(home):
    path=safe(safe(home)/"external-settings.json")
    require(path.is_file() and path.stat().st_size<=65536,"未配置外部消息，默认关闭")
    cfg=read(path)
    require(isinstance(cfg,dict) and cfg.get("enabled") is True,"外部消息默认关闭")
    require(set(cfg)<=OPTIONS, "配置有未知字段")
    names=cfg.get("sources")
    require(isinstance(names,list) and 1<=len(names)<=32,"需要 1 至 32 个授权来源")
    require(len(set(map(component,names)))==len(names),"来源重复")
    for key in ("ocr","qr","documents"):
        require(type(cfg.setdefault(key,False)) is bool,"开关需为布尔值")
    for key,default,lo,hi in (("interval",60,5,86400),("batch_size",500,1,2000)):
        require(type(cfg.setdefault(key,default)) is int and lo<=cfg[key]<=hi,key+" 超出范围")
    return cfg


@contextmanager
def transaction(base):
    base.mkdir(exist_ok=True)
    path=safe(base/"queue.sqlite3")
    for suffix in ("-journal","-wal","-shm"):
        safe(base/(path.name+suffix))
    with closing(sqlite3.connect(path,timeout=15)) as db, db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        yield db


def receive(db,folder,name):
    """Each accepted page and its unfinished jobs share one transaction and cursor."""
    db.execute("INSERT OR IGNORE INTO progress VALUES(?,0)",(name,))
    (cursor,)=db.execute("SELECT cursor FROM progress WHERE source=?",(name,)).fetchone()
    report=dict(cursor=cursor,received=0,changed=0,problem="",more=False)
    if not folder.is_dir():
        report["problem"]="来源目录不存在"
        return report
    for _ in range(12):
        seq=report["cursor"]+1
        if seq>MAX_SEQ:
            break
        try:
            path=page_path(folder,seq)
            if not path.exists():
                if any(re.fullmatch(r"[0-9]{12}\.json",p.name) and int(p.stem)>seq
                       for p in folder.iterdir()):
                    report["problem"]=f"缺少第 {seq} 页"
                break
            require(path.is_file() and path.stat().st_nlink==1 and path.stat().st_size<=PAGE_LIMIT,"页过大或不是文件")
            with path.open("rb") as f:
                items=decode(f.read(PAGE_LIMIT+1),name,seq)
        except (OSError,ValueError,RecursionError,OverflowError) as exc:
            reason=str(exc) if type(exc) is ValueError and str(exc).startswith("第 ") else "文件或格式错误"
            report["problem"]=f"第 {seq} 页未接收，{reason}"
            break
        for i,item in enumerate(items,1):
            key=message(name,item)["id"]
            db.execute("""INSERT INTO messages(id,source,seq,ordinal,raw) VALUES(?,?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET seq=excluded.seq, ordinal=excluded.ordinal,
                        raw=excluded.raw, issue=NULL, attempts=0""",
                       (key,name,seq,i,json.dumps(item,ensure_ascii=False)))
        report.update(cursor=seq,received=report["received"]+len(items))
        db.execute("UPDATE progress SET cursor=? WHERE source=?",(seq,name))
        if report["received"]>=1000:
            break
    if report["cursor"]<MAX_SEQ and not report["problem"]:
        report["more"]=(folder/f'{report["cursor"]+1:012d}.json').exists()
    return report


def materialize(source,folder,item,media,cfg):
    row=message(source,item)
    parts=[item.get(k,"") for k in ("timestamp","kind","sender","text")]
    docs=row["files"]
    issues=[]
    for i,ref in enumerate(item.get("files",[]),1):
        name,expected=asset(ref)
        try:
            path=safe(folder/"assets"/name)
            require(path.is_file() and path.stat().st_nlink==1,"只接受独立文件")
            data=limited(path)
        except (OSError,ValueError):
            raise ValueError(f"附件 {i} 缺失、为空、路径受限或超限") from None
        if expected and sha256(data).hexdigest()!=expected:
            raise ValueError(f"附件 {i} 摘要不一致")
        notes=[]
        media.save(path.name,data,docs,notes)
        require(not any(n.startswith("【缺件】") for n in notes),f"附件 {i} 类型不匹配")
        if any(n.startswith(("【图片识别失败】","【动图仅识别第一帧】")) for n in notes):
            issues.append(f"附件 {i} 图片需人工核对")
        parts.extend(notes)
        ext=path.suffix.lower()[1:]
        if cfg["documents"] and ext in ("pdf","docx","pptx"):
            try:
                text=document(data,ext).strip()
                require(text,"无可用文字")
                if "需要查看原图" in text or "超出阅读副本" in text or "已截断" in text:
                    issues.append(f"附件 {i} 文字不完整")
                media.save(path.stem+".txt",("阅读副本 · "+path.name+"\n"+text).encode(),docs,[])
            except Exception:
                issues.append(f"附件 {i} 文字提取失败，请看原件")
    parts.extend(issues)
    text="\n".join(p for p in parts if p).strip()
    if len(text)>48000:
        data=text.encode()
        require(len(data)<=MAX_FILE,"识别文字过长，请拆分后重新投递")
        media.save("全文.txt",data,docs,[])
        text=text[:48000]+"\n【其余见全文附件】"
    row["desc"]=text
    if post:=clean(row.get("link")):
        row["link"]=post["url"]
        row["articles"]=[dict(url=post["url"],title=row["title"],account=row["label"])]
    normalize(row)
    return row,issues


@lru_cache(maxsize=1)
def reader(base,ocr,qr):
    # Retain the local recognizer between polls, never initialize it on an idle tick.
    return Media(base/"out.json",ocr,qr)


def process(db,name,folder,base,cfg,report):
    jobs=db.execute("""SELECT id,raw,revision FROM messages WHERE source=? AND raw IS NOT NULL
                      ORDER BY attempts,seq,ordinal LIMIT 1000""",(name,)).fetchall()
    if not jobs:
        return
    media=reader(base,cfg["ocr"],cfg["qr"])
    for key,raw,last in jobs:
        try:
            row,notes=materialize(name,folder,json.loads(raw),media,cfg)
        except (ValueError,OSError,RuntimeError) as exc:
            reason=str(exc) if type(exc) is ValueError and str(exc).startswith("附件 ") else "原件暂不可读"
            db.execute("UPDATE messages SET issue=?, attempts=attempts+1 WHERE id=?",(reason,key))
            continue
        rev=digest(row)
        db.execute("UPDATE messages SET raw=NULL,result=?,revision=?,issue=? WHERE id=?",
                   (json.dumps(row,ensure_ascii=False),rev,"，".join(notes) or None,key))
        report["changed"]+=int(rev!=last)


def summarize(db,name,report):
    report["pending"]=db.execute("SELECT count(*) FROM messages WHERE source=? AND raw IS NOT NULL",
                                 (name,)).fetchone()[0]
    report["ready"],report["warnings"]=db.execute("""
        SELECT count(*),count(issue) FROM messages WHERE source=?
        AND raw IS NULL AND revision IS NOT prepared""",(name,)).fetchone()
    report["issues"]=[]
    if report["warnings"] or report["pending"]:
        report["issues"]=[dict(page=seq,row=i,reason=issue) for seq,i,issue in db.execute("""
        SELECT seq,ordinal,issue FROM messages WHERE source=? AND issue IS NOT NULL AND
        (raw IS NOT NULL OR revision IS NOT prepared) ORDER BY seq,ordinal LIMIT 20""",(name,))]
    report["more"]=report["more"] or bool(db.execute(
        "SELECT 1 FROM messages WHERE source=? AND raw IS NOT NULL AND attempts=0 LIMIT 1",(name,)).fetchone())


def save_report(base,reports):
    report=dict(at=dt.datetime.now().isoformat(timespec="seconds"),sources=reports,
                partial=any(x["problem"] or x["pending"] or x["more"] or x["warnings"]
                            for x in reports.values()))
    write(safe(base/"status.json"),report,replace=True)
    return report


def sync(home=HOME):
    cfg=settings(home)
    base=safe(home/"external")
    reports={}
    with transaction(base) as db:
        for name in cfg["sources"]:
            folder=inbox(name,home)
            report=reports[name]=receive(db,folder,name)
            process(db,name,folder,base,cfg,report)
            summarize(db,name,report)
    return save_report(base,reports)


@contextmanager
def delivery(home, stamp, *, allow_partial=False):
    """Mark a revision prepared only after the caller has successfully written its review plan."""
    require(re.fullmatch("[A-Za-z0-9-]{1,40}",stamp),"批次名无效")
    cfg=settings(home)
    report=sync(home)
    reports=report["sources"]
    base=safe(home/"external")
    require(not report["partial"] or allow_partial,
            "外部来源有缺口或原件待核对，完整消息仍保留在队列，请查 external/status.json")
    path=safe(base/("batch-"+stamp+".json"))
    with transaction(base) as db:
        require(settings(home)==cfg and list(reports)==cfg["sources"],"配置已变化，请重试")
        for name,info in reports.items():
            current=db.execute("SELECT cursor FROM progress WHERE source=?",(name,)).fetchone()
            require(current and current[0]==info["cursor"],"后台已收到新页，请用新批次重试")
            summarize(db,name,info)
            require(allow_partial or not (info["pending"] or info["warnings"]),"外部消息仍有缺口")
        marks=",".join("?" for _ in cfg["sources"])
        records=[]
        size=0
        for (raw,) in db.execute(f"""SELECT result FROM messages WHERE source IN ({marks}) AND raw IS NULL
                AND revision IS NOT prepared ORDER BY seq,source,ordinal LIMIT ?""",
                [*cfg["sources"],cfg["batch_size"]]):
            row=json.loads(raw)
            size+=len(json.dumps(row,indent=2,ensure_ascii=False).encode())+4096
            if size>24*1024**2:
                break
            for ref in row["files"]:
                path_in=safe(base/ref)
                require(path_in.is_relative_to(base/"media") and
                        sha256(limited(path_in)).hexdigest()==path_in.name[:64],
                        "缓存原件损坏，请用新页重投")
            records.append(row)
        if records:
            write(path,records)
        yield path if records else None
        if records:
            db.executemany("UPDATE messages SET prepared=revision, result=NULL, issue=NULL WHERE id=?",[(r["id"],) for r in records])
            for name,info in reports.items():
                summarize(db,name,info)
    save_report(base,reports)
    left=sum(info["ready"] for info in reports.values())
    if left:
        print(f"外部消息另有 {left} 条待分块，请使用新的批次名继续")


def show(report):
    print(report["at"]," · ".join(
        f"{name} 第 {x['cursor']} 页，变化 {x['changed']}，待分块 {x['ready']}，待补 {x['pending']}，"
        f"待核对 {x['warnings']} "+x["problem"]+(" 仍有积压" if x["more"] else "")
        for name,x in report["sources"].items()),flush=True)


def main():
    parser=argparse.ArgumentParser(description="本机外部消息增量接收，不读账号、不联网、不发布")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--watch",action="store_true",help="持续接收，配置停用或 Ctrl+C 结束")
    mode.add_argument("--status",action="store_true",help="只显示最近一次报告")
    args=parser.parse_args()
    try:
        cfg=settings(HOME)
        if args.status:
            report=read(safe(HOME/"external"/"status.json"))
            require(list(report["sources"])==cfg["sources"],"名单已变更，请先同步")
            show(report)
            return 2 if report["partial"] else 0
        while True:
            try:
                report=sync()
                show(report)
                if not args.watch:
                    return 2 if report["partial"] else 0
            except (OSError,sqlite3.OperationalError) as exc:
                if not args.watch:
                    raise
                print("队列暂不可用，下轮重试",type(exc).__name__,flush=True)
            time.sleep(cfg["interval"])
            path=safe(HOME/"external-settings.json")
            if not path.exists() or (path.stat().st_size<=65536 and read(path).get("enabled") is False):
                print("外部接收已停用",flush=True)
                return 0
            cfg=settings(HOME)
    except KeyboardInterrupt:
        return 0
    except (ValueError,OSError,sqlite3.Error,ImportError,KeyError,TypeError,AttributeError,RecursionError) as exc:
        parser.error(f"外部消息未完成，请检查配置、依赖和本地目录。{type(exc).__name__} {exc}")


if __name__=="__main__":
    raise SystemExit(main())
