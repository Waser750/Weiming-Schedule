"""Optional reading copies for PDF, DOCX and PPTX. Does not change the input."""
import argparse
from hashlib import sha256
import io
from pathlib import Path
from backend.files import detect, office_text
from .workflow import attachment, read, require, write


def document(data, ext):
    if ext != "pdf":
        return office_text(data, ext)
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("PDF 抽取需先安装 pypdf，原件仍可用浏览器预览") from None
    doc = PdfReader(io.BytesIO(data))
    require(not doc.is_encrypted, "加密的 PDF 请自行核对原件")
    out = []
    total = 0
    for n, page in enumerate(doc.pages, 1):
        if n > 200 or total > 500_000:
            out.append("【超出阅读副本上限，后续页面须核对原件】")
            break
        body = (page.extract_text() or "").strip()
        if len(body) < 12:
            body += "\n【可提取文字过少，可能需要查看原图】"
        if len(body) > 80000:
            body = body[:80000] + "\n【本页文字过长，请核对原件】"
        out.append(f"第 {n} 页\n{body}")
        total += len(body)
    require(out, "PDF 无可读页面")
    return "\n\n".join(out)


def extract(path):
    path = Path(path).resolve(strict=True)
    require(path.suffix.lower()==".json" and path.stat().st_size <= 32*1024**2, "需要 32 MiB 以内的 JSON")
    result = path.with_suffix(".with-text.json")
    require(not result.exists(), "已有同名副本，请使用新批次名")
    rows = read(path)
    require(isinstance(rows, list), "输入须为数组")
    dest = path.parent / "reading-copies"
    require(dest.resolve()==dest, "阅读副本目录不能使用链接")
    count = 0
    for row in rows:
        names = row.get("files", [])
        require(isinstance(names, list), "files 必须为数组")
        for name in names[:]:
            attachment(path.parent, name)
            original = path.parent / name
            ext = original.suffix.lower()[1:]
            if ext not in ("docx", "pptx", "pdf"):
                continue
            data = original.read_bytes()
            require(detect(data, name) == ext, "文件类型不匹配")
            content = ("阅读副本 · " + original.name + "\n图表、公式、批注与版式须核对原件。\n\n"
                       + document(data, ext)).encode("utf8")
            copy = dest / (sha256(content).hexdigest() + ".txt")
            dest.mkdir(exist_ok=True)
            require(copy.resolve() == copy, "阅读副本不能是链接")
            if copy.exists():
                require(copy.read_bytes() == content, "阅读副本不一致")
            else:
                with copy.open("xb") as f:
                    f.write(content)
            names.append(copy.relative_to(path.parent).as_posix())
            count += 1
    write(result, rows)
    print(f"生成 {count} 份文字副本，请核对无法提取的内容。输出 {result}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="为本地清单生成可逐块核对的文档文字副本")
    parser.add_argument("input")
    try:
        extract(parser.parse_args().input)
    except Exception as error:
        parser.error(f"未完成，请检查文件和依赖。{error}")
