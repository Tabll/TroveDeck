"""Versioned structural units. Locators describe the extracted source, never a rendered DOM offset."""

import re

from .common import Problem

PARSER_VERSION = "kc-parse-2"
CHUNK_VERSION = "kc-structure-2"
LEGACY_CHUNK_VERSION = "kc-structure-1"


def section(stack, level, title):
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, " ".join(title.split())[:80]))


def locator(stack, kind, **position):
    return {
        "kind": kind,
        **position,
        **({"heading_path": [heading for _, heading in stack]} if stack else {}),
    }


def table_rows(rows, stack, table, *, first_header=True):
    header = ""
    for number, cells in enumerate(rows, 1):
        if number > 100000:
            raise Problem("too_many_rows", "表格超过 100000 行")
        line = " | ".join(cells)
        if not line.strip(" |"):
            continue
        if number == 1 and first_header:
            header = line
        yield (
            (header + "\n" if number > 1 and header else "") + line,
            locator(stack, "table", table=table, row=number, **({"header_row": 1} if header else {})),
        )


def html_blocks(source):
    from bs4 import BeautifulSoup, Comment, NavigableString

    soup = BeautifulSoup(source, "html.parser")
    for tag in soup(
        ["head", "title", "script", "style", "nav", "iframe", "object", "form", "template", "noscript", "svg"]
    ):
        tag.decompose()
    root = soup.find("article", attrs={"data-kc-article": "1"}) or soup.body or soup
    for br in root.find_all("br"):
        br.replace_with("\n")

    def flat(node):
        # Preserve adjacent inline nodes, including CJK. Do not insert whitespace around bold or links.
        return re.sub(r"[ \t\r\f]+", " ", node.get_text()).strip()

    stack = []
    paragraph = table = 0
    containers = {
        "address",
        "article",
        "aside",
        "blockquote",
        "dd",
        "div",
        "dl",
        "dt",
        "figure",
        "figcaption",
        "footer",
        "header",
        "hr",
        "li",
        "main",
        "ol",
        "p",
        "section",
        "ul",
    }
    headings = {"h1", "h2", "h3", "h4", "h5", "h6"}

    def visit(node, depth=0, kind="paragraph"):
        nonlocal paragraph, table
        if depth > 128:
            raise Problem("invalid_document", "HTML 嵌套层级超过限制")
        if node.name in headings:
            value = flat(node)
            if value:
                section(stack, int(node.name[1]), value)
                yield value, locator(stack, "heading", heading_level=int(node.name[1]))
            return
        if node.name == "pre":
            yield node.get_text(), locator(stack, "code")
            return
        if node.name == "table":
            table += 1
            caption = node.find("caption")
            if caption:
                yield flat(caption), locator(stack, "caption", table=table)
            rows = node.find_all("tr")
            # Never expand untrusted colspan or rowspan attributes to make a rectangular grid.
            cells = ([flat(cell) for cell in row.find_all(["th", "td"], recursive=False)] for row in rows)
            header = bool(rows and (rows[0].find("th") or rows[0].find_parent("thead")))
            yield from table_rows(cells, stack, table, first_header=header)
            return
        if node.name in {"li", "blockquote", "figcaption"}:
            kind = {"li": "list", "blockquote": "quote", "figcaption": "caption"}[node.name]
        pieces = []

        def flush():
            nonlocal paragraph
            value = re.sub(r"[ \t\r\f]+", " ", "".join(pieces)).strip()
            pieces.clear()
            if value:
                paragraph += 1
                yield value, locator(stack, kind, paragraph=paragraph)

        # Inline wrappers may themselves contain paragraphs. Traverse them without splitting text.
        def inline(parent, level):
            if level > 128:
                raise Problem("invalid_document", "HTML 嵌套层级超过限制")
            for child in parent.children:
                if isinstance(child, Comment):
                    continue
                if isinstance(child, NavigableString):
                    pieces.append(str(child))
                elif child.name in containers or child.name in headings or child.name in {"pre", "table"}:
                    yield from flush()
                    yield from visit(child, level + 1, kind)
                elif child.name == "img":
                    alt = str(child.get("alt", "")).strip()
                    if alt:
                        yield from flush()
                        yield alt, locator(stack, "image_alt")
                else:
                    yield from inline(child, level + 1)

        yield from inline(node, depth)
        yield from flush()

    yield from visit(root)


ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+|$)(.*)")
FENCE = re.compile(r"^ {0,3}([`]{3,}|~{3,})(.*)")
LIST = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s+")
TABLE_RULE = re.compile(r"^:?-{3,}:?$")


def markdown_blocks(source):
    lines = source.splitlines()
    stack = []
    i = table = 0

    def block(kind, start, stop, **extra):
        return "\n".join(lines[start:stop]), locator(
            stack, kind, line_start=start + 1, line_end=stop, **extra
        )

    def is_table(start):
        if start + 1 >= len(lines) or "|" not in lines[start] or "|" not in lines[start + 1]:
            return False
        cells = lines[start + 1].strip().strip("|").split("|")
        return all(TABLE_RULE.fullmatch(cell.strip()) for cell in cells)

    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        start = i
        if fence := FENCE.match(line):
            mark, info = fence.groups()
            language = info.strip().split(maxsplit=1)[0][:48] if info.strip() else ""
            i += 1
            while i < len(lines):
                closing = lines[i].strip()
                i += 1
                if len(closing) >= len(mark) and not closing.strip(mark[0]):
                    break
            yield block("code", start, i, language=language)
        elif heading := ATX.match(line):
            level = len(heading.group(1))
            section(stack, level, heading.group(2).rstrip("# ").strip() or heading.group(1))
            i += 1
            yield block("heading", start, i, heading_level=level)
        elif i + 1 < len(lines) and re.fullmatch(r" {0,3}(?:=+|-+)\s*", lines[i + 1]):
            level = 1 if "=" in lines[i + 1] else 2
            section(stack, level, line)
            i += 2
            yield block("heading", start, i, heading_level=level)
        elif is_table(i):
            table += 1
            yield block("table", i, i + 1, table=table, row=1, header_row=1)
            i += 2
            while (
                i < len(lines) and "|" in lines[i] and not FENCE.match(lines[i]) and not ATX.match(lines[i])
            ):
                yield (
                    line + "\n" + lines[i],
                    locator(
                        stack,
                        "table",
                        table=table,
                        row=i - start,
                        header_line=start + 1,
                        line_start=i + 1,
                        line_end=i + 1,
                    ),
                )
                i += 1
        else:
            kind = "list" if LIST.match(line) else "quote" if line.lstrip().startswith(">") else "paragraph"
            i += 1
            while i < len(lines) and lines[i].strip():
                other = lines[i]
                if ATX.match(other) or FENCE.match(other) or LIST.match(other) or is_table(i):
                    break
                if other.lstrip().startswith(">") != (kind == "quote"):
                    break
                i += 1
            yield block(kind, start, i)


def docx_blocks(doc):
    from docx.table import Table

    stack = []
    paragraph = table = 0
    for item in doc.iter_inner_content():
        if isinstance(item, Table):
            table += 1
            rows = ([cell.text for cell in row.cells] for row in item.rows)
            yield from table_rows(rows, stack, table)
            continue
        paragraph += 1
        if not item.text.strip():
            continue
        heading = re.fullmatch(r"Heading ([1-6])", item.style.name if item.style else "")
        if heading:
            section(stack, int(heading.group(1)), item.text)
        yield item.text, locator(stack, "heading" if heading else "paragraph", paragraph=paragraph)


def pieces(value, location):
    """Bound pieces while avoiding a redundant final window. Offsets are in the normalized unit."""
    start = line = 0
    while start < len(value):
        end = min(len(value), start + 640)
        if end < len(value):
            boundary = max(value.rfind(mark, start + 480, end) for mark in ("\n", "。", "！", "？", ". "))
            if boundary >= 0:
                end = boundary + 1
        piece = value[start:end]
        left, right = start, end
        if location.get("kind") != "code":
            left += len(piece) - len(piece.lstrip())
            right -= len(piece) - len(piece.rstrip())
        if piece.strip():
            loc = {**location, "character_start": left, "character_end": right}
            if "line_start" in location and "header_line" not in location:
                loc["line_start"] = location["line_start"] + line + value.count("\n", start, left)
                loc["line_end"] = loc["line_start"] + value.count("\n", left, right)
            yield {"text": value[left:right], "location": loc}
        if end >= len(value):
            break
        following = end - 80
        line += value.count("\n", start, following)
        start = following
