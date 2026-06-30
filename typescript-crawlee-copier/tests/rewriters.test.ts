import path from "node:path";
import { describe, expect, test } from "vitest";
import { PathMapper } from "../src/downloader/path-mapper.js";
import { rewriteCss } from "../src/rewrite/css-rewriter.js";
import { rewriteHtml } from "../src/rewrite/html-rewriter.js";

describe("rewriteHtml", () => {
  test("rewrites internal links and assets while preserving external navigation links", async () => {
    const mapper = new PathMapper("output", "https://example.com");
    const html = `
      <html>
        <head><link rel="stylesheet" href="/style.css"><meta property="og:image" content="https://cdn.example.net/og.png"></head>
        <body>
          <a href="/about">About</a>
          <a href="https://other.example/path">External</a>
          <img src="/img/a.png" srcset="/img/a.png 1x, https://cdn.example.net/b.png 2x">
          <script src="/app.js"></script>
        </body>
      </html>`;

    const result = await rewriteHtml({
      html,
      pageUrl: "https://example.com/index.html",
      mapper,
      downloadExternalAssets: true
    });

    expect(result.html).toContain('href="about.html"');
    expect(result.html).toContain('href="https://other.example/path"');
    expect(result.html).toContain('src="img/a.png"');
    expect(result.html).toContain("_cdn/cdn.example.net/og.png");
    expect(result.discoveredInternalUrls).toContain("https://example.com/about");
    expect(result.assetUrls).toContain("https://example.com/style.css");
    expect(result.assetUrls).toContain("https://example.com/app.js");
    expect(result.assetUrls).toContain("https://cdn.example.net/b.png");
  });
});

describe("rewriteCss", () => {
  test("rewrites url() and @import references to local relative paths", async () => {
    const mapper = new PathMapper("output", "https://example.com");
    const cssPath = mapper.localPathForUrl("https://example.com/css/site.css");
    const css = `@import "/css/theme.css"; .hero{background:url("https://cdn.example.net/img/bg.png?v=1")} .logo{background:url('../img/logo.svg')}`;

    const result = await rewriteCss({
      css,
      cssUrl: "https://example.com/css/site.css",
      cssLocalPath: cssPath,
      mapper,
      downloadExternalAssets: true
    });

    expect(result.css).toContain('@import "theme.css"');
    expect(result.css).toMatch(/url\("\.\.\/_cdn\/cdn\.example\.net\/img\/bg_[0-9a-f]{8}\.png"\)/);
    expect(result.css).toContain('url("../img/logo.svg")');
    expect(result.assetUrls).toContain("https://example.com/css/theme.css");
    expect(result.assetUrls).toContain("https://cdn.example.net/img/bg.png?v=1");
    expect(path.isAbsolute(result.localAssetPaths[0])).toBe(true);
  });
});
