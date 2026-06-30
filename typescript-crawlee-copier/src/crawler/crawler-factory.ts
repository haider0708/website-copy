import type { CrawlerConfig, RenderingType } from "../types/index.js";
import { PathMapper } from "../downloader/path-mapper.js";
import { detectRendering } from "./rendering-detector.js";
import { runCheerioSiteCrawler, type SiteCrawlStats } from "./cheerio-site-crawler.js";
import { runPlaywrightSiteCrawler } from "./playwright-site-crawler.js";
import { writeJsonReport } from "../reports/reporter.js";
import { CrawlStateStore } from "../storage/crawl-state.js";

export interface CrawlSiteOptions {
  forceRendering?: RenderingType;
  resume?: boolean;
}

export interface CrawlSiteResult extends SiteCrawlStats {
  domain: string;
  rendering: RenderingType;
  durationMs: number;
}

export async function crawlSite(config: CrawlerConfig, siteUrl: string, options: CrawlSiteOptions = {}): Promise<CrawlSiteResult> {
  const started = Date.now();
  const mapper = new PathMapper(config.outputDirectory, siteUrl);
  const stateStore = new CrawlStateStore(mapper.siteRoot);
  const rendering = options.forceRendering ?? (await detectRendering(siteUrl, config.outputDirectory, config.timeoutMs)).type;
  const crawlerOptions = { resume: options.resume, stateStore };
  const stats =
    rendering === "ssr"
      ? await runCheerioSiteCrawler(config, siteUrl, mapper, crawlerOptions)
      : await runPlaywrightSiteCrawler(config, siteUrl, mapper, crawlerOptions);

  const result: CrawlSiteResult = {
    ...stats,
    domain: mapper.domain,
    rendering,
    durationMs: Date.now() - started
  };

  await writeJsonReport(mapper.siteRoot, "crawl-summary", {
    ...result,
    timestamp: new Date().toISOString()
  });
  return result;
}
