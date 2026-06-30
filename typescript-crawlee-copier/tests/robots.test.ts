import { describe, expect, test } from "vitest";
import { parseRobotsTxt } from "../src/crawler/robots.js";

describe("parseRobotsTxt", () => {
  test("honors user-agent wildcard allow and disallow prefixes", () => {
    const robots = parseRobotsTxt("User-agent: *\nDisallow: /private\nAllow: /private/public\n");

    expect(robots.isAllowed("https://example.com/")).toBe(true);
    expect(robots.isAllowed("https://example.com/private/secret")).toBe(false);
    expect(robots.isAllowed("https://example.com/private/public/page")).toBe(true);
  });
});
