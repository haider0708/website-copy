# Operation Heist Offline Copiers

This workspace contains two offline website copier implementations side by side.

- `typescript-crawlee-copier/`: the strongest professional crawler-framework route, built with TypeScript, Crawlee, CheerioCrawler, and PlaywrightCrawler.
- `python-async-copier/`: the minimum-disruption route, rebuilt from the legacy Python idea with `asyncio`, `httpx`, `selectolax`, and Playwright only when rendering is needed.
- `legacy/`: the original Python scripts and config kept for reference.
- `cloned_websites/`: existing generated output. It is intentionally untouched unless a command explicitly targets it.

## TypeScript/Crawlee Version

Use this when you want the most complete crawler framework path: Crawlee request queues, browser crawling support, structured config, reports, and TypeScript tests.

```powershell
cd typescript-crawlee-copier
npm install
npm run cli -- copy --file websites.txt
npm run cli -- copy --file websites.txt --resume
npm run cli -- extract-external --file websites.txt
npm run cli -- change-url --file websites.txt --url https://my-link.com --execute
npm run cli -- change-url --file websites.txt --url https://one-link.com --url https://two-link.com --execute
```

Verification:

```powershell
npm test
npm run typecheck
npm run build
```

## Python Async Version

Use this when you want to keep the Python project familiar while making the crawler much faster through concurrent HTTP downloads and fast HTML parsing.

```powershell
cd python-async-copier
python -m pip install -e ".[test]"
python -m python_async_copier copy --file websites.txt
python -m python_async_copier copy --file websites.txt --resume
python -m python_async_copier extract-external --file websites.txt
python -m python_async_copier change-url --file websites.txt --url https://my-link.com --execute
python -m python_async_copier change-url --file websites.txt --url https://one-link.com --url https://two-link.com --execute
```

Verification:

```powershell
python -m pytest
```

## Safety Defaults

Both implementations only crawl configured sites, stay within the target domain for pages, keep destructive link replacement dry-run by default, create backups before executing replacements, and respect robots.txt by default.

Use `--resume` on `copy` or `crawl` after an interrupted run. It reads `output/<domain>/_reports/crawl-state.json`, skips pages and assets already saved successfully, and retries pending or failed work.

The URL text file format is one URL or domain per line. Blank lines and lines starting with `#` are ignored.
