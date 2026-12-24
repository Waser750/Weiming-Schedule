"""Optional scheduled collection. Never imports into the personal database."""
import argparse
from contextlib import nullcontext
import sqlite3
import datetime
import json
from pathlib import Path
import subprocess
import sys
from pipeline.workflow import Batch, combine

ROOT = Path(__file__).resolve().parents[1]


def prepare(args, root=ROOT):
    stamp = args.batch or datetime.date.today().isoformat()
    if not stamp.isascii() or not stamp.replace("-", "").isalnum() or len(stamp)>40:
        raise ValueError("批次名只能使用英文字母、数字和短横线")
    home = root/"runtime"
    home.mkdir(exist_ok=True)
    lock = home/".preparing"
    if home.resolve()!=home:
        raise ValueError("请勿使用链接目录")
    lock.mkdir()
    try:
        run = home/("run-"+stamp)
        output = home/("day-"+stamp+".json")
        if output.exists() or run.exists():
            raise ValueError("批次名已存在。请核对原批次，重试时用 --batch 设新名称")
        run.mkdir()
        inputs = []
        def step(*cmd):
            subprocess.run(cmd, check=True, cwd=root, timeout=1800)

        def collect(mode, *options):
            file = run/(mode+".json")
            step(sys.executable, "-B", "-X", "utf8", "-m", "collectors", mode, *options, "-o", str(file))
            inputs.append(file)

        if args.mail:
            collect("mail", "--days", str(args.days))
        if args.chat:
            collect("wechat", str(args.chat.resolve(strict=True)))
        if args.posts:
            collect("mp", *(str(p.resolve(strict=True)) for p in args.posts))
        if args.teaching:
            step("node", "portal/index.mjs", "scan", "--headless", "--files")
            inputs.append(home/"portal"/"teaching.json")
        if args.sync:
            from collectors.sync import sync
            file,report=sync(home,use_desktop=args.desktop,online=args.online,
                             history=args.history,use_local=args.local)
            if report["partial"]:
                raise ValueError("微信覆盖有缺口，保留当批清单和报告，请核实后手动合并或准备该清单")
            if report["changed"]:
                inputs.append(file)
            elif not inputs and not args.external:
                print("本轮未检测到变化，跳过分块")
                return
        handoff = nullcontext(None)
        if args.external:
            from collectors.external import delivery
            handoff = delivery(home,stamp,allow_partial=args.allow_incomplete_external)
        with handoff as external:
            if external:
                inputs.append(external)
            if not inputs:
                print("本轮未检测到变化，跳过分块")
                return
            for file in inputs:
                rows = json.loads(file.read_text("utf8"))
                print(file.name, len(rows), "条")
            combine(output, inputs)
            batch = Batch(output)
            batch.prepare()
        print("采集和分块完成，请核对来源及附件。未发布到看板。")
    finally:
        lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description="分批准备来源供整理，默认不启用任何来源")
    parser.add_argument("--mail", action="store_true", help="从 IMAP 收件箱读取")
    parser.add_argument("--days", type=int, default=2)
    parser.add_argument("--teaching", action="store_true", help="使用已有的教学网专用登录态")
    parser.add_argument("--chat", type=Path, help="有权使用的本地微信 JSON 或 JSONL")
    parser.add_argument("--posts", type=Path, nargs="+", help="已保存的本地文章 HTML")
    parser.add_argument("--batch", help="批次名，默认为本地日期")
    parser.add_argument("--sync",action="store_true",help="使用本地微信同步配置")
    parser.add_argument("--online",action="store_true",help="同步公开文章")
    parser.add_argument("--desktop",action="store_true",help="核对指定 Windows 会话")
    parser.add_argument("--history",action="store_true",help="补读可见推文")
    parser.add_argument("--local",action="store_true",help="只读本机微信数据库与本机图片")
    parser.add_argument("--external",action="store_true",help="接收已授权的外部消息，并准备尚未分块的变更")
    parser.add_argument("--allow-incomplete-external",action="store_true",help="已核对缺口，允许准备已收到的消息及可用原件")
    args = parser.parse_args()
    if args.allow_incomplete_external and not args.external:
        parser.error("缺口选项需要 --external")
    if (args.online or args.desktop or args.history or args.local) and not args.sync:
        parser.error("额外同步选项需要 --sync")
    if args.sync and (args.chat or args.posts):
        parser.error("同步模式请在配置中列出导出文件，离线 HTML 可另行合并")
    if not (args.mail or args.chat or args.posts or args.teaching or args.sync or args.external):
        parser.error("请至少选择一项来源")
    try:
        prepare(args)
    except (ValueError, OSError, subprocess.SubprocessError, sqlite3.Error, ImportError) as exc:
        parser.error(f"准备未完成，请核对执行结果。{exc}")


if __name__=="__main__":
    main()
