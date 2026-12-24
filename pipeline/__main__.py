"""Run from the repository root with python -m pipeline."""
import argparse
import http.client
from .workflow import Batch, combine


def main():
    parser = argparse.ArgumentParser(description="本地日程来源整理及复审")
    commands = parser.add_subparsers(dest="command", required=True)
    group = commands.add_parser("combine", help="汇总多个原始来源，保留附件相对位置")
    group.add_argument("output", help="目标 JSON，须位于各输入的共同目录")
    group.add_argument("inputs", nargs="+", help="各个输入 JSON 路径")
    for name, help_text in (("prepare", "生成分块和待填计划"), ("draft", "显式请求本地模型生成建议"),
                            ("audit", "反查原文并生成独立复审表"), ("release", "校验并导出已核对记录")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("input", help="本批原始 JSON 数组")
        if name == "draft":
            command.add_argument("--model", required=True, help="本机服务提供的模型名")
            command.add_argument("--port", type=int, default=11434, help="127.0.0.1 服务端口")
    args = parser.parse_args()
    try:
        if args.command == "combine":
            return combine(args.output, args.inputs)
        batch = Batch(args.input)
        if args.command == "draft":
            from .model import draft
            draft(batch, args.model, args.port)
        else:
            getattr(batch, args.command)()
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, http.client.HTTPException) as exc:
        parser.error(f"未通过，请检查输入、文件路径或操作顺序。{exc}")


if __name__ == "__main__":
    main()
