"""User-selected Windows UI Automation. Never launch or log in to the client."""
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
from .content import digest, article_link, title
from .__main__ import record
from pipeline.workflow import read, write, require


def invoke(session, task, script, *opts):
    exe = shutil.which("pwsh")
    require(os.name=="nt" and exe, "桌面采集需要 Windows 和 PowerShell 7.2+")
    command = [exe,"-NoProfile","-NonInteractive","-File",str(Path(__file__).with_name(script)),
               "-Enabled","-Session",str(session),"-TargetFile",str(task),*opts]
    proc = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                          timeout=240 if script=="profile.ps1" else 45,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    require(proc.returncode in (0,2), "未能核对桌面或目标，检查会话编号和窗口")
    return proc


def visible_rows(name, items, prior, media):
    """Only extend a timeline at an exact overlap. Never infer a date from UI positions."""
    require(isinstance(items,list) and all(isinstance(v,str) and v.strip() for v in items), "消息结构变化")
    hashes = [digest(v) for v in items]
    old = prior.get("tail",[])
    common = 0
    for n in range(min(len(old),len(hashes)),0,-1):
        if old[-n:]==hashes[:n]:
            common = n
            break
    warnings=[]
    if old and not common:
        warnings.append("可见消息与上次末尾未衔接，可能重复或漏读")
    if len(set(hashes)) < len(hashes):
        warnings.append("含相同文本，连续窗口中的重复消息可能无法区分")
    rows=[]
    seq=prior.get("seq",0)
    for item in items[common:]:
        seq += 1
        rows.append(record("wechat",digest("visible",name,seq,item),title(item)[:90],
                           item,name,media,[]))
    return rows,dict(tail=hashes,seq=seq),warnings


def scan(base, config, state, media, history):
    result, articles, reports, issues = [], [], [], []
    session = config.get("session")
    require(type(session) is int and session > 0, "须显式指定独立的 Windows 会话编号")
    if config["chats"]:
        task = base/"chats.json"
        write(task, dict(enabled=True,chats=config["chats"]),replace=True)
        proc = invoke(session,task,"chats.ps1")
        found=json.loads(proc.stdout)
        require([x["name"] for x in found]==config["chats"],"未按授权名单返回会话")
        for item in found:
            name=item["name"]
            if item["status"]!="loaded" or not item["items"]:
                issues.append(name+" 未匹配可见消息窗口")
                continue
            rows,remember,warnings=visible_rows(name,item["items"],state["windows"].get(name,{}),media)
            state["windows"][name]=remember
            issues.extend(name+" "+w for w in warnings)
            result.extend(rows)
            reports.append(dict(name=name,status="仅已加载的消息",loaded=len(item["items"]),new=len(rows)))
    for account in config["profiles"]:
        name=account["name"]
        folder=base/digest("profile",name)
        require(folder.resolve()==folder,"公众号目录不能是链接")
        folder.mkdir(exist_ok=True)
        task=folder/"target.json"
        file=folder/"profile.json"
        require(file.resolve()==file and task.resolve()==task,"公众号文件不能是链接")
        write(task,dict(enabled=True,name=name,username=account.get("username",""),biz=account.get("biz","")),replace=True)
        args=["-IdleSeconds",str(config["idle_seconds"]),"-Limit",str(config["limit"])]
        if history:
            args.append("-History")
        before=file.stat().st_mtime_ns if file.exists() else None
        try:
            proc=invoke(session,task,"profile.ps1",*args)
            require(file.is_file() and file.stat().st_mtime_ns!=before, "没有本轮主页回执")
            data=read(file)
            report=data["reports"]["profile"]
            if proc.returncode or report.get("gaps") or not report.get("overlap"):
                issues.append(name+" 主页有缺口")
            reports.append(dict(name=name,at=report["at"],status=report["status"],listed=len(report["titles"]),
                                gaps=len(report["gaps"]),loaded=report.get("loaded",0),new=report["new"],
                                remaining=len(data.get("history",{}).get("profile",{}).get("remaining",[]))))
            for art in data["articles"].values():
                url=article_link(art["url"])
                if not url:
                    issues.append(name+" 有无法确认的链接")
                    continue
                articles.append(dict(account=name,url=url,title=art["title"],date=art.get("date",""),verified=True))
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired):
            issues.append(name+" 本轮公众号核对失败")
            reports.append(dict(name=name,at=datetime.datetime.now().isoformat(timespec="seconds"),status="核对失败",gaps=1))
    return result,articles,reports,issues
