"""Build a reproducible, allowlisted archive. Never walk or copy runtime state."""
import argparse
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
FILES = """
.gitattributes
.gitignore
LICENSE
NOTICE.md
README.md
app.py
backend/__init__.py
backend/articles.py
backend/demo.py
backend/files.py
backend/importer.py
backend/server.py
backend/store.py
collectors/README.md
collectors/__init__.py
collectors/__main__.py
collectors/content.py
collectors/test_collectors.py
collectors/SYNC.md
collectors/chats.ps1
collectors/desktop.py
collectors/profile.ps1
collectors/public_post.py
collectors/sync.py
collectors/wechat_db.py
collectors/direct.py
collectors/wechat_local.py
collectors/skip.py
collectors/forward.py
collectors/media.py
collectors/test_sync.py
collectors/EXTERNAL.md
collectors/inbox.py
collectors/external.py
collectors/test_external.py
examples/external.example.json
examples/wechat.example.json
demo.cmd
docs/calendar.png
docs/deploy.md
docs/format.md
docs/mobile.png
docs/overview.png
docs/privacy.md
examples/brief.txt
examples/chat.jsonl
examples/inbox.json
frontend/LICENSE-lucide.txt
frontend/articles.js
frontend/files.js
frontend/icons.js
frontend/index.html
frontend/lake-night.svg
frontend/lake.svg
frontend/mark.svg
frontend/style.css
frontend/theme.js
frontend/ui.js
pipeline/PROMPTS.md
pipeline/README.md
pipeline/__init__.py
pipeline/__main__.py
pipeline/extract.py
pipeline/model.py
pipeline/test_pipeline.py
pipeline/workflow.py
portal/README.md
portal/common.mjs
portal/example.json
portal/index.mjs
portal/readPage.mjs
portal/scan.mjs
portal/test.mjs
start.cmd
tests/__init__.py
tests/test_board.py
tests/ui.cjs
tools/__init__.py
tools/prepare.py
tools/release.py
third_party/LICENSE-chatlog.txt
third_party/LICENSE-wcdb-key-tool.txt
""".split()
IMAGES = {
    "docs/calendar.png": "6ea7dc697b5990d28832faa8a53e6b7fd844c5a8451015751c97eb6327bd6b79",
    "docs/mobile.png": "62e943ed8ca4fb13a3554cadd170227101c44b4f6b82f0509782e9b6b24588b1",
    "docs/overview.png": "edf8df9ee141f0f85b701b1f24198fdfe8c4ea18a4ca0bc4d5877371dd20b4ff",
}
RULES = {
    "local path": r"(?i)\b[a-z]:[\\/][a-z0-9_.\u4e00-\u9fff]|/(?:Users|home)/[\w.-]+/",
    "session": r"(?i)\b(?:schedule|session)-[a-f0-9-]{32,}",
    "contact": r"(?i)(?:\bwxid_[a-z0-9_-]+|[@]chatroom\b|\bgh_[a-f0-9]{8,}|(?<!\w)1[3-9]\d{9}(?!\w))",
    "key": r"(?i)-----BEGIN (?:\w+ )?PRIVATE KEY-----|\b(?:ghp_|github_pat_|sk-)[a-z0-9_-]{20,}",
    "credential": r"""(?i)(?:password|api_key|authorization|access_token)\s*[:=]\s*["'][^"'\n]{8,}["']""",
    "mailbox": r"(?i)\b[\w.+-]+@(?!(?:example\.(?:org|com|net)|weiming\.local)\b)[a-z0-9.-]+\.[a-z]{2,}\b",
}


def inspect_sources():
    listed = {s[2:] for s in (ROOT/".gitignore").read_text("utf8").splitlines()
              if s.startswith("!/") and not s.endswith("/")}
    if set(FILES) != listed or len(FILES) != len(set(FILES)):
        raise ValueError("打包清单和 Git 白名单不同或含重复项")
    sources = {}
    for name in FILES:
        path = ROOT/name
        if not path.is_relative_to(ROOT) or not path.is_file() or path.resolve()!=path or path.stat().st_size > 2_000_000:
            raise ValueError("文件缺失、链接或超限 " + name)
        raw = path.read_bytes()
        if name in IMAGES:
            if sha256(raw).hexdigest()!=IMAGES[name]:
                raise ValueError("截图已变化，需人工复核 " + name)
        else:
            text = raw.decode("utf-8").replace("\r\n", "\n")
            if "\x00" in text:
                raise ValueError("二进制文件 " + name)
            for reason, rule in RULES.items():
                hit = re.search(rule, text)
                if hit:
                    line = text.count("\n",0,hit.start()) + 1
                    raise ValueError(f"疑似敏感信息 {name} 第 {line} 行 ({reason})")
            if name.endswith(".py"):
                ast.parse(text, filename=name)
            if name.endswith(".json"):
                json.loads(text)
            if name=="examples/external.example.json":
                if sha256(text.encode("utf-8")).hexdigest()!="e766bca72f497fc1cc5ef7a0ab01ac6ece5bf4f347ab2d70b883d4e2c977950b":
                    raise ValueError("请恢复默认关闭的外部消息模板 "+name)
            if name=="examples/wechat.example.json":
                # Only the audited, disabled template with empty watch lists may ship.
                if sha256(text.encode("utf-8")).hexdigest()!="6c67882575eeba3e0bc7f3015a2fc84ea0bdb628b1191cdd4f6c4ec47b37bcc8":
                    raise ValueError("请恢复已审核的默认关闭配置 "+name)
            if name.endswith(".jsonl"):
                for line in text.splitlines():
                    json.loads(line)
            raw = (text.replace("\n","\r\n") if name.endswith(".cmd") else text).encode("utf-8")
        sources[name] = raw
    return sources


def main():
    parser = argparse.ArgumentParser(description="白名单检查与本地打包")
    parser.add_argument("--check",action="store_true")
    args = parser.parse_args()
    sources = inspect_sources()
    print(f"已检查 {len(sources)} 个候选文件，其中 {len(IMAGES)} 张演示截图")
    if args.check:
        return
    dest = ROOT/"dist"
    if dest.resolve()!=dest:
        raise ValueError("打包目录不能是链接")
    dest.mkdir(exist_ok=True)
    target = dest/"Weiming-Schedule.zip"
    with tempfile.NamedTemporaryFile(dir=dest,delete=False) as temp:
        with ZipFile(temp,"w",compression=ZIP_DEFLATED) as archive:
            for name, data in sources.items():
                entry = ZipInfo("Weiming-Schedule/"+name)
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    with ZipFile(temp.name) as archive:
        if archive.testzip() or len(archive.infolist()) != len(sources):
            raise ValueError("压缩包校验失败")
        for name, data in sources.items():
            if archive.read("Weiming-Schedule/"+name)!=data:
                raise ValueError("压缩包条目不一致 "+name)
    os.replace(temp.name,target)
    print(target, sha256(target.read_bytes()).hexdigest())


if __name__=="__main__":
    main()
