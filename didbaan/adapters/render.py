"""The core writes a small HTML dialect (b, i, u, code, pre, blockquote). Each platform gets it in what it understands."""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

MD_SPECIALS = re.compile(r"([\\`*_\[\]])")


class _Walk(HTMLParser):
    def __init__(self, mode):
        super().__init__(convert_charrefs=True)
        self.mode, self.out, self.pre, self.code = mode, [], 0, 0

    def handle_starttag(self, tag, attrs):
        o = self.out
        if self.mode == "markdown":
            if tag in ("b", "strong"):
                o.append("*")
            elif tag in ("i", "em"):
                o.append("_")
            elif tag == "code" and not self.pre:
                o.append("`")
                self.code += 1
            elif tag == "pre":
                o.append("```\n")
                self.pre += 1
            elif tag == "blockquote":
                o.append("")
        elif self.mode == "plain" and tag == "pre":
            self.pre += 1

    def handle_endtag(self, tag):
        o = self.out
        if self.mode == "markdown":
            if tag in ("b", "strong"):
                o.append("*")
            elif tag in ("i", "em"):
                o.append("_")
            elif tag == "code" and not self.pre:
                o.append("`")
                self.code = max(0, self.code - 1)
            elif tag == "pre":
                o.append("\n```")
                self.pre = max(0, self.pre - 1)
        elif self.mode == "plain" and tag == "pre":
            self.pre = max(0, self.pre - 1)

    def handle_data(self, data):
        if self.mode == "markdown" and not self.pre and not self.code:
            data = MD_SPECIALS.sub(r"\\\1", data)
        self.out.append(data)


def convert(text: str, markup: str) -> str:
    """The core's HTML as Telegram HTML (unchanged), Markdown or plain text."""
    if markup == "html":
        return text
    w = _Walk(markup)
    w.feed(text)
    w.close()
    return "".join(w.out)


def plain(text: str) -> str:
    return convert(text, "plain")


def clip(text: str, limit: int) -> str:
    """Shortens at a line break so a tag is not cut in half. Only used when a message is over the platform's limit."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 2]
    nl = cut.rfind("\n")
    return (cut[:nl] if nl > limit // 2 else cut).rstrip() + "\n…"


def escape(text: str) -> str:
    return html.escape(text, quote=False)
