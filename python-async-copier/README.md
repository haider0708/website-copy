# Python Async Offline Copier

Fast Python offline website copier using `asyncio`, `httpx`, `selectolax`, and an async Playwright browser pool only when CSR/hybrid rendering is needed.

## Features

- Reads one or many sites from CLI or `crawler.config.json`.
- Detects SSR/static, CSR, and hybrid pages using raw HTML signals, with Playwright comparison for uncertain pages.
- Crawls same-domain pages with async queues and concurrency limits.
- Downloads HTML, CSS, JS, images, fonts, PDFs, media, and other allowed assets.
- Rewrites internal links, asset URLs, `srcset`, meta media, and CSS `url()` / `@import`.
- Stores required external/CDN assets under `output/<domain>/_cdn/`.
- Extracts external navigation links from anchors, and optionally forms/areas.
- Replaces external navigation links with dry-run default and timestamped backups on `--execute`.
- Verifies offline output for missing resources, broken links, and unresolved external resources.

## Install

```powershell
python -m pip install -e ".[test]"
python -m playwright install chromium
```

## CLI

Simple workflow:

```powershell
python -m python_async_copier copy --file websites.txt
python -m python_async_copier copy --file websites.txt --resume
python -m python_async_copier extract-external --file websites.txt
python -m python_async_copier change-url --file websites.txt --url https://my-link.com --execute
python -m python_async_copier change-url --file websites.txt --url https://one-link.com --url https://two-link.com --execute
```

`change-url` is dry-run by default. Add `--execute` to modify copied HTML. Repeat `--url` to choose randomly per external navigation link.

Use `--resume` with `copy` or `crawl` after a failed/interrupted scrape. It uses `output/<domain>/_reports/crawl-state.json` to skip completed pages and downloaded assets.

The URL text file format is one URL or domain per line. Blank lines and `# comments` are ignored.

Detailed commands remain available:

```powershell
python -m python_async_copier detect-rendering --site https://example.com
python -m python_async_copier crawl --site https://example.com
python -m python_async_copier crawl --config crawler.config.json
python -m python_async_copier extract-external-links --site example.com
python -m python_async_copier replace-external-links --site example.com --url https://my-link.com
python -m python_async_copier replace-external-links --site example.com --url https://my-link.com --execute
python -m python_async_copier verify-offline --site example.com
python -m python_async_copier report --site example.com
```

## Config

`crawler.config.json` controls sites, output directory, page/depth limits, request/browser/asset concurrency, timeouts, retries, delays, allowed extensions, skip domains, external asset downloading, replacement rules, robots policy, user agent, and logging level.

## Safety

The crawler stays within explicitly configured domains for pages, respects robots.txt by default, does not attempt to bypass login pages, CAPTCHAs, paywalls, or access controls, and keeps destructive replacement commands dry-run unless `--execute` is passed.

## Test

```powershell
python -m pytest
```
