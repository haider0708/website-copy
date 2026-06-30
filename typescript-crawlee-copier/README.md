# TypeScript Crawlee Offline Copier

Professional offline website copier built with TypeScript and Crawlee.

## Features

- Detects SSR/static, CSR, and hybrid sites.
- Uses `CheerioCrawler` for fast HTTP crawling when JavaScript rendering is not needed.
- Uses `PlaywrightCrawler` for CSR/hybrid pages.
- Saves pages and assets into `output/<domain>/`.
- Rewrites internal links, assets, `srcset`, meta media, and CSS `url()` / `@import` references.
- Extracts external navigation links into JSON/text/domain reports.
- Replaces external navigation links in dry-run mode by default, with timestamped backups on `--execute`.
- Verifies offline copies for missing assets, broken local links, and unresolved resources.

## Install

```powershell
npm install
npx playwright install chromium
```

## CLI

Simple workflow:

```powershell
npm run cli -- copy --file websites.txt
npm run cli -- copy --file websites.txt --resume
npm run cli -- extract-external --file websites.txt
npm run cli -- change-url --file websites.txt --url https://my-link.com --execute
npm run cli -- change-url --file websites.txt --url https://one-link.com --url https://two-link.com --execute
```

`change-url` is dry-run by default. Add `--execute` to modify copied HTML. Repeat `--url` or pass comma-separated URLs to choose randomly per external navigation link.

Use `--resume` with `copy` or `crawl` after a failed/interrupted scrape. It uses `output/<domain>/_reports/crawl-state.json` to skip completed pages and downloaded assets.

The URL text file format is one URL or domain per line. Blank lines and `# comments` are ignored.

Detailed commands remain available:

```powershell
npm run cli -- detect-rendering --site https://example.com
npm run cli -- crawl --site https://example.com
npm run cli -- crawl --config crawler.config.json
npm run cli -- extract-external-links --site example.com
npm run cli -- replace-external-links --site example.com --url https://my-link.com
npm run cli -- replace-external-links --site example.com --url https://my-link.com --execute
npm run cli -- verify-offline --site example.com
npm run cli -- report --site example.com
```

## Development

```powershell
npm test
npm run typecheck
npm run build
```
