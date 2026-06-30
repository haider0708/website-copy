from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx

from python_async_copier.config import CrawlerConfig
from python_async_copier.downloader.path_mapper import PathMapper
from python_async_copier.rewrite.css_rewriter import rewrite_css
from python_async_copier.rewrite.url_normalizer import normalize_url, same_domain


@dataclass
class AssetDownloadReport:
    downloaded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


class AssetDownloader:
    def __init__(
        self,
        config: CrawlerConfig,
        mapper: PathMapper,
        client: httpx.AsyncClient,
        *,
        already_downloaded: set[str] | None = None,
    ):
        self.config = config
        self.mapper = mapper
        self.client = client
        self._seen: set[str] = set(already_downloaded or set())
        self._semaphore = asyncio.Semaphore(config.asset_concurrency)

    def _allowed(self, url: str) -> bool:
        ext = Path(urlparse(url).path).suffix.lower()
        return not ext or ext in self.config.allowed_extensions

    async def download_many(self, urls: list[str] | set[str]) -> AssetDownloadReport:
        report = AssetDownloadReport()
        pending = [normalize_url(url) for url in urls if url]
        while pending:
            batch = []
            for url in pending:
                if url not in self._seen:
                    self._seen.add(url)
                    batch.append(url)
            pending = []
            results = await asyncio.gather(*(self._download_one(url, report) for url in batch))
            for discovered in results:
                pending.extend(discovered)
        return report

    async def _download_one(self, url: str, report: AssetDownloadReport) -> list[str]:
        if not self._allowed(url):
            report.skipped.append(url)
            return []
        internal = same_domain(url, self.mapper.site_url)
        if not internal and not self.config.download_external_assets:
            report.skipped.append(url)
            return []
        local_path = self.mapper.local_path(url, as_cdn=not internal)
        async with self._semaphore:
            try:
                response = await self.client.get(url)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                report.failed[url] = str(exc)
                return []

        local_path.parent.mkdir(parents=True, exist_ok=True)
        content_type = response.headers.get("content-type", "").lower()
        if "text/css" in content_type or local_path.suffix.lower() == ".css":
            text = response.text
            rewritten = rewrite_css(text, url, local_path, self.mapper, download_external_assets=self.config.download_external_assets)
            local_path.write_text(rewritten.css, encoding="utf-8")
            report.downloaded.append(url)
            return rewritten.asset_urls
        local_path.write_bytes(response.content)
        report.downloaded.append(url)
        return []
