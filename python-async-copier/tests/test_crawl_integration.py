from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from python_async_copier.config import CrawlerConfig
from python_async_copier.crawler.async_site_crawler import crawl_site
from python_async_copier.storage.crawl_state import CrawlStateStore


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {
            "/robots.txt": ("text/plain", b"User-agent: *\nAllow: /\n"),
            "/style.css": ("text/css", b".hero{background:url('/img.png')}"),
            "/img.png": ("image/png", b"png"),
            "/about": ("text/html", b"<html><body><h1>About</h1><a href='/'>Home</a></body></html>"),
        }
        if self.path in routes:
            content_type, body = routes[self.path]
        else:
            content_type, body = (
                "text/html",
                b"<html><head><link rel='stylesheet' href='/style.css'></head><body><a href='/about'>About</a><a href='https://external.test'>External</a><img src='/img.png'></body></html>",
            )
        self.send_response(200)
        self.send_header("content-type", content_type)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        return


@pytest.fixture
def fixture_site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_async_crawler_copies_ssr_site_offline(tmp_path: Path, fixture_site: str):
    config = CrawlerConfig(
        sites=[fixture_site],
        output_directory=str(tmp_path),
        max_pages=3,
        request_concurrency=2,
        asset_concurrency=2,
        delay_min_seconds=0,
        delay_max_seconds=0,
    )

    result = await crawl_site(config, fixture_site, force_rendering="ssr")
    root = tmp_path / "127.0.0.1"

    assert result.pages_saved == 2
    assert 'href="about.html"' in (root / "index.html").read_text(encoding="utf-8")
    assert 'url("img.png")' in (root / "style.css").read_text(encoding="utf-8")
    assert (root / "_reports" / "crawl-summary.json").exists()


@pytest.mark.asyncio
async def test_async_crawler_resume_skips_successfully_saved_pages_and_assets(tmp_path: Path, fixture_site: str):
    config = CrawlerConfig(
        sites=[fixture_site],
        output_directory=str(tmp_path),
        max_pages=3,
        request_concurrency=2,
        asset_concurrency=2,
        delay_min_seconds=0,
        delay_max_seconds=0,
    )
    root = tmp_path / "127.0.0.1"

    first = await crawl_site(config, fixture_site, force_rendering="ssr")
    second = await crawl_site(config, fixture_site, force_rendering="ssr", resume=True)
    state = CrawlStateStore(root).load()

    assert first.pages_saved == 2
    assert second.pages_saved == 0
    assert second.assets_downloaded == 0
    assert second.resumed is True
    assert second.pages_skipped_by_resume == 2
    assert "http://127.0.0.1" in state.visited[0]
    assert any(url.endswith("/style.css") for url in state.downloaded_assets)
