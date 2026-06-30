from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator


class BrowserPool:
    def __init__(self, concurrency: int = 2, timeout_seconds: float = 30) -> None:
        self.concurrency = concurrency
        self.timeout_seconds = timeout_seconds
        self._semaphore = asyncio.Semaphore(concurrency)
        self._playwright = None
        self._browser = None

    async def start(self) -> None:
        if self._browser is not None:
            return
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    @asynccontextmanager
    async def page(self) -> AsyncIterator[object]:
        await self.start()
        async with self._semaphore:
            page = await self._browser.new_page()
            try:
                yield page
            finally:
                await page.close()

    async def render_html(self, url: str) -> str:
        async with self.page() as page:
            await page.goto(url, wait_until="networkidle", timeout=int(self.timeout_seconds * 1000))
            return await page.content()
