import { createServer, type Server } from "node:http";
import { mkdtemp, readFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { parseCrawlerConfig } from "../src/config/schema.js";
import { crawlSite } from "../src/crawler/crawler-factory.js";

let server: Server;
let baseUrl: string;

beforeEach(async () => {
  server = createServer((req, res) => {
    const url = req.url ?? "/";
    if (url === "/robots.txt") {
      res.writeHead(200, { "content-type": "text/plain" });
      res.end("User-agent: *\nAllow: /\n");
      return;
    }
    if (url === "/style.css") {
      res.writeHead(200, { "content-type": "text/css" });
      res.end(".hero{background:url('/img.png')}");
      return;
    }
    if (url === "/img.png") {
      res.writeHead(200, { "content-type": "image/png" });
      res.end(Buffer.from("png"));
      return;
    }
    if (url === "/about") {
      res.writeHead(200, { "content-type": "text/html" });
      res.end("<html><body><h1>About</h1><a href=\"/\">Home</a></body></html>");
      return;
    }
    res.writeHead(200, { "content-type": "text/html" });
    res.end("<html><head><link rel=\"stylesheet\" href=\"/style.css\"></head><body><a href=\"/about\">About</a><a href=\"https://external.test\">External</a><img src=\"/img.png\"></body></html>");
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") {
    throw new Error("Missing test server address");
  }
  baseUrl = `http://127.0.0.1:${address.port}`;
});

afterEach(async () => {
  await new Promise<void>((resolve, reject) => server.close((err) => (err ? reject(err) : resolve())));
});

describe("crawlSite", () => {
  test("copies an SSR website offline and writes crawl reports", async () => {
    const outputDirectory = await mkdtemp(path.join(os.tmpdir(), "crawl-output-"));
    const config = parseCrawlerConfig({
      sites: [baseUrl],
      outputDirectory,
      maxPages: 3,
      requestConcurrency: 2,
      assetConcurrency: 2,
      delayMinMs: 0,
      delayMaxMs: 0
    });

    const result = await crawlSite(config, baseUrl, { forceRendering: "ssr" });
    const root = path.join(outputDirectory, new URL(baseUrl).hostname);

    expect(result.pagesSaved).toBe(2);
    await expect(readFile(path.join(root, "index.html"), "utf8")).resolves.toContain('href="about.html"');
    await expect(readFile(path.join(root, "style.css"), "utf8")).resolves.toContain('url("img.png")');
    await expect(readFile(path.join(root, "_reports", "crawl-summary.json"), "utf8")).resolves.toContain("pagesSaved");
  });

  test("resume skips successfully saved pages and assets", async () => {
    const outputDirectory = await mkdtemp(path.join(os.tmpdir(), "offline-resume-"));
    const config = parseCrawlerConfig({
      sites: [baseUrl],
      outputDirectory,
      maxPages: 3,
      requestConcurrency: 2,
      assetConcurrency: 2,
      delayMinMs: 0,
      delayMaxMs: 0
    });

    const first = await crawlSite(config, baseUrl, { forceRendering: "ssr" });
    const second = await crawlSite(config, baseUrl, { forceRendering: "ssr", resume: true });
    const root = path.join(outputDirectory, "127.0.0.1");
    const state = JSON.parse(await readFile(path.join(root, "_reports", "crawl-state.json"), "utf8"));

    expect(first.pagesSaved).toBe(2);
    expect(second.pagesSaved).toBe(0);
    expect(second.assetsDownloaded).toBe(0);
    expect(second.resumed).toBe(true);
    expect(second.pagesSkippedByResume).toBe(2);
    expect(state.visited.some((visited: string) => visited.includes("127.0.0.1"))).toBe(true);
    expect(state.downloadedAssets.some((asset: string) => asset.endsWith("/style.css"))).toBe(true);
  });
});
