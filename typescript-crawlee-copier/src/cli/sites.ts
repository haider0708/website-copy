import { readFile } from "node:fs/promises";
import { parseCrawlerConfig } from "../config/schema.js";

export async function readSitesFile(filePath: string): Promise<string[]> {
  const rawSites = (await readFile(filePath, "utf8"))
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0 && !line.startsWith("#"));
  if (rawSites.length === 0) {
    throw new Error(`site file has no URLs: ${filePath}`);
  }
  return parseCrawlerConfig({ sites: rawSites }).sites;
}
