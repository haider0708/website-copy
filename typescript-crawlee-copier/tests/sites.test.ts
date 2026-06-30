import { mkdtemp, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, expect, test } from "vitest";
import { readSitesFile } from "../src/cli/sites.js";

describe("readSitesFile", () => {
  test("ignores blanks and comments while normalizing schemes", async () => {
    const dir = await mkdtemp(path.join(os.tmpdir(), "sites-file-"));
    const sitesFile = path.join(dir, "websites.txt");
    await writeFile(
      sitesFile,
      `
      # target websites
      example.com

      https://two.example/path
      http://three.example
      `,
      "utf8"
    );

    await expect(readSitesFile(sitesFile)).resolves.toEqual([
      "https://example.com",
      "https://two.example/path",
      "http://three.example"
    ]);
  });
});
