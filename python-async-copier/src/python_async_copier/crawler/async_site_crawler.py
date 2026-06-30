from __future__ import annotations

import asyncio
import random
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse, urlunparse

import httpx

from python_async_copier.config import CrawlerConfig
from python_async_copier.crawler.browser_pool import BrowserPool
from python_async_copier.crawler.robots import load_robots_gate
from python_async_copier.downloader.asset_downloader import AssetDownloader, AssetDownloadReport
from python_async_copier.downloader.path_mapper import PathMapper
from python_async_copier.rendering_detector import RenderingReport, detect_rendering
from python_async_copier.reports.reporter import write_json
from python_async_copier.rewrite.html_rewriter import rewrite_html
from python_async_copier.rewrite.url_normalizer import normalize_url, same_domain
from python_async_copier.storage.crawl_state import CrawlState, CrawlStateStore, PendingUrl

RenderingType = Literal["ssr", "csr", "hybrid"]


@dataclass
class CrawlResult:
    site_url: str
    domain: str
    output_directory: Path
    rendering_type: str
    pages_saved: int = 0
    assets_downloaded: int = 0
    failed_pages: dict[str, str] = field(default_factory=dict)
    failed_assets: dict[str, str] = field(default_factory=dict)
    skipped_pages: dict[str, str] = field(default_factory=dict)
    resumed: bool = False
    pages_skipped_by_resume: int = 0
    assets_skipped_by_resume: int = 0
    duration_seconds: float = 0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["output_directory"] = str(self.output_directory)
        return data


def _root_url(site_url: str) -> str:
    parsed = urlparse(site_url if site_url.startswith(("http://", "https://")) else f"https://{site_url}")
    path = parsed.path or "/"
    return normalize_url(urlunparse((parsed.scheme, parsed.netloc, path, "", parsed.query, "")))


def _content_type_is_html(response: httpx.Response) -> bool:
    content_type = response.headers.get("content-type", "").lower()
    return "text/html" in content_type or "application/xhtml" in content_type or not content_type


async def _sleep_between_requests(config: CrawlerConfig) -> None:
    if config.delay_max_seconds <= 0:
        return
    delay = random.uniform(config.delay_min_seconds, config.delay_max_seconds)
    if delay > 0:
        await asyncio.sleep(delay)


async def _fetch(client: httpx.AsyncClient, url: str, config: CrawlerConfig) -> httpx.Response:
    last_error: Exception | None = None
    for attempt in range(config.retries + 1):
        try:
            response = await client.get(url)
            if response.status_code >= 500 and attempt < config.retries:
                await asyncio.sleep(0.25 * (attempt + 1))
                continue
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt < config.retries:
                await asyncio.sleep(0.25 * (attempt + 1))
    assert last_error is not None
    raise last_error


async def crawl_site(
    config: CrawlerConfig,
    site_url: str,
    *,
    force_rendering: RenderingType | None = None,
    resume: bool = False,
) -> CrawlResult:
    started = time.monotonic()
    site = _root_url(site_url)
    mapper = PathMapper(config.output_directory, site)
    report_dir = mapper.site_root / "_reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    state_store = CrawlStateStore(mapper.site_root)
    loaded_state = state_store.load() if resume else CrawlState()

    rendering_report: RenderingReport | None = None
    rendering_type = force_rendering
    headers = {"user-agent": config.user_agent}
    timeout = httpx.Timeout(config.timeout_seconds)
    async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=True) as client:
        if rendering_type is None:
            rendering_report = await detect_rendering(site, config.timeout_seconds)
            rendering_type = rendering_report.rendering_type  # type: ignore[assignment]
            write_json(report_dir / "rendering.json", rendering_report)
        else:
            write_json(
                report_dir / "rendering.json",
                {
                    "url": site,
                    "domain": mapper.domain,
                    "rendering_type": rendering_type,
                    "forced": True,
                },
            )

        robots = await load_robots_gate(config, site, client)
        result = CrawlResult(
            site_url=site,
            domain=mapper.domain,
            output_directory=mapper.site_root,
            rendering_type=rendering_type,
            failed_pages=dict(loaded_state.failed_urls) if resume else {},
            failed_assets=dict(loaded_state.failed_assets) if resume else {},
            resumed=resume,
            pages_skipped_by_resume=len(loaded_state.visited) if resume else 0,
            assets_skipped_by_resume=len(loaded_state.downloaded_assets) if resume else 0,
        )
        queue: asyncio.Queue[tuple[str, int] | None] = asyncio.Queue()
        visited_pages: set[str] = set(loaded_state.visited)
        pending_pages: dict[str, int] = {
            normalize_url(item.url): item.depth
            for item in loaded_state.pending
            if normalize_url(item.url) not in visited_pages
        }
        seen_pages: set[str] = set(visited_pages) | set(pending_pages)
        asset_urls: set[str] = set(loaded_state.asset_urls)
        downloaded_assets: set[str] = set(loaded_state.downloaded_assets)
        browser_pool: BrowserPool | None = None
        counter_lock = asyncio.Lock()

        def snapshot_state() -> CrawlState:
            return CrawlState(
                visited=sorted(visited_pages),
                pending=[PendingUrl(url=url, depth=depth) for url, depth in sorted(pending_pages.items())],
                asset_urls=sorted(asset_urls),
                downloaded_assets=sorted(downloaded_assets),
                failed_urls=dict(result.failed_pages),
                failed_assets=dict(result.failed_assets),
            )

        async def save_state() -> None:
            state_store.save(snapshot_state())

        if resume and pending_pages:
            for pending_url, pending_depth in pending_pages.items():
                await queue.put((pending_url, pending_depth))
        elif site not in visited_pages:
            pending_pages[site] = 0
            seen_pages.add(site)
            await queue.put((site, 0))
        else:
            await save_state()

        if rendering_type in {"csr", "hybrid"}:
            browser_pool = BrowserPool(config.browser_concurrency, config.timeout_seconds)

        async def enqueue_page(url: str, depth: int) -> None:
            clean = normalize_url(url)
            if clean in seen_pages:
                return
            if len(seen_pages) >= config.max_pages:
                return
            if depth > config.max_depth:
                return
            if not same_domain(clean, site):
                return
            if not mapper.is_html_like(clean):
                return
            seen_pages.add(clean)
            pending_pages[clean] = depth
            await queue.put((clean, depth))

        async def render_or_fetch_html(url: str) -> str:
            if browser_pool is not None:
                try:
                    return await browser_pool.render_html(url)
                except Exception:
                    pass
            response = await _fetch(client, url, config)
            if not _content_type_is_html(response):
                raise ValueError(f"non-html content-type: {response.headers.get('content-type', '')}")
            return response.text

        async def worker() -> None:
            while True:
                item = await queue.get()
                if item is None:
                    queue.task_done()
                    return
                url, depth = item
                try:
                    if not robots.is_allowed(url):
                        result.skipped_pages[url] = "robots.txt"
                        pending_pages.pop(url, None)
                        await save_state()
                        continue
                    await _sleep_between_requests(config)
                    html = await render_or_fetch_html(url)
                    rewrite = rewrite_html(html, url, mapper, download_external_assets=config.download_external_assets)
                    local_path = mapper.local_path(url)
                    local_path.parent.mkdir(parents=True, exist_ok=True)
                    local_path.write_text(rewrite.html, encoding="utf-8")
                    async with counter_lock:
                        visited_pages.add(url)
                        pending_pages.pop(url, None)
                        result.failed_pages.pop(url, None)
                        result.pages_saved += 1
                    asset_urls.update(rewrite.asset_urls)
                    for discovered in rewrite.discovered_internal_urls:
                        await enqueue_page(discovered, depth + 1)
                    await save_state()
                except Exception as exc:
                    result.failed_pages[url] = str(exc)
                    pending_pages[url] = depth
                    await save_state()
                finally:
                    queue.task_done()

        workers = [asyncio.create_task(worker()) for _ in range(config.request_concurrency)]
        await queue.join()
        for _ in workers:
            await queue.put(None)
        await asyncio.gather(*workers)

        if browser_pool is not None:
            await browser_pool.close()

        asset_report: AssetDownloadReport = await AssetDownloader(
            config,
            mapper,
            client,
            already_downloaded=downloaded_assets if resume else set(),
        ).download_many(asset_urls)
        downloaded_assets.update(asset_report.downloaded)
        for downloaded_url in asset_report.downloaded:
            result.failed_assets.pop(downloaded_url, None)
        result.assets_downloaded = len(asset_report.downloaded)
        result.failed_assets.update(asset_report.failed)
        result.duration_seconds = round(time.monotonic() - started, 3)
        await save_state()
        write_json(report_dir / "crawl-summary.json", result.to_dict())
        write_json(
            report_dir / "asset-downloads.json",
            {
                "downloaded": asset_report.downloaded,
                "failed": asset_report.failed,
                "skipped": asset_report.skipped,
            },
        )
        return result


async def crawl_many(
    config: CrawlerConfig,
    *,
    force_rendering: RenderingType | None = None,
    resume: bool = False,
) -> list[CrawlResult]:
    results = []
    for site in config.sites:
        results.append(await crawl_site(config, site, force_rendering=force_rendering, resume=resume))
    return results
