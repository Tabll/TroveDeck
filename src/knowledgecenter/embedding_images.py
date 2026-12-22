"""Ephemeral visual chunks: inline pixels only, never remote URL fetching."""

import base64
import io
import warnings

from PIL import Image, ImageOps

from .common import Problem

MAX_IMAGE = 3 * 1024 * 1024
MAX_TOTAL = 24 * 1024 * 1024
MAX_IMAGES = 100


def validate_image(value):
    try:
        header, encoded = value.split(",", 1)
        if header not in {"data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64"}:
            raise ValueError("invalid_type")
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > MAX_IMAGE:
            raise ValueError("size")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.width * image.height > 4_000_000 or image.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError("pixels")
                image.verify()
        return raw
    except ValueError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning:
        raise Problem("embedding_invalid_image", "检索图片无效或超过处理上限", 422) from None


def encode_image(raw):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as original:
                if original.width * original.height > 40_000_000:
                    raise ValueError("pixels")
                image = ImageOps.exif_transpose(original).convert("RGB")
                image.thumbnail((1536, 1536))
                # Preserve the existing sensitive-content quarantine before cloud upload.
                import pytesseract

                from .parsers import check_secret

                check_secret(pytesseract.image_to_string(image, lang="chi_sim+eng", timeout=30))
                output = io.BytesIO()
                image.save(output, "JPEG", quality=82)
                if len(output.getvalue()) > MAX_IMAGE:
                    raise ValueError("size")
                return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode()
    except ValueError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning:
        raise Problem("embedding_invalid_image", "资料图片无法安全解析", 422) from None


def visual_chunks(path):
    ext = path.suffix.lower()
    result, total = [], 0

    def add(raw, location, label):
        nonlocal total
        if len(result) >= MAX_IMAGES:
            raise Problem(
                "embedding_visual_limit", "图文索引每份资料最多处理 100 张图片或 PDF 页面，请拆分资料", 422
            )
        value = encode_image(raw)
        total += len(value)
        if total > MAX_TOTAL:
            raise Problem("embedding_visual_limit", "图文索引图片总量超过 24 MiB，请拆分资料", 422)
        result.append({"text": label, "image": value, "location": {**location, "modality": "image"}})

    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        add(path.read_bytes(), {"image": path.name}, "图片视觉内容")
    elif ext in {".html", ".htm"}:
        from bs4 import BeautifulSoup

        from .parsers import decode

        soup = BeautifulSoup(decode(path.read_bytes()), "html.parser")
        for node in soup(["script", "style", "nav", "iframe", "object", "form"]):
            node.decompose()
        for i, image in enumerate(soup.find_all("img")):
            source = image.get("src", "")
            if not source.startswith("data:image/"):
                # All authored article images are archived inline. Imported external
                # references are not fetched or silently sent to an upstream URL fetcher.
                raise Problem("embedding_external_image", "文章含未归档的外链图片，请先在编辑器补传图片", 422)
            try:
                raw = base64.b64decode(source.split(",", 1)[1], validate=True)
            except ValueError, IndexError:
                raise Problem("embedding_invalid_image", "文章内嵌图片格式无效", 422) from None
            add(raw, {"image_number": i + 1}, (image.get("alt") or "文章图片")[:500])
    elif ext == ".pdf":
        import pymupdf as fitz

        with fitz.open(path) as document:
            if document.needs_pass:
                raise Problem("encrypted_document", "加密 PDF 需要先解除密码")
            if len(document) > MAX_IMAGES:
                raise Problem("embedding_visual_limit", "图文索引 PDF 最多 100 页，请拆分资料", 422)
            for i, page in enumerate(document):
                scale = min(1.5, 1536 / max(page.rect.width, page.rect.height))
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                add(
                    pixmap.tobytes("png"),
                    {"page_start": i + 1, "page_end": i + 1},
                    f"PDF 第 {i + 1} 页视觉内容",
                )
    return result
