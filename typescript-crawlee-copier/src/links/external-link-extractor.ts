import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import * as cheerio from "cheerio";
import type { ExternalLinkRecord } from "../types/index.js";
import { bareDomain, domainOf, isSkippableUrl, makeAbsoluteUrl, normalizeUrl, sameDomain } from "../rewrite/url-normalizer.js";
import { isHtmlFile, listFiles } from "../storage/file-walk.js";

export interface ExtractExternalLinksOptions {
  includeFormActions?: boolean;
  includeAreaHrefs?: boolean;
  skipDomains?: string[];
  writeReports?: boolean;
}

export interface ExternalLinksResult {
  records: ExternalLinkRecord[];
  totalUrls: number;
  totalDomains: number;
}

function addRecord(
  records: Map<string, ExternalLinkRecord>,
  url: string,
  type: ExternalLinkRecord["type"],
  filePath: string
): void {
  const domain = domainOf(url);
  const current = records.get(url);
  if (current) {
    current.count += 1;
    if (!current.files.includes(filePath)) {
      current.files.push(filePath);
    }
    return;
  }
  records.set(url, { url, domain, type, files: [filePath], count: 1 });
}

async function writeExternalReports(siteDir: string, records: ExternalLinkRecord[]): Promise<void> {
  const reportDir = path.join(siteDir, "_reports");
  await mkdir(reportDir, { recursive: true });
  const domains = new Map<string, number>();
  for (const record of records) {
    domains.set(record.domain, (domains.get(record.domain) ?? 0) + record.count);
  }

  await writeFile(
    path.join(reportDir, "external-links.json"),
    JSON.stringify(
      {
        totalUrls: records.length,
        totalDomains: domains.size,
        records
      },
      null,
      2
    ),
    "utf8"
  );
  await writeFile(
    path.join(reportDir, "external-links.txt"),
    records
      .map((record) => `${record.url}\n  Domain: ${record.domain} | Type: ${record.type} | Files: ${record.files.length} | Count: ${record.count}`)
      .join("\n\n"),
    "utf8"
  );
  await writeFile(
    path.join(reportDir, "external-domains.txt"),
    [...domains.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([domain, count]) => `${domain} (${count})`).join("\n"),
    "utf8"
  );
}

export async function extractExternalLinks(
  siteDir: string,
  websiteDomain: string,
  options: ExtractExternalLinksOptions = {}
): Promise<ExternalLinksResult> {
  const records = new Map<string, ExternalLinkRecord>();
  const baseUrl = `https://${bareDomain(websiteDomain)}`;
  const skipDomains = new Set((options.skipDomains ?? []).map(bareDomain));
  const files = await listFiles(siteDir, isHtmlFile);

  const selectors: Array<[string, string, ExternalLinkRecord["type"]]> = [["a[href]", "href", "anchor"]];
  if (options.includeFormActions) {
    selectors.push(["form[action]", "action", "form"]);
  }
  if (options.includeAreaHrefs) {
    selectors.push(["area[href]", "href", "area"]);
  }

  for (const filePath of files) {
    const $ = cheerio.load(await import("node:fs/promises").then((fs) => fs.readFile(filePath, "utf8")));
    for (const [selector, attr, type] of selectors) {
      $(selector).each((_, el) => {
        const raw = $(el).attr(attr);
        if (!raw || isSkippableUrl(raw)) {
          return;
        }
        try {
          const url = normalizeUrl(makeAbsoluteUrl(raw, baseUrl));
          const domain = bareDomain(domainOf(url));
          if (!sameDomain(url, baseUrl) && !skipDomains.has(domain)) {
            addRecord(records, url, type, filePath);
          }
        } catch {
          // Ignore malformed hrefs in saved third-party HTML.
        }
      });
    }
  }

  const out = [...records.values()].sort((a, b) => a.url.localeCompare(b.url));
  if (options.writeReports) {
    await writeExternalReports(siteDir, out);
  }

  return {
    records: out,
    totalUrls: out.length,
    totalDomains: new Set(out.map((record) => record.domain)).size
  };
}
