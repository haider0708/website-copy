import path from "node:path";
import { describe, expect, test } from "vitest";
import { PathMapper } from "../src/downloader/path-mapper.js";
import { makeAbsoluteUrl, normalizeUrl, sameDomain } from "../src/rewrite/url-normalizer.js";

describe("url normalization", () => {
  test("normalizes case, strips fragments, and preserves query strings", () => {
    expect(normalizeUrl("HTTPS://WWW.Example.COM//Blog/Post/?b=2#top")).toBe(
      "https://www.example.com/Blog/Post/?b=2"
    );
  });

  test("resolves relative and protocol-relative URLs", () => {
    expect(makeAbsoluteUrl("/assets/app.css", "https://example.com/blog/")).toBe(
      "https://example.com/assets/app.css"
    );
    expect(makeAbsoluteUrl("//cdn.example.com/a.js", "https://example.com")).toBe(
      "https://cdn.example.com/a.js"
    );
  });

  test("treats www and bare host as the same site", () => {
    expect(sameDomain("https://www.example.com/a", "https://example.com")).toBe(true);
    expect(sameDomain("https://cdn.example.com/a", "https://example.com")).toBe(false);
  });
});

describe("PathMapper", () => {
  test("maps pages and query variants to deterministic local paths", () => {
    const mapper = new PathMapper("output", "https://example.com");

    expect(mapper.domain).toBe("example.com");
    expect(mapper.localPathForUrl("https://example.com/").endsWith(path.join("output", "example.com", "index.html"))).toBe(true);
    expect(mapper.localPathForUrl("https://example.com/blog/post").endsWith(path.join("blog", "post.html"))).toBe(true);
    expect(mapper.localPathForUrl("https://example.com/search?q=test").endsWith(path.join("search_e33b78ef.html"))).toBe(true);
  });

  test("maps external assets into the site CDN folder", () => {
    const mapper = new PathMapper("output", "https://example.com");
    const cdnPath = mapper.localPathForUrl("https://cdn.example.net/lib/app.css?v=1", { asCdn: true });

    expect(cdnPath).toContain(path.join("output", "example.com", "_cdn", "cdn.example.net", "lib"));
    expect(cdnPath).toMatch(/app_[0-9a-f]{8}\.css$/);
  });

  test("creates relative links between saved files", () => {
    const mapper = new PathMapper("output", "https://example.com");
    const from = mapper.localPathForUrl("https://example.com/blog/index.html");
    const to = mapper.localPathForUrl("https://example.com/assets/app.css");

    expect(mapper.relativeFrom(from, to)).toBe("../assets/app.css");
  });
});
