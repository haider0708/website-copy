from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from python_async_copier.rewrite.url_normalizer import domain_of

SAFE_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
HTML_EXTENSIONS = {".html", ".htm", ".php", ".asp", ".aspx", ".jsp", ".shtml"}


def sanitize(component: str) -> str:
    cleaned = SAFE_RE.sub("_", component)
    if len(cleaned) <= 200:
        return cleaned
    stem, ext = os.path.splitext(cleaned)
    return f"{stem[: 200 - len(ext)]}{ext}"


def query_hash(query: str) -> str:
    query = query[1:] if query.startswith("?") else query
    return hashlib.md5(query.encode("utf-8")).hexdigest()[:8]


class PathMapper:
    def __init__(self, output_directory: str | Path, site_url: str):
        self.output_directory = Path(output_directory).resolve()
        self.site_url = site_url
        self.domain = domain_of(site_url)
        self.site_root = self.output_directory / self.domain

    def local_path(self, url: str, *, as_cdn: bool = False) -> Path:
        parsed = urlparse(url)
        root = self.site_root / "_cdn" / sanitize(parsed.hostname.lower()) if as_cdn and parsed.hostname else self.site_root
        path = unquote(parsed.path).lstrip("/")
        if not path or path.endswith("/"):
            path = f"{path}index.html"
        if not as_cdn and not Path(path).suffix:
            path = f"{path}.html"
        if parsed.query:
            ext = Path(path).suffix
            stem = path[: -len(ext)] if ext else path
            path = f"{stem}_{query_hash(parsed.query)}{ext}"
        return root.joinpath(*(sanitize(part) for part in Path(path).parts))

    def relative_from(self, from_file: Path, to_file: Path) -> str:
        return os.path.relpath(to_file, from_file.parent).replace("\\", "/")

    def is_html_like(self, url: str) -> bool:
        parsed = urlparse(url)
        ext = Path(parsed.path).suffix.lower()
        return not ext or ext in HTML_EXTENSIONS or parsed.path.endswith("/")
