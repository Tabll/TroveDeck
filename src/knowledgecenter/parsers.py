"""Bounded format adapters; no remote fetches, scripts or macros are executed."""

import csv
import re
import zipfile
from io import StringIO
from pathlib import Path

from .common import Problem
from .document_structure import (
    CHUNK_VERSION,
    LEGACY_CHUNK_VERSION,
    docx_blocks,
    html_blocks,
    markdown_blocks,
    pieces,
)

SUSPICIOUS = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\b(?:sk-[A-Za-z0-9_-]{24,}|AKIA[A-Z0-9]{16})|(?:password|passwd|api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]\s*['\"]?[^\s'\"<]{8,}",
    re.I,
)


def check_secret(text):
    if SUSPICIOUS.search(text):
        raise Problem("quarantined_sensitive", "检测到疑似凭据，未写入普通索引")


def decode(raw):
    for encoding in ["utf-8-sig", "gb18030"]:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise Problem("unsupported_encoding", "无法识别文本编码")


def check_archive(path):
    with zipfile.ZipFile(path) as archive:
        items = archive.infolist()
        if len(items) > 5000 or sum(x.file_size for x in items) > 250 * 1024 * 1024:
            raise Problem("expanded_file_too_large", "文档解压后超过处理限额")


def parse(path: Path, *, structure_version=CHUNK_VERSION):
    if structure_version not in {CHUNK_VERSION, LEGACY_CHUNK_VERSION}:
        raise Problem("parser_version_mismatch", "不支持的解析规则")
    structured = structure_version == CHUNK_VERSION
    ext = path.suffix.lower()
    blocks = []
    if ext in {".docx", ".pptx", ".xlsx"}:
        check_archive(path)
    if ext == ".pdf":
        import pymupdf as fitz

        with fitz.open(path) as document:
            if document.needs_pass:
                raise Problem("encrypted_document", "加密 PDF 需要先解除密码")
            if len(document) > 1000:
                raise Problem("too_many_pages", "PDF 超过 1000 页")
            for number, page in enumerate(document):
                text = page.get_text()
                if len(text.strip()) < 20:
                    import pytesseract
                    from PIL import Image

                    if page.rect.width * page.rect.height * 2.25 > 40000000:
                        raise Problem("image_too_large", "PDF 页面像素超过限制")
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), colorspace=fitz.csRGB)
                    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                    text = pytesseract.image_to_string(image, lang="chi_sim+eng", timeout=120)
                blocks.append((text, {"page_start": number + 1, "page_end": number + 1}))
    elif ext in {".png", ".jpg", ".jpeg", ".webp"}:
        import pytesseract
        from PIL import Image

        with Image.open(path) as image:
            if image.width * image.height > 40000000:
                raise Problem("image_too_large", "图片像素超过限制")
            blocks.append(
                (pytesseract.image_to_string(image, lang="chi_sim+eng", timeout=120), {"image": path.name})
            )
    elif ext == ".docx":
        from docx import Document

        doc = Document(path)
        if structured:
            blocks = docx_blocks(doc)
        else:
            for i, paragraph in enumerate(doc.paragraphs):
                if paragraph.text.strip():
                    blocks.append((paragraph.text, {"paragraph": i + 1}))
            for i, table in enumerate(doc.tables):
                rows = [" | ".join(cell.text for cell in row.cells) for row in table.rows]
                for n, row in enumerate(rows):
                    blocks.append(((rows[0] + "\n" if n else "") + row, {"table": i + 1, "row": n + 1}))
    elif ext == ".pptx":
        from pptx import Presentation

        for i, slide in enumerate(Presentation(path).slides):
            text = "\n".join(shape.text for shape in slide.shapes if shape.has_text_frame)
            blocks.append((text, {"slide": i + 1}))
    elif ext == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            count = 0
            for sheet in wb:
                header = ""
                for i, row in enumerate(sheet.iter_rows(values_only=True)):
                    count += 1
                    if count > 100000:
                        raise Problem("too_many_rows", "表格超过 100000 行")
                    text = " | ".join(str(x) if x is not None else "" for x in row)
                    if i == 0:
                        header = text
                    blocks.append(
                        (
                            (header + "\n" if i else "") + text,
                            {"sheet": sheet.title, "row_start": i + 1, "row_end": i + 1},
                        )
                    )
        finally:
            wb.close()
    elif ext == ".csv":
        reader = csv.reader(StringIO(decode(path.read_bytes())))
        header = ""
        for i, row in enumerate(reader):
            if i >= 100000:
                raise Problem("too_many_rows", "表格超过 100000 行")
            text = " | ".join(row)
            if i == 0:
                header = text
            blocks.append(((header + "\n" if i else "") + text, {"row_start": i + 1, "row_end": i + 1}))
    else:
        text = decode(path.read_bytes())
        if structured and ext in {".html", ".htm"}:
            blocks = html_blocks(text)
        elif structured and ext == ".md":
            check_secret(text)
            blocks = markdown_blocks(text)
        else:
            if ext in {".html", ".htm"}:
                from bs4 import BeautifulSoup

                soup = BeautifulSoup(text, "html.parser")
                for tag in soup(["script", "style", "nav", "iframe", "object", "form"]):
                    tag.decompose()
                text = soup.get_text("\n")
            for i, line in enumerate(text.splitlines()):
                blocks.append((line, {"line_start": i + 1, "line_end": i + 1}))
    total = 0
    chunks = []
    for text, location in blocks:
        check_secret(text)
        total += len(text)
        if total > 10000000:
            raise Problem("text_too_large", "解析正文超过处理限额")
        # Conservative character bound; the model service additionally rejects any token truncation.
        if structured:
            chunks.extend(pieces(text, location))
        else:
            for start in range(0, len(text), 560):
                piece = text[start : start + 640].strip()
                if piece:
                    chunks.append({"text": piece, "location": {**location, "character_start": start}})
        if len(chunks) > 20000:
            raise Problem("too_many_chunks", "文档片段数超过限制")
    if not chunks:
        raise Problem("no_extractable_text", "没有可提取的正文")
    return chunks
