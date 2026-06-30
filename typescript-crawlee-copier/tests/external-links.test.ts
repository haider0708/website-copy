import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, expect, test } from "vitest";
import { extractExternalLinks } from "../src/links/external-link-extractor.js";
import { replaceExternalLinks } from "../src/links/external-link-replacer.js";

describe("external link extraction and replacement", () => {
  test("extracts navigation links only and ignores resources", async () => {
    const siteDir = await mkdtemp(path.join(os.tmpdir(), "links-"));
    const htmlPath = path.join(siteDir, "index.html");
    await writeFile(
      htmlPath,
      `<a href="https://external.test/a">A</a><img src="https://cdn.test/img.png"><form action="https://forms.test/post"></form>`,
      "utf8"
    );

    const result = await extractExternalLinks(siteDir, "example.com", { includeFormActions: true });

    expect(result.records.map((record) => record.domain).sort()).toEqual(["external.test", "forms.test"]);
    expect(result.records.some((record) => record.url.includes("cdn.test"))).toBe(false);
  });

  test("dry-run replacement reports changes without modifying files", async () => {
    const siteDir = await mkdtemp(path.join(os.tmpdir(), "replace-"));
    const htmlPath = path.join(siteDir, "index.html");
    await writeFile(
      htmlPath,
      `<a href="https://external.test/a">A</a><a href="/local">Local</a><script src="https://cdn.test/app.js"></script>`,
      "utf8"
    );

    const result = await replaceExternalLinks(siteDir, "example.com", {
      replacementUrl: "https://replacement.test",
      execute: false
    });

    expect(result.totalReplacements).toBe(1);
    expect(result.filesChanged).toBe(1);
    expect(result.backupDirectory).toBeUndefined();
    await expect(readFile(htmlPath, "utf8")).resolves.toContain("https://external.test/a");
  });

  test("execute replacement creates timestamped backup and rewrites only navigation links", async () => {
    const siteDir = await mkdtemp(path.join(os.tmpdir(), "replace-exec-"));
    const htmlPath = path.join(siteDir, "index.html");
    await writeFile(
      htmlPath,
      `<a href="https://external.test/a">A</a><a href="https://skip.test/a">Skip</a><img src="https://cdn.test/img.png">`,
      "utf8"
    );

    const result = await replaceExternalLinks(siteDir, "example.com", {
      replacementUrl: "https://replacement.test",
      skipDomains: ["skip.test"],
      execute: true
    });

    const updated = await readFile(htmlPath, "utf8");
    expect(result.totalReplacements).toBe(1);
    expect(result.backupDirectory).toMatch(/_backups/);
    expect(updated).toContain('href="https://replacement.test"');
    expect(updated).toContain('href="https://skip.test/a"');
    expect(updated).toContain('src="https://cdn.test/img.png"');
  });

  test("uses domain-specific replacement rules before the global replacement URL", async () => {
    const siteDir = await mkdtemp(path.join(os.tmpdir(), "replace-rules-"));
    const htmlPath = path.join(siteDir, "index.html");
    await writeFile(
      htmlPath,
      `<a href="https://one.test/a">One</a><a href="https://two.test/a">Two</a>`,
      "utf8"
    );

    await replaceExternalLinks(siteDir, "example.com", {
      replacementUrl: "https://fallback.test",
      replacementRules: [{ domains: ["one.test"], replacementUrl: "https://one-replacement.test" }],
      execute: true
    });

    const updated = await readFile(htmlPath, "utf8");
    expect(updated).toContain('href="https://one-replacement.test"');
    expect(updated).toContain('href="https://fallback.test"');
  });

  test("can randomly choose replacement URLs from a list", async () => {
    const siteDir = await mkdtemp(path.join(os.tmpdir(), "replace-random-"));
    const htmlPath = path.join(siteDir, "index.html");
    await writeFile(
      htmlPath,
      `<a href="https://one.test/a">One</a><a href="https://two.test/a">Two</a>`,
      "utf8"
    );

    const result = await replaceExternalLinks(siteDir, "example.com", {
      replacementUrls: ["https://first.test", "https://second.test"],
      randomSeed: 7,
      execute: true
    });

    const updated = await readFile(htmlPath, "utf8");
    expect(result.totalReplacements).toBe(2);
    expect(updated).not.toContain("https://one.test/a");
    expect(updated).not.toContain("https://two.test/a");
    expect(updated).toMatch(/https:\/\/(first|second)\.test/);
  });
});
