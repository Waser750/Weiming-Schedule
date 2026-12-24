"""Version 1 of the local, append-only message handoff. No external processes or network."""
import json
import os
from pathlib import Path, PureWindowsPath
import re
import tempfile

from backend.importer import normalize
from pipeline.workflow import require, unique, digest
from .content import TYPES

HOME = Path(__file__).resolve().parents[1]/"runtime"
PAGE_LIMIT = 4 * 1024**2
MAX_SEQ = 999999999999
FIELDS = {"id","conversation","sender","timestamp","title","text","link","files",
          "due","time","priority","tags","kind"}


def component(name):
    require(isinstance(name,str) and re.fullmatch("[a-z][a-z0-9_-]{0,39}",name)
            and not re.fullmatch("con|prn|aux|nul|com[0-9]|lpt[0-9]",name), "来源代号无效")
    return name


def safe(path):
    require(path.is_absolute() and not path.is_symlink() and path.resolve()==path,
            "拒绝链接或非绝对工作目录")
    return path


def inbox(name, home=HOME):
    return safe(safe(home)/"external-inbox"/component(name))


def page_path(folder, sequence):
    require(type(sequence) is int and 1<=sequence<=MAX_SEQ, "页号需为 1 至 12 位正整数")
    return safe(folder/f"{sequence:012d}.json")


def asset(ref):
    if isinstance(ref,str):
        ref={"path":ref}
    require(isinstance(ref,dict) and set(ref)<={"path","sha256"}, "附件描述无效")
    name=ref.get("path")
    require(isinstance(name,str) and len(name)<=240 and not re.search(r'[\\:*?"<>|\x00-\x1f]',name)
            and all(part and not part.endswith((".", " ")) and
                    not re.match(r"(?i)^(?:con|aux|prn|nul|lpt[0-9¹²³]|com[0-9¹²³])(?:\.|$)",part)
                    for part in name.split("/")) and PureWindowsPath(name).suffix.lower() in TYPES,
            "附件必须是 assets 内受支持的相对文件")
    if "sha256" in ref:
        require(isinstance(ref["sha256"],str) and re.fullmatch("[a-f0-9]{64}",ref["sha256"]),
                "sha256 应为小写十六进制")
    return name,ref.get("sha256")


def message(source, item):
    require(isinstance(item,dict) and not set(item)-FIELDS, "消息字段有误")
    for k in set(item)-{"files","tags"}:
        value=item[k]
        require(isinstance(value,str) and "\x00" not in value and
                len(value)<=(500_000 if k=="text" else 8192 if k=="link" else 500),
                "消息字段类型或长度有误")
    key=item.get("id","")
    require(key.strip() and key==key.strip(), "需要稳定的消息 id")
    refs=item.get("files",[])
    require(isinstance(refs,list) and len(refs)<=32, "文件列表无效或超过 32 个")
    names=[asset(ref)[0] for ref in refs]
    require(len(names)==len(set(names)), "附件重复")
    body=item.get("text","").strip()
    title=item.get("title","").strip() or " ".join(body[:96].split()) or (Path(names[0]).name if names else "")
    require(title,"消息缺少标题、正文或附件")
    label=item.get("conversation","").strip() or source
    row=dict(source="external",id=source+"-"+digest(key),label=label,title=title,desc="",files=[])
    for k in ("tags","link","priority","due","time"):
        if k in item:
            row[k]=item[k]
    normalize(row)
    return row


def decode(raw, source, sequence):
    require(0<len(raw)<=PAGE_LIMIT,"页为空或超过 4 MiB")
    page=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=unique)
    require(isinstance(page,dict) and set(page)=={"version","sequence","messages"}
            and type(page["version"]) is int and page["version"]==1
            and type(page["sequence"]) is int and page["sequence"]==sequence,"版本或页号不符")
    rows=page["messages"]
    require(isinstance(rows,list) and 1<=len(rows)<=500,"每页须包含 1 至 500 条消息")
    ids=set()
    for i,item in enumerate(rows,1):
        try:
            row=message(source,item)
            require(row["id"] not in ids,"同一页含重复 id")
            ids.add(row["id"])
            json.dumps(item,ensure_ascii=False,allow_nan=False).encode()
        except (TypeError,ValueError,OverflowError) as exc:
            raise ValueError(f"第 {i} 条消息无效") from exc
    return rows


def publish(source, sequence, messages, *, home=HOME):
    """Optional producer API. Stage local assets before publishing. A replay must match exactly."""
    folder=inbox(source,home)
    path=page_path(folder,sequence)
    raw=json.dumps(dict(version=1,sequence=sequence,messages=messages),
                   ensure_ascii=False,allow_nan=False,sort_keys=True).encode("utf8")
    decode(raw,source,sequence)
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as temp:
        temp.write(raw)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        try:
            if os.name=="nt":
                os.rename(temp.name,path)  # Windows rename refuses existing destinations.
            else:
                os.link(temp.name,path)
        except FileExistsError:
            require(path.is_file() and path.stat().st_size==len(raw) and path.read_bytes()==raw,
                    "此页号已使用，修改请发布新页")
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return path
