import { readFile } from "node:fs/promises";
import { z } from "zod";
import type { CrawlerConfig } from "../types/index.js";

const DEFAULT_ALLOWED_EXTENSIONS = [
  ".html",
  ".htm",
  ".php",
  ".asp",
  ".aspx",
  ".jsp",
  ".css",
  ".js",
  ".jpg",
  ".jpeg",
  ".png",
  ".gif",
  ".svg",
  ".webp",
  ".ico",
  ".avif",
  ".woff",
  ".woff2",
  ".ttf",
  ".eot",
  ".otf",
  ".pdf",
  ".doc",
  ".docx",
  ".zip",
  ".mp4",
  ".webm",
  ".mp3",
  ".wav",
  ".json",
  ".xml",
  ".txt",
  ".map"
];

const replacementRuleSchema = z.object({
  domains: z.array(z.string().min(1)).optional(),
  skipDomains: z.array(z.string().min(1)).optional(),
  replacementUrl: z.string().url().optional()
});

export const crawlerConfigSchema = z.object({
  sites: z.array(z.string().min(1)).min(1),
  outputDirectory: z.string().min(1).default("output"),
  maxPages: z.number().int().positive().default(500),
  maxDepth: z.number().int().nonnegative().default(5),
  requestConcurrency: z.number().int().positive().default(16),
  browserConcurrency: z.number().int().positive().default(2),
  assetConcurrency: z.number().int().positive().default(16),
  timeoutMs: z.number().int().positive().default(30_000),
  retries: z.number().int().nonnegative().default(3),
  delayMinMs: z.number().int().nonnegative().default(250),
  delayMaxMs: z.number().int().nonnegative().default(1_500),
  allowedExtensions: z.array(z.string().regex(/^\./)).default(DEFAULT_ALLOWED_EXTENSIONS),
  skipDomains: z.array(z.string().min(1)).default([]),
  downloadExternalAssets: z.boolean().default(true),
  replacementUrl: z.string().default(""),
  replacementRules: z.array(replacementRuleSchema).default([]),
  robotsPolicy: z.enum(["respect", "ignore"]).default("respect"),
  userAgent: z.string().min(1).default("OperationHeistOfflineCopier/0.1"),
  logLevel: z.enum(["trace", "debug", "info", "warn", "error", "fatal", "silent"]).default("info"),
  includeFormActions: z.boolean().default(false),
  includeAreaHrefs: z.boolean().default(false)
});

function normalizeSite(site: string): string {
  const withScheme = /^https?:\/\//i.test(site) ? site : `https://${site}`;
  const url = new URL(withScheme);
  url.hash = "";
  return url.toString().replace(/\/$/, "");
}

export function parseCrawlerConfig(input: unknown): CrawlerConfig {
  const parsed = crawlerConfigSchema.parse(input);
  if (parsed.delayMaxMs < parsed.delayMinMs) {
    throw new Error("delayMaxMs must be greater than or equal to delayMinMs");
  }
  if (parsed.replacementUrl && !URL.canParse(parsed.replacementUrl)) {
    throw new Error("replacementUrl must be a valid URL when provided");
  }
  return {
    ...parsed,
    sites: parsed.sites.map(normalizeSite),
    allowedExtensions: parsed.allowedExtensions.map((ext) => ext.toLowerCase()),
    skipDomains: parsed.skipDomains.map((domain) => domain.toLowerCase())
  };
}

export async function loadConfig(configPath = "crawler.config.json"): Promise<CrawlerConfig> {
  const raw = await readFile(configPath, "utf8");
  return parseCrawlerConfig(JSON.parse(raw));
}
