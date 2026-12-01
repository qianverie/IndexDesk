"""Extract references from Markdown without rendering the document or fetching URLs."""
from html.parser import HTMLParser

from markdown_it import MarkdownIt


class LocalDocumentParser(MarkdownIt):
    def normalizeLink(self, url):
        if len(url) > 2 and url[1:3] == ":\\":
            return url
        return super().normalizeLink(url)

    def validateLink(self, url):
        # The caller resolves local file URLs and discards remote targets.
        return url.lower().startswith("file:") or super().validateLink(url)


class EmbeddedMedia(HTMLParser):
    ignored = {"code", "pre", "script", "style", "template", "textarea"}

    def __init__(self):
        super().__init__()
        self.hidden = []
        self.items = []

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.hidden.append(tag)
        if self.hidden or tag not in {"img", "audio", "video", "source"}:
            return
        values = dict(attrs)
        if values.get("src"):
            self.items.append((values["src"], "文档中嵌入的媒体", True))
        if tag == "video" and values.get("poster"):
            self.items.append((values["poster"], "文档中的视频封面", True))

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()


def document_references(text):
    if "]" not in text and "<" not in text:
        return
    media = EmbeddedMedia()
    for block in LocalDocumentParser("commonmark").parse(text):
        for token in block.children if block.type == "inline" else (block,):
            if token.type in {"html_block", "html_inline"}:
                try:
                    media.feed(token.content)
                except AssertionError:
                    # HTMLParser can reject malformed marked sections in otherwise valid Markdown.
                    media = EmbeddedMedia()
                    continue
                yield from media.items
                media.items.clear()
            elif not media.hidden and token.type == "image":
                yield token.attrGet("src"), "文档中引用的图片", True
            elif not media.hidden and token.type == "link_open":
                yield token.attrGet("href"), "文档中的本地链接", True
