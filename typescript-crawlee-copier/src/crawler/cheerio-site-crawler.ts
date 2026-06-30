import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { CheerioCrawler, RequestQueue } from "crawlee";
import type { CrawlerConfig } from "../types/index.js";
import { AssetDownloader } from "../downloader/asset-downloader.js";
import { PathMapper } from "../downloader/path-mapper.js";
import { rewriteHtml } from "../rewrite/html-rewriter.js";
import { normalizeUrl } from "../rewrite/url-normalizer.js";
import type { CrawlState, CrawlStateStore } from "../storage/crawl-state.js";
import { FetchHttpClient } from "./fetch-http-client.js";
import { loadRobotsGate } from "./robots.js";

export interface SiteCrawlStats {
  pagesSaved: number;
  assetsDownloaded: number;
  failedUrls: Record<string, string>;
  resumed: boolean;
  pagesSkippedByResume: number;
  assetsSkippedByResume: number;
}

export interface SiteCrawlerOptions {
  resume?: boolean;
  stateStore?: CrawlStateStore;
}

class SafeCheerioCrawler extends CheerioCrawler {
  protected override async _requestFunction({ request, session, proxyUrl, gotOptions }: any) {
    const opts = (this as any)._getRequestOptions(request, session, proxyUrl, gotOptions);
    return (this as any)._requestAsBrowser(opts, session);
  }
}

export async function runCheerioSiteCrawler(
  config: CrawlerConfig,
  siteUrl: string,
  mapper: PathMapper,
  options: SiteCrawlerOptions = {}
): Promise<SiteCrawlStats> {
  const requestQueue = await RequestQueue.open(`offline-${mapper.domain}-${Date.now()}`);
  const robots = await loadRobotsGate(config, siteUrl);
  const loadedState = options.resume && options.stateStore ? await options.stateStore.load() : undefined;

  const failedUrls: Record<string, string> = { ...(loadedState?.failedUrls ?? {}) };
  const failedAssets: Record<string, string> = { ...(loadedState?.failedAssets ?? {}) };
  const visited = new Set<string>(loadedState?.visited ?? []);
  const pending = new Map<string, number>();
  for (const item of loadedState?.pending ?? []) {
    const url = normalizeUrl(item.url);
    if (!visited.has(url)) {
      pending.set(url, item.depth);
    }
  }
  const assetUrls = new Set<string>(loadedState?.assetUrls ?? []);
  const downloadedAssets = new Set<string>(loadedState?.downloadedAssets ?? []);
  const assetDownloader = new AssetDownloader(config, mapper, options.resume ? downloadedAssets : []);
  let pagesSaved = 0;
  let assetsDownloaded = 0;

  const saveState = async () => {
    const state: Omit<CrawlState, "timestamp"> = {
      visited: [...visited].sort(),
      pending: [...pending.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([url, depth]) => ({ url, depth })),
      assetUrls: [...assetUrls].sort(),
      downloadedAssets: [...downloadedAssets].sort(),
      failedUrls,
      failedAssets
    };
    await options.stateStore?.save(state);
  };

  const enqueue = async (url: string, depth: number) => {
    const clean = normalizeUrl(url);
    if (!robots.isAllowed(clean) || visited.has(clean) || pending.has(clean)) {
      return;
    }
    if (visited.size + pending.size >= config.maxPages) {
      return;
    }
    pending.set(clean, depth);
    await requestQueue.addRequest({ url: clean, userData: { depth } });
    await saveState();
  };

  if (options.resume && pending.size > 0) {
    for (const [url, depth] of pending) {
      await requestQueue.addRequest({ url, userData: { depth } });
    }
  } else if (!visited.has(normalizeUrl(siteUrl))) {
    await enqueue(siteUrl, 0);
  } else {
    await saveState();
  }

  const crawler = new SafeCheerioCrawler({
    requestQueue,
    maxConcurrency: config.requestConcurrency,
    maxRequestsPerCrawl: config.maxPages,
    maxRequestRetries: config.retries,
    requestHandlerTimeoutSecs: Math.ceil(config.timeoutMs / 1000),
    respectRobotsTxtFile: false,
    retryOnBlocked: false,
    httpClient: new FetchHttpClient(config.userAgent, config.timeoutMs) as any,
    preNavigationHooks: [
      async (_context, gotOptions) => {
        gotOptions.headers = { ...gotOptions.headers, "user-agent": config.userAgent };
        gotOptions.useHeaderGenerator = false;
      }
    ],
    async requestHandler({ request, body }) {
      const currentDepth = Number(request.userData.depth ?? 0);
      const pageUrl = normalizeUrl(request.loadedUrl ?? request.url);
      if (!robots.isAllowed(pageUrl)) {
        pending.delete(pageUrl);
        await saveState();
        return;
      }
      if (visited.has(pageUrl)) {
        pending.delete(pageUrl);
        await saveState();
        return;
      }
      const html = typeof body === "string" ? body : Buffer.from(body as Buffer).toString("utf8");
      const rewritten = await rewriteHtml({
        html,
        pageUrl,
        mapper,
        downloadExternalAssets: config.downloadExternalAssets
      });

      const localPath = mapper.localPathForUrl(pageUrl);
      await mkdir(path.dirname(localPath), { recursive: true });
      await writeFile(localPath, rewritten.html, "utf8");
      visited.add(pageUrl);
      pending.delete(pageUrl);
      delete failedUrls[pageUrl];
      pagesSaved += 1;
      for (const assetUrl of rewritten.assetUrls) {
        assetUrls.add(assetUrl);
      }

      const assets = await assetDownloader.downloadAll(rewritten.assetUrls);
      assetsDownloaded = assets.downloaded;
      for (const assetUrl of assets.downloadedUrls) {
        downloadedAssets.add(assetUrl);
        delete failedAssets[assetUrl];
      }
      Object.assign(failedAssets, assets.failed);
      Object.assign(failedUrls, assets.failed);
      await saveState();

      if (currentDepth >= config.maxDepth) {
        return;
      }
      for (const nextUrl of rewritten.discoveredInternalUrls) {
        await enqueue(nextUrl, currentDepth + 1);
      }
    },
    async failedRequestHandler({ request, error }) {
      failedUrls[request.url] = error instanceof Error ? error.message : String(error);
      pending.set(normalizeUrl(request.url), Number(request.userData.depth ?? 0));
      await saveState();
    }
  });

  await crawler.run();
  const remainingAssets = await assetDownloader.downloadAll(assetUrls);
  assetsDownloaded = remainingAssets.downloaded;
  for (const assetUrl of remainingAssets.downloadedUrls) {
    downloadedAssets.add(assetUrl);
    delete failedAssets[assetUrl];
  }
  Object.assign(failedAssets, remainingAssets.failed);
  Object.assign(failedUrls, remainingAssets.failed);
  await saveState();
  return {
    pagesSaved,
    assetsDownloaded,
    failedUrls,
    resumed: Boolean(options.resume),
    pagesSkippedByResume: options.resume ? loadedState?.visited.length ?? 0 : 0,
    assetsSkippedByResume: options.resume ? loadedState?.downloadedAssets.length ?? 0 : 0
  };
}
