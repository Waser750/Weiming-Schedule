"""Explicit, incremental WeChat collection. No login, database access, or publishing."""
import argparse
import datetime as dt
import http.client
from html import escape
from urllib.parse import quote
import json
from pathlib import Path
import re
from types import SimpleNamespace
import subprocess
import time

from backend.articles import LINK, clean
from backend.importer import normalize
from pipeline.workflow import read, write, digest, require
from . import desktop, public_post, wechat_local
from .__main__ import wechat, record
from .content import Media, article_link, title

HOME = Path(__file__).resolve().parents[1]/"runtime"
SETTINGS = "wechat-settings.json"
FLAGS = ("desktop","network","follow_shared","images","ocr","qr","local","local_images","local_files")
LISTS = ("profiles","chats","exports","articles")
EXTRA = ("local_db","local_days","skip_chats","skip_groups","local_image_key")


def inside(root, relative):
    require(isinstance(relative,str) and relative and ":" not in relative and
            "\\" not in relative and not relative.startswith("/") and ".." not in relative.split("/"),
            "请输入 runtime 内部的相对路径")
    path = root/relative
    require(path.resolve()==path and path.is_relative_to(root), "拒绝链接或目录外路径")
    return path


def reading_page(base, run, posts):
    """Save a static local copy without scripts or remote images."""
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
             """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'">""",
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<title>本地推文阅读</title><style>body{font:16px/1.8 system-ui;max-width:46rem;margin:auto;padding:20px;color:#20334b}article{border-top:1px solid #bacadb;margin:3em 0}pre{white-space:pre-wrap;font:inherit;overflow-wrap:anywhere}img{max-width:100%}a{color:#2466ba}</style>',
             '<h1>本地推文阅读</h1><p>图片、日期和入口请核对原文。未取得的内容会保留提示。</p>']
    for i,row in enumerate(posts):
        parts.append(f'<div><a href="#p{i}">{escape(row["label"])} · {escape(row["title"])}</a></div>')
    for i,row in enumerate(posts):
        parts.append(f'<article id="p{i}"><h2>{escape(row["title"])}</h2>')
        parts.append(escape(row["label"])+' · <a rel="noreferrer noopener" href="'+escape(article_link(row['link']))+'">打开原文</a>')
        parts.append('<pre>'+escape(row["desc"])+'</pre>')
        for name in row["files"]:
            if not name.startswith("media/") or "/" in name[6:]:
                continue
            path=inside(base,name)
            if path.is_file():
                if path.suffix==".txt":
                    parts.append('<a href="'+quote(name)+'">查看全文附件</a>')
                elif path.suffix in (".png",".jpg",".gif",".webp"):
                    parts.append('<img loading="lazy" alt="本地配图" src="'+quote(name)+'">')
        parts.append('</article>')
    with (base/(run+".html")).open("x",encoding="utf8") as fh:
        fh.write("\n".join(parts)+"</html>")


def settings(home, desktop_on, online, local_on=False):
    file=inside(home,SETTINGS)
    require(file.is_file(), "未配置微信采集，默认关闭")
    cfg=read(file)
    require(isinstance(cfg,dict) and cfg.get("enabled") is True,"微信采集默认关闭")
    require(not set(cfg)-set(FLAGS+LISTS+EXTRA+("enabled","session","limit","idle_seconds")), "配置有未知字段")
    for k in FLAGS:
        require(type(cfg.setdefault(k,False)) is bool, "开关必须是 JSON 布尔值")
    for k in LISTS:
        require(isinstance(cfg.setdefault(k,[]),list), k+" 需要数组")
    require(isinstance(cfg.setdefault("local_db",""),str), "local_db 需为字符串")
    require(type(cfg.setdefault("local_days",1)) is int and 1<=cfg["local_days"]<=30, "local_days 超出范围")
    require(isinstance(cfg.setdefault("local_image_key",""),str) and
            (not cfg["local_image_key"] or len(cfg["local_image_key"])==16), "local_image_key 需为 16 位字符串")
    require(isinstance(cfg.setdefault("skip_chats",[]),list) and
            all(isinstance(n,str) and 0<len(n)<=100 for n in cfg["skip_chats"]), "skip_chats 需为群名数组")
    require(isinstance(cfg.setdefault("skip_groups",{}),dict) and
            all(isinstance(k,str) and isinstance(v,list) and all(isinstance(n,str) for n in v)
                for k,v in cfg["skip_groups"].items()), "skip_groups 需为群 ID 到别名数组的对象")
    for k,default,low,high in [("limit",12,1,40),("idle_seconds",60,15,3600)]:
        require(type(cfg.setdefault(k,default)) is int and low<=cfg[k]<=high, k+" 超出范围")
    require(not desktop_on or cfg["desktop"],"桌面功能默认关闭")
    require(not online or cfg["network"],"网络功能默认关闭")
    require(not local_on or cfg["local"],"本地数据库读取默认关闭")
    for k in ("profiles","articles","exports"):
        require(all(isinstance(a,dict) for a in cfg[k]),k+" 必须是对象列表")
    profile_names=[a.get("name") for a in cfg["profiles"]]
    for names in (cfg["chats"],profile_names):
        require(all(isinstance(n,str) and 0<len(n)<=100 and n.strip()==n and
                    not any(ord(c)<32 for c in n) for n in names),"名单中含空白或无效名称")
        require(len(names)==len(set(names)),"名单有重复项")
    for a in cfg["profiles"]:
        require(not set(a)-{"name","biz","username"} and all(isinstance(s,str) for s in a.values()),"公众号字段错误")
    for a in cfg["articles"]:
        require(set(a)<={"account","url","title","date"} and all(isinstance(s,str) for s in a.values())
                and article_link(a.get("url")),"请配置公开文章地址")
    return cfg


def collect(home, cfg, use_desktop, online, history, repeat, use_local=False):
    base=inside(home,"wechat-sync")
    base.mkdir(exist_ok=True)
    state_file=inside(base,"state.json")
    old=read(state_file) if state_file.exists() else dict(windows={},sent={},queue={})
    at=dt.datetime.now().isoformat(timespec="seconds")
    run=dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    output=base/(run+".json")
    media=Media(output,cfg["ocr"],cfg["qr"])
    messages,links,reports,issues=[],[],[],[]
    source_text=[]
    for src in cfg["exports"]:
        path=inside(home,src.get("path"))
        assets=inside(home,src["assets"]) if src.get("assets") else None
        require(path.is_file() and path.suffix.lower() in (".json",".jsonl") and
                (assets is None or (assets.is_dir() and assets!=home)), "请核对消息来源文件和附件目录")
        rows=list(wechat(SimpleNamespace(path=path,assets=assets),media,source_text))
        messages.extend(rows)
        reports.append(dict(name=path.name,status="本地导出",loaded=len(rows),
                            modified=dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")))
        if not rows:
            issues.append(path.name+" 导出为空")
    export_count=len(messages)
    if use_desktop:
        require(cfg["profiles"] or cfg["chats"], "桌面名单为空")
        windows,news,checks,warnings=desktop.scan(base,cfg,old,media,history)
        messages.extend(windows)
        links.extend(news)
        reports.extend(checks)
        issues.extend(warnings)
    elif cfg["profiles"] or cfg["chats"]:
        issues.append("本轮未启用桌面核对")
    if use_local:
        local_rows,local_reports,local_issues,refreshed=wechat_local.scan(base,cfg,media)
        messages.extend(local_rows)
        reports.extend(local_reports)
        issues.extend(local_issues)
    else:
        if cfg["local"]:
            issues.append("本轮未启用本地库读取")
    shared=set()
    saved=old.get("shared_windows",{})
    watched={name:set(saved.get(name,[])) for name in cfg["chats"]} if cfg["follow_shared"] else {}
    from .skip import SkipPolicy
    skip = SkipPolicy(names=cfg.get("skip_chats",[]), pinned=cfg.get("skip_groups",{}))
    if any(skip.record(m) for m in messages):
        issues.append("有消息命中排除群，已跳过其分享链接跟踪")
    for pos,m in enumerate(messages):
        if re.search("未导入附件|附件缺失|缺件|图片识别失败|消息不可读",m["desc"]):
            issues.append(m["id"]+" 附件待核对")
        if cfg["follow_shared"] and not skip.record(m):
            link,body=source_text[pos] if pos<export_count else (m["link"],m["desc"])
            for url in [link,*LINK.findall(body)]:
                if article_link(url):
                    key=clean(url)["id"]
                    shared.add(key)
                    if pos>=export_count and m["label"] in watched:
                        watched[m["label"]].add(key)
                    links.append(dict(account="",url=url,title=""))
    old["shared_windows"]={name:sorted(ids) for name,ids in watched.items()}
    for ids in watched.values():
        shared.update(ids)
    links.extend(cfg["articles"])
    queue=old["queue"]
    for item in links:
        url=article_link(item["url"])
        ident=clean(url)["id"]
        prior=queue.get(ident,{})
        if prior.get("verified") and not item.get("verified"):
            continue
        queue[ident]=dict(prior,**{k:v for k,v in item.items() if v})
        queue[ident]["url"]=url
        if item.get("verified") and (not prior.get("verified") or
                any(item.get(k)!=prior.get(k) for k in ("title","account"))):
            queue[ident].pop("row",None)
            queue[ident].pop("revision",None)
    # An old watch must never authorize new traffic after its source has been removed.
    explicit={clean(a["url"])["id"] for a in cfg["articles"]}
    names={a["name"] for a in cfg["profiles"]}
    active={k:a for k,a in queue.items() if k in explicit or (a.get("verified") and a.get("account") in names)
            or k in shared}
    budget=dict(left=160,bytes=180*1024**2)
    revision=digest([cfg["images"],cfg["ocr"],cfg["qr"]])
    attempts=0
    posts=[]
    for key,entry in sorted(active.items(),key=lambda v:(v[1].get("last",""),v[0])):
        needs=repeat or entry.get("revision")!=revision or entry.get("retry")
        if online and needs and attempts<cfg["limit"]:
            if attempts:
                time.sleep(1)
            attempts+=1
            entry["last"]=at
            try:
                row,gaps=public_post.pull(entry,media,cfg["images"],budget)
                if not entry.get("verified"):
                    entry.update(title=row["title"],account=row["label"])
                entry.update(revision=revision,row=row,gaps=gaps,
                             retry=any("未取得" in g or "待人工" in g for g in gaps))
            except (ValueError,OSError,http.client.HTTPException) as error:
                entry.update(retry=True,gaps=["正文未取得，需核实 "+type(error).__name__])
        if entry.get("row") and entry.get("revision")!=revision:
            issues.append(key+" 识别设置已变更，待重新获取")
        if entry.get("gaps"):
            issues.append(key+" "+"、".join(entry["gaps"]))
        if entry.get("row"):
            posts.append(entry["row"])
        else:
            issues.append(key+" 仅链接，正文待补")
            link=entry["url"]
            posts.append(record("mp",link.split("&chksm=")[0],entry.get("title") or "推文待核实",
                         "【未取得正文，请查看来源】",entry.get("account") or "公众号",media,[],link,
                         account=entry.get("account") or "公众号"))
    require(messages or active or reports or issues,"未选择有效来源")
    by_id={}
    for row in messages+posts:
        normalize(row)
        ident=row["id"]
        require(ident not in by_id or by_id[ident]==row, "同一编号出现冲突内容，未更新状态")
        by_id[ident]=row
    changed=[row for k,row in by_id.items() if repeat or old["sent"].get(k)!=digest(row)]
    require(len(json.dumps(changed,ensure_ascii=False,indent=2).encode())<32*1024**2,
            "单批清单超限，请按来源分批")
    report=dict(at=at,run=run,output=output.name,desktop=use_desktop,network=online,
                local=use_local,messages=len(messages),articles=len(active),
                fetched=attempts,changed=len(changed),reports=reports,issues=issues,
                partial=bool(issues))
    if posts:
        reading_page(base,run,posts)
        report["reading"]=run+".html"
    write(output,changed)
    write(base/(run+".report.json"),report)
    old["sent"].update({k:digest(row) for k,row in by_id.items()})
    old["last"]=report
    library=[]
    for entry in active.values():
        date=next((i.get("published") for i in entry.get("row",{}).get("articles",[])),None)
        library.append(dict(url=entry["url"],title=entry.get("title") or "推文待核实",
                            account=entry.get("account") or "公众号",published=date or entry.get("date","")))
    write(inside(base,"library.json"),dict(items=library,accounts=[a for a in reports if "gaps" in a],
          at=at,partial=bool(issues)),replace=True)
    write(state_file,old,replace=True)
    print(f"消息 {len(messages)}，已知推文 {len(active)}，本轮新增或变化 {len(changed)}，缺口 {len(issues)}")
    print(output)
    print("覆盖报告",base/(run+".report.json"))
    return output,report


def sync(home=HOME, *, use_desktop=False, online=False, history=False, repeat=False, use_local=False):
    require(home.resolve()==home,"运行目录不能是链接")
    cfg=settings(home,use_desktop,online,use_local)
    require(not history or use_desktop,"历史补读需指定桌面")
    lock=home/".wechat-sync-lock"
    lock.mkdir()
    try:
        return collect(home,cfg,use_desktop,online,history,repeat,use_local)
    finally:
        lock.rmdir()


def main():
    parser=argparse.ArgumentParser(description="增量同步，所有功能须显式启用")
    parser.add_argument("--desktop",action="store_true",help="核对指定桌面窗口")
    parser.add_argument("--online",action="store_true",help="拉取已授权的公开推文")
    parser.add_argument("--history",action="store_true",help="尝试向前查看更多可见推文")
    parser.add_argument("--local",action="store_true",help="只读本机微信数据库与图片（需已登录客户端）")
    parser.add_argument("--repeat",action="store_true",help="重发当前导出和推文，联网时重新获取部分正文")
    args=parser.parse_args()
    try:
        _,report=sync(use_desktop=args.desktop,online=args.online,history=args.history,
                      repeat=args.repeat,use_local=args.local)
        if report["partial"]:
            raise SystemExit(2)
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as exc:
        parser.error(f"未完成，请核对设置与最新报告。{exc}")


if __name__=="__main__":
    main()
