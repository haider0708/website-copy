export type RenderingType = "ssr" | "csr" | "hybrid";

export type RobotsPolicy = "respect" | "ignore";

export type LogLevel = "trace" | "debug" | "info" | "warn" | "error" | "fatal" | "silent";

export interface ReplacementRule {
  domains?: string[];
  skipDomains?: string[];
  replacementUrl?: string;
}

export interface CrawlerConfig {
  sites: string[];
  outputDirectory: string;
  maxPages: number;
  maxDepth: number;
  requestConcurrency: number;
  browserConcurrency: number;
  assetConcurrency: number;
  timeoutMs: number;
  retries: number;
  delayMinMs: number;
  delayMaxMs: number;
  allowedExtensions: string[];
  skipDomains: string[];
  downloadExternalAssets: boolean;
  replacementUrl: string;
  replacementRules: ReplacementRule[];
  robotsPolicy: RobotsPolicy;
  userAgent: string;
  logLevel: LogLevel;
  includeFormActions: boolean;
  includeAreaHrefs: boolean;
}

export interface RenderingReport {
  url: string;
  domain: string;
  type: RenderingType;
  score: number;
  reason: string[];
  raw: PageSignals;
  rendered?: PageSignals;
  timestamp: string;
}

export interface PageSignals {
  textLength: number;
  linkCount: number;
  domNodeCount: number;
  imageCount: number;
  scriptCount: number;
  stylesheetCount: number;
  scriptWeight: number;
  frameworkMarkers: string[];
  appShellMarkers: string[];
}

export interface RewriteResult {
  html: string;
  discoveredInternalUrls: string[];
  assetUrls: string[];
}

export interface ExternalLinkRecord {
  url: string;
  domain: string;
  type: "anchor" | "form" | "area";
  files: string[];
  count: number;
}
