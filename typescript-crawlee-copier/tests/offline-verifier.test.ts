import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, expect, test } from "vitest";
import { verifyOfflineSite } from "../src/verify/offline-verifier.js";

describe("verifyOfflineSite", () => {
  test("reports missing local assets and links", async () => {
    const siteDir = await mkdtemp(path.join(os.tmpdir(), "verify-"));
    await mkdir(path.join(siteDir, "assets"), { recursive: true });
    await writeFile(path.join(siteDir, "assets", "ok.css"), "body{}", "utf8");
    await writeFile(
      path.join(siteDir, "index.html"),
      `<link rel="stylesheet" href="assets/ok.css"><img src="assets/missing.png"><a href="missing-page.html">Missing</a>`,
      "utf8"
    );

    const result = await verifyOfflineSite(siteDir);

    expect(result.ok).toBe(false);
    expect(result.missingResources).toHaveLength(1);
    expect(result.brokenLocalLinks).toHaveLength(1);
  });
});
