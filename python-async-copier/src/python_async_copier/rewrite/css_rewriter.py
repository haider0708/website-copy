from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from python_async_copier.downloader.path_mapper import PathMapper
from python_async_copier.rewrite.url_normalizer import absolute_url, is_skippable, normalize_url, same_domain

CSS_URL_RE = re.compile(r"url\(\s*([\"']?)([^\"')\s]+)\1\s*\)", re.IGNORECASE)
CSS_IMPORT_RE = re.compile(r"@import\s+([\"'])([^\"']+)\1", re.IGNORECASE)


@dataclass
class CssRewriteResult:
    css: str
    asset_urls: list[str] = field(default_factory=list)
    local_asset_paths: list[Path] = field(default_factory=list)


def _map_asset(raw: str, css_url: str, css_local_path: Path, mapper: PathMapper, download_external_assets: bool):
    if is_skippable(raw):
        return None
    absolute = normalize_url(absolute_url(raw, css_url))
    internal = same_domain(absolute, mapper.site_url)
    if not internal and not download_external_assets:
        return None
    local_path = mapper.local_path(absolute, as_cdn=not internal)
    return absolute, local_path, mapper.relative_from(css_local_path, local_path)


def rewrite_css(css: str, css_url: str, css_local_path: Path, mapper: PathMapper, *, download_external_assets: bool) -> CssRewriteResult:
    assets: dict[str, Path] = {}

    def replace_import(match: re.Match[str]) -> str:
        mapped = _map_asset(match.group(2), css_url, css_local_path, mapper, download_external_assets)
        if not mapped:
            return match.group(0)
        absolute, local_path, relative = mapped
        assets[absolute] = local_path
        return f'@import "{relative}"'

    def replace_url(match: re.Match[str]) -> str:
        mapped = _map_asset(match.group(2), css_url, css_local_path, mapper, download_external_assets)
        if not mapped:
            return match.group(0)
        absolute, local_path, relative = mapped
        assets[absolute] = local_path
        return f'url("{relative}")'

    rewritten = CSS_IMPORT_RE.sub(replace_import, css)
    rewritten = CSS_URL_RE.sub(replace_url, rewritten)
    return CssRewriteResult(css=rewritten, asset_urls=list(assets), local_asset_paths=list(assets.values()))
