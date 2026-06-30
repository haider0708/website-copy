import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { lookup as lookupMime } from "mime-types";
import type { CrawlerConfig } from "../types/index.js";
import { PathMapper } from "./path-mapper.js";
import { rewriteCss } from "../rewrite/css-rewriter.js";
import { sameDomain } from "../rewrite/url-normalizer.js";

export interface AssetDownloadSummary {
  downloaded: number;
  downloadedUrls: string[];
  failed: Record<string, string>;
}

export class AssetDownloader {
  private readonly seen = new Set<string>();
  private downloaded = 0;
  private readonly downloadedUrls: string[] = [];
  readonly failed: Record<string, string> = {};

  constructor(
    private readonly config: CrawlerConfig,
    private readonly mapper: PathMapper,
    alreadyDownloaded: Iterable<string> = []
  ) {
    for (const url of alreadyDownloaded) {
      this.seen.add(url);
    }
  }

  async downloadAll(urls: Iterable<string>): Promise<AssetDownloadSummary> {
    const queue = [...new Set(urls)];
    while (queue.length > 0) {
      const batch = queue.splice(0, this.config.assetConcurrency);
      const discovered = await Promise.all(batch.map((url) => this.downloadOne(url)));
      for (const more of discovered.flat()) {
        if (!this.seen.has(more)) {
          queue.push(more);
        }
      }
    }
    return { downloaded: this.downloaded, downloadedUrls: this.downloadedUrls, failed: this.failed };
  }

  private async downloadOne(url: string): Promise<string[]> {
    if (this.seen.has(url)) {
      return [];
    }
    this.seen.add(url);
    const internal = sameDomain(url, this.mapper.siteUrl);
    if (!internal && !this.config.downloadExternalAssets) {
      return [];
    }

    const localPath = this.mapper.localPathForUrl(url, { asCdn: !internal });
    try {
      const response = await fetch(url, {
        headers: { "user-agent": this.config.userAgent },
        signal: AbortSignal.timeout(this.config.timeoutMs)
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const body = Buffer.from(await response.arrayBuffer());
      await mkdir(path.dirname(localPath), { recursive: true });
      await writeFile(localPath, body);
      this.downloaded += 1;
      this.downloadedUrls.push(url);

      const contentType = response.headers.get("content-type") ?? lookupMime(localPath) ?? "";
      if (String(contentType).includes("text/css") || path.extname(localPath).toLowerCase() === ".css") {
        const rewritten = await rewriteCss({
          css: body.toString("utf8"),
          cssUrl: url,
          cssLocalPath: localPath,
          mapper: this.mapper,
          downloadExternalAssets: this.config.downloadExternalAssets
        });
        await writeFile(localPath, rewritten.css, "utf8");
        return rewritten.assetUrls;
      }
    } catch (error) {
      this.failed[url] = error instanceof Error ? error.message : String(error);
    }
    return [];
  }
}
