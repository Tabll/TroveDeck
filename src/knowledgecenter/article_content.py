"""Bounded, inert rich articles with self-contained raster images."""

import base64
import binascii
import html
import re
from io import BytesIO
from urllib.parse import urlsplit

import nh3
from bs4 import BeautifulSoup
from PIL import Image, UnidentifiedImageError

from .common import Problem
from .document_block_content import BLOCK_ATTRIBUTE, LEAVES, MAX_BLOCKS, UUID_PATTERN, internal_link
from .parsers import check_secret, decode

ARTICLE_MAX_BYTES = 20 * 1024 * 1024
BLOCK_MARKER_BYTES = len(f' {BLOCK_ATTRIBUTE}=""') + 36
EDITOR_MAX_BYTES = ARTICLE_MAX_BYTES + MAX_BLOCKS * BLOCK_MARKER_BYTES
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_MAX_COUNT = 24
IMAGE_MAX_PIXELS = 20_000_000
IMAGE_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}
TAGS = {
    "p",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "s",
    "del",
    "span",
    "blockquote",
    "pre",
    "code",
    "ul",
    "ol",
    "li",
    "a",
    "hr",
    "img",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "th",
    "td",
    "sub",
    "sup",
    "div",
    "figure",
    "figcaption",
}
STYLES = {
    "color",
    "background-color",
    "font-family",
    "font-size",
    "font-weight",
    "font-style",
    "text-decoration",
    "text-align",
    "line-height",
}


def source_url(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or any(ord(c) < 32 for c in value)
        ):
            raise ValueError
    except ValueError:
        raise Problem("invalid_source", "来源链接只支持不含账号密码的 HTTP(S) 地址") from None
    return value


def image_data(raw: bytes) -> str:
    if not raw or len(raw) > IMAGE_MAX_BYTES:
        raise Problem("image_too_large", "每张图片最大 5 MiB")
    try:
        with Image.open(BytesIO(raw)) as picture:
            mime = IMAGE_TYPES.get(picture.format)
            if not mime or picture.width * picture.height > IMAGE_MAX_PIXELS:
                raise Problem("unsupported_image", "支持 PNG、JPEG、GIF、WebP，最多 2000 万像素")
            picture.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise Problem("invalid_image", "图片内容损坏或不是受支持的图片") from None
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def validate_image_url(value: str) -> str:
    match = re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/=]+)", value)
    if not match or len(match[2]) > (IMAGE_MAX_BYTES + 2) // 3 * 4:
        raise Problem("image_not_archived", "图片尚未归档，请重试、替换或删除未完成的图片")
    try:
        raw = base64.b64decode(match[2], validate=True)
    except (ValueError, binascii.Error):
        raise Problem("invalid_image", "图片编码无效") from None
    result = image_data(raw)
    if not result.startswith(f"data:image/{match[1]};"):
        raise Problem("invalid_image", "图片格式与内容不一致")
    return result


def attribute_filter(tag: str, attribute: str, value: str) -> str | None:
    if attribute == BLOCK_ATTRIBUTE:
        return value if re.fullmatch(UUID_PATTERN, value) else None
    if attribute in {"width", "height", "colspan", "rowspan", "start"}:
        return value if re.fullmatch("[0-9]{1,4}", value) and 0 < int(value) <= 4096 else None
    if attribute == "colwidth":
        return value if re.fullmatch(r"\d{1,4}(,\d{1,4}){0,30}", value) else None
    if attribute == "href":
        if internal_link(value):
            return value
        try:
            parsed = urlsplit(value)
            return value if parsed.scheme in {"http", "https", "mailto"} and not parsed.username else None
        except ValueError:
            return None
    if attribute == "src":
        return value if value.startswith("data:image/") else None
    return value


def fits_editor_size(value, size, *, soup=None):
    """Only canonical block attributes get transport headroom. Stored drafts pay for all bytes."""
    if size <= ARTICLE_MAX_BYTES:
        return True
    if size > EDITOR_MAX_BYTES or BLOCK_ATTRIBUTE not in value:
        return False
    if soup is None:
        soup = BeautifulSoup(value, "html.parser")
    ids = set()
    for node in soup.find_all(LEAVES | {"table"}, attrs={BLOCK_ATTRIBUTE: True}, limit=MAX_BLOCKS):
        key = node[BLOCK_ATTRIBUTE]
        if re.fullmatch(UUID_PATTERN, key):
            ids.add(key)
    return size - len(ids) * BLOCK_MARKER_BYTES <= ARTICLE_MAX_BYTES


def clean_html(value: str, *, strict_images: bool = True, keep_blocks: bool = False) -> str:
    size = len(value.encode())
    if size > EDITOR_MAX_BYTES or (size > ARTICLE_MAX_BYTES and BLOCK_ATTRIBUTE not in value):
        raise Problem("article_too_large", "含图片的文章最大 20 MiB，请拆分后保存", 413)
    # Inspect images before the sanitizer removes their unsupported sources.
    soup = BeautifulSoup(value, "html.parser")
    if not fits_editor_size(value, size, soup=soup):
        raise Problem("article_too_large", "含图片的文章最大 20 MiB，请拆分后保存", 413)
    pictures = soup.find_all("img")
    if len(pictures) > IMAGE_MAX_COUNT:
        raise Problem("too_many_images", "每篇文章最多 24 张图片")
    verified: dict[str, str] = {}
    for picture in pictures:
        src = str(picture.get("src", ""))
        try:
            if picture.has_attr("data-pending-source") or picture.has_attr("data-pending-id"):
                raise Problem("image_not_archived", "图片尚未归档，请先处理图片")
            if src not in verified:
                verified[src] = validate_image_url(src)
            picture["src"] = verified[src]
        except Problem:
            if strict_images:
                raise
            replacement = soup.new_tag("p")
            replacement.string = "[图片未归档：" + str(picture.get("alt") or "请重新粘贴或上传图片") + "]"
            picture.replace_with(replacement)
    return nh3.clean(
        str(soup),
        tags=TAGS,
        clean_content_tags={"script", "style", "iframe", "object", "svg", "math", "form"},
        attributes={
            "*": {"style", "data-kc-block"} if keep_blocks else {"style"},
            "a": {"href", "title"},
            "img": {"src", "alt", "title", "width", "height"},
            "td": {"colspan", "rowspan", "colwidth"},
            "th": {"colspan", "rowspan", "colwidth"},
            "ol": {"start"},
        },
        attribute_filter=attribute_filter,
        filter_style_properties=STYLES,
        url_schemes={"http", "https", "mailto", "data"},
        link_rel="noopener noreferrer",
    )


def pack_article(title: str, source: str, body: str) -> bytes:
    body = clean_html(body)
    if not BeautifulSoup(body, "html.parser").get_text(strip=True) and "<img " not in body:
        raise Problem("empty_article", "请填写文章正文或添加图片")
    source = source_url(source)
    result = (
        '<!doctype html><html><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title>"
        f'<meta name="kc-source" content="{html.escape(source, quote=True)}">'
        "</head><body><header><h1>"
        + html.escape(title)
        + "</h1>"
        + (f"<p>来源：{html.escape(source)}</p>" if source else "")
        + '</header><article data-kc-article="1">'
        + body
        + "</article></body></html>"
    )
    if len(result.encode()) > ARTICLE_MAX_BYTES:
        raise Problem("article_too_large", "含图片的文章最大 20 MiB", 413)
    return result.encode()


def unpack_article(raw: bytes, title: str, *, for_retrieval=False) -> dict:
    if len(raw) > ARTICLE_MAX_BYTES:
        raise Problem("article_too_large", "此原件过大，请下载后编辑", 413)
    soup = BeautifulSoup(decode(raw), "html.parser")
    article = soup.find("article", attrs={"data-kc-article": "1"})
    if for_retrieval:
        # Formatting can split a sensitive token across adjacent inline elements.
        check_secret((article or soup.body or soup).get_text())
    source = soup.find("meta", attrs={"name": "kc-source"}) if article else None
    stored_title = soup.title.get_text() if article and soup.title else title
    return {
        "title": stored_title,
        "source_url": source_url(str(source.get("content", ""))) if source else "",
        "body": clean_html(
            article.decode_contents() if article else str(soup.body or soup), strict_images=False
        ),
        "format": "html",
    }
