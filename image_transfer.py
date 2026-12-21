"""Normalize image references advertised by browsers and desktop clipboards."""

from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


class ImageSources(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sources = []

    def handle_starttag(self, tag, attributes):
        if tag.lower() == "img":
            values = dict(attributes)
            self.sources.extend(values[key] for key in ("src", "data-src", "data-original") if values.get(key))


def image_reference(request):
    if not isinstance(request, dict):
        raise ValueError("图片来源无效")
    candidates = []
    for key in ("sourcePath", "dataUrl", "imageUrl"):
        if isinstance(request.get(key), str) and request[key].strip():
            candidates.append(request[key])
    html = request.get("html", "")
    if isinstance(html, str) and html:
        parser = ImageSources()
        parser.feed(html[:2 * 1024 * 1024])
        candidates.extend(parser.sources)
    download = request.get("downloadUrl", "")
    if isinstance(download, str) and download:
        pieces = download.split(":", 2)
        if len(pieces) == 3 and pieces[0].lower().startswith("image/"):
            candidates.append(pieces[2])
        if "\n" in download:
            candidates.extend(line.strip() for line in download.splitlines()[1:] if line.strip())
    for key in ("uriList", "text"):
        value = request.get(key, "")
        if isinstance(value, str):
            candidates.extend(line.strip() for line in value.splitlines() if line.strip() and not line.startswith("#"))
            candidates.extend(re.findall(r"!\[[^\]]*\]\(([^\n]+?)\)", value))
    internal = False
    for candidate in candidates:
        candidate = candidate.strip().strip('<>"')
        if Path(candidate).is_absolute():
            return {"sourcePath": candidate}
        url = urlsplit(candidate)
        if url.scheme.lower() == "file":
            if url.hostname not in (None, "", "localhost"):
                continue
            path = unquote(url.path)
            if re.match(r"^/[A-Za-z]:/", path):
                path = path[1:]
            return {"sourcePath": str(Path(path))}
        if url.scheme.lower() == "data" and candidate.lower().startswith("data:image/"):
            return {"dataUrl": candidate}
        if url.scheme.lower() in ("http", "https") and url.hostname and not url.username and not url.password:
            return {"imageUrl": candidate}
        internal |= url.scheme.lower() in ("blob", "app", "vscode-file", "codex")
    if internal:
        raise ValueError("来源只提供内部图片地址，请在来源中选择“复制图片”后右键粘贴，或先保存图片再拖入")
    raise ValueError("剪贴板或拖入内容中没有可读取的图片，请先复制图片")


def mime_reference(mime):
    request = {"html": mime.html() if mime.hasHtml() else "",
               "text": mime.text() if mime.hasText() else "",
               "uriList": "\n".join(url.toString() for url in mime.urls())}
    for kind in mime.formats():
        if kind.lower() in ("downloadurl", "application/x-chromium-downloadurl"):
            request["downloadUrl"] = bytes(mime.data(kind)).decode("utf-8", "replace").rstrip("\x00")
        elif 'value="FileNameW"' in kind:
            request["sourcePath"] = bytes(mime.data(kind)).decode("utf-16-le", "replace").split("\x00", 1)[0]
    return image_reference(request)
