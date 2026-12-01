"""Read local media declarations in project pages without running the page or its scripts."""
import ntpath
import re
from pathlib import Path
from urllib.parse import urljoin

from markdown_assets import EmbeddedMedia
from work_titles import display_titles
from tree_sitter import Language, Parser
import tree_sitter_javascript
import tinycss2


SCRIPT_LANGUAGE = Language(tree_sitter_javascript.language())
MEDIA_FIELDS = {"src", "file", "poster", "image", "thumbnail", "cover"}
SCRIPT_TYPES = {"", "module", "application/javascript", "text/javascript", "application/ecmascript", "text/ecmascript"}
WEB_NOISE = {"release", "runtime", "coverage", "out", "third_party", "third-party", "node_modules"}
WEB_FONT = "页面使用的字体"
FONT_FORMATS = {"woff2", "woff", "ttf", "otf", "eot", "ttc", "otc"}


def indexed_pages(raw, roots, eligible):
    """Associate a page with its nearest recognized source project."""
    if not roots:
        return
    for path, area in raw.execute("SELECT path,area FROM files WHERE extension IN ('html','htm')"):
        folder = ntpath.dirname(ntpath.normcase(path))
        while folder not in roots:
            parent = ntpath.dirname(folder)
            part = ntpath.basename(folder)
            if parent == folder or part.startswith(".") or part in WEB_NOISE:
                break
            folder = parent
        if folder in roots and eligible(path, area):
            yield folder, path


def catalog_declarations(text):
    """Only accept literal media fields in top-level object arrays."""
    if not any(field in text for field in MEDIA_FIELDS):
        return {"catalog": [], "titles": {}}
    tree = Parser(SCRIPT_LANGUAGE).parse(text.encode("utf8"))
    paths = set()
    titles = {}
    for statement in tree.root_node.named_children:
        if statement.type == "export_statement":
            statement = statement.child_by_field_name("declaration") or statement
        for entry in statement.named_children:
            if entry.type == "variable_declarator":
                value = entry.child_by_field_name("value")
            elif entry.type == "assignment_expression":
                value = entry.child_by_field_name("right")
            else:
                continue
            if not value or value.type != "array" or value.has_error:
                continue
            for record in value.named_children:
                if record.type != "object":
                    continue
                fields = {}
                for pair in record.named_children:
                    k, v = pair.child_by_field_name("key"), pair.child_by_field_name("value")
                    if pair.type == "comment":
                        continue
                    if not k or k.type not in {"property_identifier", "string"}:
                        fields.clear()
                        continue
                    if k.end_byte-k.start_byte > 64:
                        continue
                    name = k.text.decode("utf8").strip("\"'").lower()
                    fields.pop(name, None)
                    if v and v.type == "string" and v.end_byte-v.start_byte <= 4096:
                        literal = v.text[1:-1].decode("utf8").replace(r"\/", "/")
                        if "\\" not in literal:
                            fields[name] = literal
                    elif name in {"titles","title","name"} and v and v.type == "object":
                        localized = {}
                        for prop in v.named_children:
                            lang, label = prop.child_by_field_name("key"), prop.child_by_field_name("value")
                            if prop.type == "comment":
                                continue
                            if not lang or lang.type not in {"property_identifier","string"}:
                                localized.clear()
                                continue
                            locale = lang.text.decode("utf8").strip("\"'")
                            localized.pop(locale, None)
                            if label and label.type == "string" and label.end_byte-label.start_byte <= 642:
                                raw = label.text[1:-1].decode("utf8")
                                if "\\" not in raw:
                                    localized[locale] = raw
                        fields[name] = localized
                for field in MEDIA_FIELDS & fields.keys():
                    path = fields[field]
                    if isinstance(path,str) and path and not path.lower().startswith("data:"):
                        paths.add(path)
                        if labels := display_titles(fields):
                            titles.setdefault(path,set()).update(labels)
    return {"catalog": sorted(paths), "titles": {key:sorted(names) for key,names in titles.items()}}


def catalog_paths(text):
    return catalog_declarations(text)["catalog"]


def css_urls(tokens):
    for token in tokens:
        if token.type == "url":
            yield token.value
        elif token.type == "function":
            if token.lower_name == "url":
                args = [a for a in token.arguments if a.type not in {"comment", "whitespace"}]
                if len(args)==1 and args[0].type=="string":
                    yield args[0].value
            else:
                yield from css_urls(token.arguments)


def style_declarations(text, inline=False):
    result = {"graphics": [], "fonts": [], "styles": []}
    if "url" not in text.lower() and "@import" not in text.lower():
        return result
    parse = tinycss2.parse_blocks_contents if inline else tinycss2.parse_stylesheet
    pending = [(parse(text,skip_comments=True,skip_whitespace=True),False)]
    while pending:
        nodes, font_face = pending.pop()
        for node in nodes:
            if node.type == "declaration":
                dest = "fonts" if font_face and node.lower_name=="src" else "graphics"
                urls = css_urls(node.value)
            elif node.type == "at-rule" and node.lower_at_keyword=="import":
                first = next((t for t in node.prelude if t.type not in {"whitespace","comment"}),None)
                if first is None:
                    continue
                urls = [first.value] if first.type=="string" else css_urls([first])
                dest = "styles"
            elif node.type in {"qualified-rule","at-rule"} and node.content is not None:
                pending.append((tinycss2.parse_blocks_contents(node.content,skip_comments=True,skip_whitespace=True),
                                node.type=="at-rule" and node.lower_at_keyword=="font-face"))
                continue
            else:
                continue
            result[dest].extend(v for v in urls if len(v)<4096 and not v.lower().startswith("data:"))
    return result


class PageMedia(EmbeddedMedia):
    def __init__(self):
        super().__init__()
        self.base = None
        self.scripts = []
        self.inline_script = False
        self.inline_parts = []
        self.inline_media = []
        self.inline_titles = {}
        self.in_style = False
        self.style_parts = []
        self.css = {"graphics": [], "fonts": [], "styles": []}

    def add_style(self, text, inline=False):
        for key, values in style_declarations(text,inline).items():
            self.css[key].extend(values)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if not self.hidden:
            if tag in {"source","img"} and values.get("srcset"):
                # A comma inside a URL (including a data URL) belongs to that URL.
                # In a width/density descriptor the following comma separates candidates.
                i=0
                srcset=values["srcset"]
                while i<len(srcset):
                    if srcset[i].isspace() or srcset[i]==",":
                        i+=1
                        continue
                    start=i
                    while i<len(srcset) and not srcset[i].isspace():
                        i+=1
                    url=srcset[start:i]
                    if not url.endswith(","):
                        start=i
                        end=srcset.find(",",i)
                        i=len(srcset) if end<0 else end+1
                        descriptor=srcset[start:len(srcset) if end<0 else end].strip()
                        if descriptor and not re.fullmatch(r"(?:[1-9]\d*w|(?:\d+(?:\.\d+)?|\.\d+)x)",descriptor):
                            continue
                    self.items.append((url.rstrip(","),"页面中的备选图片",True))
            if values.get("style"):
                self.add_style(values["style"],True)
            if tag == "style" and (values.get("type") or "text/css").lower()=="text/css":
                self.in_style = True
            if tag=="link" and "stylesheet" in (values.get("rel") or "").lower().split() and values.get("href"):
                self.css["styles"].append(values["href"])
            if tag == "base" and self.base is None and "href" in values:
                self.base = values["href"] or ""
            if tag == "script" and (values.get("type") or "").lower().split(";")[0].strip() in SCRIPT_TYPES:
                if values.get("src"):
                    self.scripts.append(values["src"])
                else:
                    self.inline_script = True
        super().handle_starttag(tag, attrs)

    def handle_data(self, data):
        if self.inline_script:
            self.inline_parts.append(data)
        elif self.in_style:
            self.style_parts.append(data)

    def handle_endtag(self, tag):
        if tag=="style" and self.in_style:
            self.add_style("".join(self.style_parts))
            self.style_parts.clear()
            self.in_style=False
        if tag == "script" and self.inline_script:
            catalog = catalog_declarations("".join(self.inline_parts))
            self.inline_media.extend(catalog["catalog"])
            for path, names in catalog["titles"].items():
                self.inline_titles.setdefault(path,set()).update(names)
            self.inline_parts.clear()
            self.inline_script = False
        super().handle_endtag(tag)


def web_declarations(extension, text):
    if extension=="css":
        return style_declarations(text)
    if extension in {"js", "mjs"}:
        return catalog_declarations(text)
    page = PageMedia()
    try:
        page.feed(text)
        page.close()
    except (AssertionError, ValueError):
        return {}
    media = {url for url, _, _ in page.items if len(url)<4096 and not url.lower().startswith("data:")}
    return {"media": sorted(media), "base": page.base or "", "scripts": sorted(set(page.scripts)),
            "catalog": sorted(set(page.inline_media)), "titles": {k:sorted(v) for k,v in page.inline_titles.items()},
            **{k:sorted(set(v)) for k,v in page.css.items()}}


def asset_url(page, base, value):
    if not value or value.startswith(("#", "?", "\\\\", "//")):
        return ""
    if re.match(r"^[a-zA-Z]:[\\/]", value):
        return value
    try:
        return urljoin(urljoin(Path(page).as_uri(), base), value)
    except ValueError:
        return ""
