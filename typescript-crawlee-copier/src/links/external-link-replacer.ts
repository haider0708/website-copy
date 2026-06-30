import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import * as cheerio from "cheerio";
import type { ReplacementRule } from "../types/index.js";
import { bareDomain, domainOf, isSkippableUrl, makeAbsoluteUrl, normalizeUrl, sameDomain } from "../rewrite/url-normalizer.js";
import { isHtmlFile, listFiles } from "../storage/file-walk.js";

export interface ReplaceExternalLinksOptions {
  replacementUrl?: string;
  replacementUrls?: string[];
  randomSeed?: number;
  execute: boolean;
  includeDomains?: string[];
  skipDomains?: string[];
  replacementRules?: ReplacementRule[];
  includeFormActions?: boolean;
  includeAreaHrefs?: boolean;
}

export interface ReplacementFileChange {
  file: string;
  replacements: number;
}

export interface ReplacementResult {
  totalReplacements: number;
  filesChanged: number;
  backupDirectory?: string;
  changes: ReplacementFileChange[];
}

function timestamp(): string {
  return new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "").replace("T", "-");
}

function seededRandom(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 0x100000000;
  };
}

function chooseReplacementUrl(options: ReplaceExternalLinksOptions, random: () => number): string {
  const urls = options.replacementUrls ?? [];
  if (urls.length === 0) {
    return options.replacementUrl ?? "";
  }
  return urls[Math.floor(random() * urls.length)];
}

function validateReplacementUrls(options: ReplaceExternalLinksOptions): void {
  const urls = [...(options.replacementUrls ?? [])];
  if (options.replacementUrl) {
    urls.push(options.replacementUrl);
  }
  if (urls.length === 0) {
    throw new Error("at least one replacement URL is required");
  }
  for (const url of urls) {
    if (!URL.canParse(url)) {
      throw new Error(`replacement URL must be valid: ${url}`);
    }
  }
}

function replacementForUrl(
  url: string,
  baseUrl: string,
  includeDomains: Set<string>,
  skipDomains: Set<string>,
  options: ReplaceExternalLinksOptions,
  random: () => number
): string | undefined {
  if (sameDomain(url, baseUrl)) {
    return undefined;
  }
  const domain = bareDomain(domainOf(url));
  if (skipDomains.has(domain)) {
    return undefined;
  }
  if (includeDomains.size > 0 && !includeDomains.has(domain)) {
    return undefined;
  }

  for (const rule of options.replacementRules ?? []) {
    const ruleDomains = new Set((rule.domains ?? []).map(bareDomain));
    const ruleSkips = new Set((rule.skipDomains ?? []).map(bareDomain));
    if (ruleSkips.has(domain)) {
      return undefined;
    }
    if ((ruleDomains.size === 0 || ruleDomains.has(domain)) && rule.replacementUrl) {
      return rule.replacementUrl;
    }
  }
  return chooseReplacementUrl(options, random);
}

export async function replaceExternalLinks(
  siteDir: string,
  websiteDomain: string,
  options: ReplaceExternalLinksOptions
): Promise<ReplacementResult> {
  validateReplacementUrls(options);
  const baseUrl = `https://${bareDomain(websiteDomain)}`;
  const includeDomains = new Set((options.includeDomains ?? []).map(bareDomain));
  const skipDomains = new Set((options.skipDomains ?? []).map(bareDomain));
  const random = options.randomSeed === undefined ? Math.random : seededRandom(options.randomSeed);
  const selectors: Array<[string, string]> = [["a[href]", "href"]];
  if (options.includeFormActions) {
    selectors.push(["form[action]", "action"]);
  }
  if (options.includeAreaHrefs) {
    selectors.push(["area[href]", "href"]);
  }

  const changes: ReplacementFileChange[] = [];
  const files = await listFiles(siteDir, isHtmlFile);
  const backupDirectory = options.execute ? path.join(siteDir, "_backups", `replace-${timestamp()}`) : undefined;

  for (const filePath of files) {
    const original = await readFile(filePath, "utf8");
    const $ = cheerio.load(original);
    let replacements = 0;

    for (const [selector, attr] of selectors) {
      $(selector).each((_, el) => {
        const tag = $(el);
        const raw = tag.attr(attr);
        if (!raw || isSkippableUrl(raw)) {
          return;
        }
        try {
          const url = normalizeUrl(makeAbsoluteUrl(raw, baseUrl));
          const replacement = replacementForUrl(url, baseUrl, includeDomains, skipDomains, options, random);
          if (replacement) {
            tag.attr(attr, replacement);
            replacements += 1;
          }
        } catch {
          // Ignore malformed navigation URLs.
        }
      });
    }

    if (replacements === 0) {
      continue;
    }

    changes.push({ file: filePath, replacements });
    if (options.execute && backupDirectory) {
      const relative = path.relative(siteDir, filePath);
      const backupPath = path.join(backupDirectory, relative);
      await mkdir(path.dirname(backupPath), { recursive: true });
      await copyFile(filePath, backupPath);
      await writeFile(filePath, $.html(), "utf8");
    }
  }

  return {
    totalReplacements: changes.reduce((sum, change) => sum + change.replacements, 0),
    filesChanged: changes.length,
    backupDirectory,
    changes
  };
}
