"""Weiming Schedule, local single-user edition."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from backend import demo, importer, server, store

ROOT = Path(__file__).resolve().parent


def main():
    cli = argparse.ArgumentParser(description="未名日程 · 本地看板")
    cli.add_argument("--demo", action="store_true", help="使用独立的演示库")
    cli.add_argument("--open", action="store_true", help="启动后打开浏览器")
    cli.add_argument("--port", type=int, help="指定本地端口，0 为自动分配")
    cli.add_argument("--import", dest="feeds", type=Path, nargs="+", help="导入一个或多个 JSON，完成后退出")
    cli.add_argument("--dry-run", action="store_true", help="校验导入，不提交")
    cli.add_argument("--check", action="store_true", help="检查数据库，完成后退出")
    args = cli.parse_args()
    if args.dry_run and not args.feeds:
        cli.error("--dry-run 需要 --import")
    if args.demo and args.feeds:
        cli.error("演示模式不导入外部文件，请切换到个人模式")
    port = args.port if args.port is not None else (18786 if args.demo else 18785)
    if not 0 <= port <= 65535:
        cli.error("端口范围为 0 至 65535")
    data = ROOT / "runtime" / ("demo" if args.demo else "personal")
    store.check(data.resolve() == data, "请勿将数据目录链接到其他位置")
    path = data / "board.sqlite"
    store.check(path.resolve() == path, "数据库路径不能是链接")
    store.init(path, args.demo)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        if args.demo:
            demo.seed(db, data / "attachments")
        if args.feeds:
            with db:
                result = importer.ingest(db, map(importer.load, args.feeds), data/"attachments", dry_run=args.dry_run)
            print(json.dumps(result, ensure_ascii=False))
        if args.check:
            store.check(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok", "数据库完整性错误")
            store.check(not db.execute("PRAGMA foreign_key_check").fetchall(), "关联检查失败")
            events = store.snapshot(db)["events"]
            for event in events:
                for file in event["files"]:
                    saved = data / "attachments" / file["id"]
                    store.check(saved.is_file() and saved.resolve() == saved and
                                importer.files.sha(saved.read_bytes()) == file["id"], "附件缺失或已变化")
            print("核对通过，共",len(events),"项")
    if not args.feeds and not args.check:
        server.serve(path, port, args.demo, args.open)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as error:
        raise SystemExit(f"操作未完成，{error}") from error
