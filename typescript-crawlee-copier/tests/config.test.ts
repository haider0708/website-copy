import { describe, expect, test } from "vitest";
import { parseCrawlerConfig } from "../src/config/schema.js";

describe("parseCrawlerConfig", () => {
  test("applies production-safe defaults", () => {
    const config = parseCrawlerConfig({ sites: ["example.com"] });

    expect(config.sites).toEqual(["https://example.com"]);
    expect(config.outputDirectory).toBe("output");
    expect(config.requestConcurrency).toBe(16);
    expect(config.browserConcurrency).toBe(2);
    expect(config.assetConcurrency).toBe(16);
    expect(config.robotsPolicy).toBe("respect");
    expect(config.downloadExternalAssets).toBe(true);
    expect(config.includeFormActions).toBe(false);
    expect(config.includeAreaHrefs).toBe(false);
    expect(config.allowedExtensions).toContain(".html");
    expect(config.allowedExtensions).toContain(".css");
  });

  test("rejects destructive or malformed config values", () => {
    expect(() =>
      parseCrawlerConfig({
        sites: [],
        requestConcurrency: 0,
        robotsPolicy: "bypass"
      })
    ).toThrow();
  });
});
