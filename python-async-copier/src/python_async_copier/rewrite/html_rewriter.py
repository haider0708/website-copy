from __future__ import annotations

from dataclasses import dataclass, field

from selectolax.parser import HTMLParser, Node

from python_async_copier.downloader.path_mapper import PathMapper
from python_async_copier.rewrite.url_normalizer import absolute_url, is_skippable, normalize_url, same_domain


RESOURCE_ATTRS = [
    ("img[src]", "src"),
    ("script[src]", "src"),
    ("link[href]", "href"),
    ("source[src]", "src"),
    ("video[src]", "src"),
    ("video[poster]", "poster"),
    ("audio[src]", "src"),
    ("object[data]", "data"),
    ("embed[src]", "src"),
    ("input[src]", "src"),
    ("iframe[src]", "src"),
]
META_MEDIA = {"og:image", "og:image:url", "og:image:secure_url", "twitter:image", "og:video", "og:audio", "msapplication-tileimage"}


@dataclass
class HtmlRewriteResult:
    html: str
    discovered_internal_urls: list[str] = field(default_factory=list)
    asset_urls: list[str] = field(default_factory=list)


def _set_attr(node: Node, attr: str, value: str) -> None:
    node.attrs[attr] = value


def _map_asset(raw: str, page_url: str, page_local_path, mapper: PathMapper, download_external_assets: bool):
    if is_skippable(raw):
        return None
    absolute = normalize_url(absolute_url(raw, page_url))
    internal = same_domain(absolute, mapper.site_url)
    if not internal and not download_external_assets:
        return None
    local_path = mapper.local_path(absolute, as_cdn=not internal)
    return absolute, mapper.relative_from(page_local_path, local_path)


def _map_internal_page(raw: str, page_url: str, page_local_path, mapper: PathMapper):
    if is_skippable(raw):
        return None
    absolute = normalize_url(absolute_url(raw, page_url))
    if not same_domain(absolute, mapper.site_url):
        return None
    local_path = mapper.local_path(absolute)
    return absolute, mapper.relative_from(page_local_path, local_path)


def rewrite_html(html: str, page_url: str, mapper: PathMapper, *, download_external_assets: bool) -> HtmlRewriteResult:
    tree = HTMLParser(html)
    page_local_path = mapper.local_path(page_url)
    discovered: dict[str, None] = {}
    assets: dict[str, None] = {}

    for base in tree.css("base"):
        base.decompose()

    for selector, attr in RESOURCE_ATTRS:
        for node in tree.css(selector):
            raw = node.attributes.get(attr)
            if not raw:
                continue
            if selector == "link[href]":
                rel = node.attributes.get("rel", "").lower()
                if rel in {"canonical", "alternate", "next", "prev"}:
                    mapped_page = _map_internal_page(raw, page_url, page_local_path, mapper)
                    if mapped_page:
                        absolute, relative = mapped_page
                        discovered[absolute] = None
                        _set_attr(node, attr, relative)
                    continue
            mapped = _map_asset(raw, page_url, page_local_path, mapper, download_external_assets)
            if mapped:
                absolute, relative = mapped
                assets[absolute] = None
                _set_attr(node, attr, relative)

    for selector, attr in (("a[href]", "href"), ("form[action]", "action"), ("area[href]", "href")):
        for node in tree.css(selector):
            raw = node.attributes.get(attr)
            mapped_page = _map_internal_page(raw, page_url, page_local_path, mapper) if raw else None
            if mapped_page:
                absolute, relative = mapped_page
                discovered[absolute] = None
                _set_attr(node, attr, relative)

    for node in tree.css("[srcset]"):
        parts = []
        for item in node.attributes.get("srcset", "").split(","):
            tokens = item.strip().split()
            if not tokens:
                continue
            mapped = _map_asset(tokens[0], page_url, page_local_path, mapper, download_external_assets)
            if mapped:
                absolute, relative = mapped
                assets[absolute] = None
                tokens[0] = relative
            parts.append(" ".join(tokens))
        _set_attr(node, "srcset", ", ".join(parts))

    for node in tree.css("meta[property], meta[name]"):
        key = (node.attributes.get("property") or node.attributes.get("name") or "").lower()
        raw = node.attributes.get("content")
        if key in META_MEDIA and raw:
            mapped = _map_asset(raw, page_url, page_local_path, mapper, download_external_assets)
            if mapped:
                absolute, relative = mapped
                assets[absolute] = None
                _set_attr(node, "content", relative)

    return HtmlRewriteResult(html=tree.html, discovered_internal_urls=list(discovered), asset_urls=list(assets))
