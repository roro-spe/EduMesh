"""Convert local handouts into editable plain text. No uploads are published automatically."""
import re
from pathlib import Path

import fitz
from fastapi import HTTPException

from backend.schemas.courses import Chapter


MAX_FILE = 10 * 1024 * 1024


def parse_handout(filename: str, payload: bytes):
    path = Path(filename)
    suffix = path.suffix.lower()
    if suffix not in {".pdf", ".md", ".markdown"}:
        raise HTTPException(422, "请上传 PDF 或 Markdown 讲义")
    if not payload:
        raise HTTPException(422, "讲义内容为空")
    if len(payload) > MAX_FILE:
        raise HTTPException(413, "单份讲义最大支持 10 MB")
    sections = []
    total = 0

    def add(title, body):
        nonlocal total
        body = body.replace("\x00", "").strip()
        if not body:
            return
        total += len(body)
        if total > 300000:
            raise HTTPException(413, "文件文字超过 30 万字，请分批导入")
        title = title.replace("\x00", "").strip() or "未命名章节"
        for start in range(0, len(body), 30000):
            if len(sections) >= 80:
                raise HTTPException(413, "导入后超过 80 个章节，请拆分讲义")
            label = title[:145] + (f"（续 {start // 30000}）" if start else "")
            sections.append(Chapter(title=label, content=body[start:start + 30000]))

    if suffix == ".pdf":
        try:
            with fitz.open(stream=payload, filetype="pdf") as pdf:
                if not pdf.is_pdf or pdf.needs_pass:
                    raise HTTPException(422, "请使用未加密的 PDF 文件")
                if len(pdf) > 80:
                    raise HTTPException(413, "单次最多导入 80 页 PDF")
                for page in pdf:
                    add(f"{path.stem[:120]} · 第 {page.number + 1} 页", page.get_text())
        except (RuntimeError, ValueError, fitz.FileDataError) as exc:
            raise HTTPException(422, "PDF 无法读取，请检查文件") from exc
    else:
        try:
            source = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "Markdown 请使用 UTF-8 编码") from exc
        if "\x00" in source or source.startswith("%PDF-"):
            raise HTTPException(422, "Markdown 文件格式无效")
        title, lines, fence = path.stem, [], None
        for line in source.splitlines():
            if line.lstrip().startswith(("\x60\x60\x60", "~~~")):
                marker = line.lstrip()[:3]
                fence = None if fence == marker else (fence or marker)
            heading = None if fence else re.match(r"^#{1,6}\s+(.+)", line)
            if heading:
                add(title, "\n".join(lines))
                title, lines = heading[1], []
            else:
                lines.append(line)
        add(title, "\n".join(lines))
    if not sections:
        raise HTTPException(422, "未提取到文字，请使用含文字的 PDF 或 Markdown 讲义")
    return sections
