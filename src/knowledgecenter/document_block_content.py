"""Logical, editable blocks are independent of embedding chunks and raw file offsets."""

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from uuid import NAMESPACE_URL, uuid5

from bs4 import BeautifulSoup, Tag

from .common import Problem, digest

UUID_PATTERN = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
INTERNAL = re.compile(rf"/app/knowledge\?id=({UUID_PATTERN})(?:&block=({UUID_PATTERN})(&embed=1)?)?")
BLOCK_ATTRIBUTE = "data-kc-block"
MAX_BLOCKS = 10000
MAX_LINKS = 2000
MAX_EDIT = 4000
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
LEAVES = HEADINGS | {"p", "pre", "img", "hr"}
WRAPPERS = {"li", "blockquote", "td", "th", "div", "figcaption"}


def internal_link(href):
    if match := INTERNAL.fullmatch(href):
        return match[1], match[2], bool(match[3])
    return None


@dataclass
class Block:
    kind: str
    text: str
    editable: bool
    node: Tag | None = None
    line: int | None = None
    prefix: str = ""
    hint: str = ""
    id: str = ""
    links: list = field(default_factory=list)

    @property
    def signature(self):
        # Include destinations and media without duplicating images or raw content in PostgreSQL.
        if self.kind == "image" and self.node:
            return digest(str(self.node.get("src", "")))
        return digest(self.kind + "\n" + self.text + "\n" + repr(self.links))

    def exported(self, document_id, position):
        return {
            "document_id": document_id,
            "block_id": self.id,
            "position": position,
            "kind": self.kind,
            "text": self.text[:MAX_EDIT],
            "truncated": len(self.text) > MAX_EDIT,
            "text_hash": digest(self.text),
            "editable": self.editable,
        }


def wrap_inline_groups(root):
    """Give loose HTML runs a block, including a list item before its nested list.

    Editing clients put inline cell/list content in paragraphs. Use the same
    representation for the annotated response so its identities survive the
    first rich-editor round trip. The archived original remains untouched.
    """
    separators = LEAVES | WRAPPERS | {"ul", "ol", "figure", "table"}
    for parent in [root, *root.find_all(WRAPPERS | {"figure"})]:
        if not parent.contents:
            continue
        groups, inline = [], []
        for node in parent.contents:
            if node.name in separators:
                if inline:
                    groups.append(inline)
                    inline = []
            else:
                inline.append(node)
        if inline:
            groups.append(inline)
        for group in groups:
            if not any(isinstance(n, Tag) or n.strip() for n in group):
                continue
            whole = len(group) == len(parent.contents)
            paragraph = root.new_tag("p")
            if whole and parent.has_attr(BLOCK_ATTRIBUTE):
                paragraph[BLOCK_ATTRIBUTE] = parent.attrs.pop(BLOCK_ATTRIBUTE)
            group[0].wrap(paragraph)
            for child in group[1:]:
                paragraph.append(child)


def html_rows(root):
    wrap_inline_groups(root)
    for node in root.find_all(LEAVES | WRAPPERS | {"table"}):
        if node.name == "table":
            if node.find_parent("table"):
                continue
            # A whole-table reference includes row boundaries and remains read
            # only. Each link is indexed just once, by its actual cell.
            text = "\n".join(
                " | ".join(
                    cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"], recursive=False)
                )
                for row in node.find_all("tr")
            )
            yield Block("table", text, False, node=node, hint=node.attrs.pop(BLOCK_ATTRIBUTE, ""))
            continue
        if node.name in WRAPPERS and node.find(LEAVES | WRAPPERS | {"table"}):
            continue
        if node.name == "img" and node.find_parent(HEADINGS | {"p", "pre"}):
            continue
        hint = node.attrs.pop(BLOCK_ATTRIBUTE, "")
        if node.name in HEADINGS:
            kind = "heading"
        elif node.name == "img":
            kind = "image"
        elif node.name == "pre":
            kind = "code"
        elif node.name == "hr":
            kind = "divider"
        elif node.name in {"td", "th"} or node.find_parent(["td", "th"]):
            kind = "cell"
        elif node.name == "li" or node.find_parent("li"):
            kind = "list"
        else:
            kind = "paragraph"
        text = str(node.get("alt", "")) if kind == "image" else node.get_text()
        if kind != "image" and not text.strip() and (image := node.find("img")):
            text = str(image.get("alt", ""))
        editable = (
            kind in {"paragraph", "list", "heading"}
            and node.name != "div"
            and 0 < len(text) <= MAX_EDIT
            and bool(text.strip())
            and "\n" not in text
            and not node.find(["img", "a", "br", "code", "table", "hr"])
        )
        block = Block(kind, text, editable, node=node, hint=hint)
        for link in node.find_all("a", href=True):
            if target := internal_link(link["href"]):
                block.links.append(target)
        yield block


def without_code_spans(line):
    """Skip matching inline backtick runs without backtracking over long lines."""
    runs = list(re.finditer(r"\x60+", line))
    if not runs:
        return line
    nearest, pairs = {}, {}
    for i in range(len(runs) - 1, -1, -1):
        size = runs[i].end() - runs[i].start()
        if size in nearest:
            pairs[i] = nearest[size]
        nearest[size] = i
    pieces, start, i = [], 0, 0
    while i < len(runs):
        if i in pairs:
            pieces.append(line[start : runs[i].start()])
            i = pairs[i]
            start = runs[i].end()
        i += 1
    return " ".join([*pieces, line[start:]])


def text_rows(lines, markdown):
    fence = None
    for i, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        kind, prefix, text = "paragraph", "", line
        if markdown:
            if fence or re.match(r"^ {0,3}(\x60{3,}|~{3,})", line):
                if not fence:
                    fence = line.lstrip().split()[0]
                    fence = re.match(r"\x60+|~+", fence)[0]
                elif re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                    fence = None
                yield Block("code", text, False, line=i)
                continue
            if match := re.match(r"^( {0,3}#{1,6}\s+|[ \t]*(?:[-*+]|\d+[.)])\s+)", line):
                prefix = match[1]
                kind = "heading" if "#" in prefix else "list"
                text = line[len(prefix) :]
            elif "|" in line:
                kind = "table"
            elif line.startswith(("    ", "\t")):
                kind = "code"
        editable = bool(text.strip()) and len(text) <= MAX_EDIT and kind not in {"table", "code"}
        if INTERNAL.search(line):
            editable = False
        if markdown and re.search(r"[\[\]<>*\x60_~\\]|^[-=#>]", text):
            editable = False
        block = Block(kind, text, editable, line=i, prefix=prefix)
        if kind != "code" and "/app/knowledge?" in line:
            source = without_code_spans(line) if markdown else line
            for link in re.finditer(
                r"(?<![!\\])\[(?:[^\[\]\\]|\\.)*]\((/app/knowledge\?[^()\s]+)\)"
                if markdown
                else r"(?<!\S)(/app/knowledge\?[^\s)]+)",
                source,
            ):
                if target := internal_link(link[1]):
                    block.links.append(target)
        yield block


class Parsed:
    def __init__(self, body, format):
        self.format = format
        self.root = BeautifulSoup(body, "html.parser") if format == "html" else body.splitlines(keepends=True)
        rows = html_rows(self.root) if format == "html" else text_rows(self.root, format == "markdown")
        self.blocks = []
        self.aliases = {}
        links = 0
        for block in rows:
            links += len(block.links)
            if len(self.blocks) >= MAX_BLOCKS or links > MAX_LINKS:
                raise Problem("block_limit", "文档结构过大，请分篇后使用段落功能", 413)
            self.blocks.append(block)

    def render(self, annotate=True):
        if self.format != "html":
            return "".join(self.root)
        if annotate:
            for block in self.blocks:
                if block.id:
                    block.node[BLOCK_ATTRIBUTE] = block.id
        return self.root.decode_contents()

    def replace(self, block, text):
        if (
            not block.editable
            or not text.strip()
            or len(text) > MAX_EDIT
            or any(ord(c) < 32 or c in "\u0085\u2028\u2029" for c in text)
        ):
            raise Problem("unsupported_paragraph", "请选择单个可修改的文字段落，替换内容须为单行纯文本", 422)
        if self.format != "html" and INTERNAL.search(text):
            raise Problem("invalid_replacement", "段落修改不能插入新的站内链接", 422)
        if self.format == "markdown" and re.search(
            r"[\[\]<>*\x60_~\\|]|^(?: {4}| {0,3}(?:[-=#>+]|\d+[.)]\s))", text
        ):
            raise Problem("invalid_replacement", "Markdown 段落修改仅接受纯文字，不能插入新结构或链接", 422)
        if self.format != "html":
            line = self.root[block.line]
            self.root[block.line] = block.prefix + text + line[len(line.rstrip("\r\n")) :]
        else:
            # Keep marks and formatting on existing text. Insertions inherit the preceding
            # text run. Never interpret a model's replacement as markup or attributes.
            nodes = list(block.node.strings)
            owners = [i for i, item in enumerate(nodes) for _ in item]
            if "".join(nodes) != block.text or not owners:
                raise Problem("unsupported_paragraph", "当前排版请在编辑器核对", 422)
            result = [""] * len(nodes)
            for tag, a, b, c, d in SequenceMatcher(None, block.text, text).get_opcodes():
                if tag == "equal":
                    for pos in range(a, b):
                        result[owners[pos]] += block.text[pos]
                elif tag in ("insert", "replace"):
                    owner = owners[a] if tag == "replace" else owners[max(a - 1, 0)]
                    result[owner] += text[c:d]
            for node, value in zip(nodes, result, strict=True):
                node.replace_with(value)
        block.text = text

    def assign(self, doc_id, seed, previous=None, hints=None, *, edited=False):
        """Accept only identities from this document's immediately preceding publication."""
        before = (previous or {}).get("rows", [])
        signatures = [block.signature for block in self.blocks]
        used = set()
        known = {row[0]: row for row in before}
        tagged = bool(hints and len(hints) == len(self.blocks) and any(hints))
        if tagged:
            # Prefer the exact original if pasted HTML repeats its marker earlier.
            # Otherwise only the leading part of a split may retain the marker.
            indexes = {}
            for i, hint in enumerate(hints):
                if hint not in known:
                    continue
                if hint not in indexes or (
                    signatures[indexes[hint]] != known[hint][2] and signatures[i] == known[hint][2]
                ):
                    indexes[hint] = i
            for hint, index in indexes.items():
                self.blocks[index].id = hint
                used.add(hint)
        elif [row[2] for row in before] == signatures:
            for block, row in zip(self.blocks, before, strict=True):
                block.id = row[0]
                used.add(block.id)
        # An untagged block in a tagged edit is NEW, even when the editor
        # copied and then deleted a matching original. Do not resurrect links.
        left = Counter(row[2] for row in before)
        right = Counter(signatures)
        if not tagged:
            exact = {row[2]: row[0] for row in before if left[row[2]] == 1 and right[row[2]] == 1}
            for block, signature in zip(self.blocks, signatures, strict=True):
                candidate = exact.get(signature)
                if not block.id and candidate and candidate not in used:
                    block.id = candidate
                    used.add(candidate)
        if edited and not tagged:
            # Old clients / plaintext edits: only a single replacement between unchanged
            # neighbors can inherit an ID. Ambiguous regions get fresh identities.
            positions = {row[0]: i for i, row in enumerate(before)}
            anchors = [
                (-1, -1),
                *((i, positions[b.id]) for i, b in enumerate(self.blocks) if b.id),
                (len(self.blocks), len(before)),
            ]
            for (i, j), (x, y) in zip(anchors, anchors[1:]):
                if x - i == 2 and y - j == 2:
                    row, block = before[j + 1], self.blocks[i + 1]
                    if (
                        row[0] not in used
                        and row[1] == block.kind
                        and left[row[2]] == right[signatures[i + 1]] == 1
                    ):
                        block.id = row[0]
                        used.add(block.id)
        for i, block in enumerate(self.blocks):
            if not block.id:
                block.id = str(uuid5(NAMESPACE_URL, f"trovedeck:{doc_id}:{seed}:{i}"))
        rows = [
            [b.id, b.kind, sig, len(b.text) if b.editable else 0]
            for b, sig in zip(self.blocks, signatures, strict=True)
        ]
        # An old anchor can point to a merged paragraph only for an exact,
        # adjacent, verified concatenation. Never alias a deletion or fuzzy match.
        self.aliases = self._merges(before, used) if tagged and edited else {}
        for source, destination in (previous or {}).get("merged", {}).items():
            if len(self.aliases) >= MAX_BLOCKS:
                break
            destination = self.aliases.get(destination, destination)
            if destination in used and source not in used:
                self.aliases[source] = destination
        return {"schema": 2, "rows": rows, "merged": self.aliases}

    def _merges(self, before, used):
        positions = {row[0]: i for i, row in enumerate(before)}
        aliases = {}
        for block in self.blocks:
            start = positions.get(block.id)
            if start is None or not block.editable or block.kind != "paragraph":
                continue
            offset, removed = 0, []
            for i in range(start, len(before)):
                row = before[i]
                if len(row) < 4 or not row[3] or row[1] != block.kind or (i > start and row[0] in used):
                    break
                end = offset + row[3]
                if (
                    end > len(block.text)
                    or Block(block.kind, block.text[offset:end], True).signature != row[2]
                ):
                    break
                if i > start:
                    removed.append(row[0])
                offset = end
                if offset == len(block.text):
                    aliases.update(dict.fromkeys(removed, block.id))
                    break
        return aliases
