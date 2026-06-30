import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import * as cheerio from "cheerio";
import { chromium } from "playwright";
import type { PageSignals, RenderingReport } from "../types/index.js";
import { domainOf } from "../rewrite/url-normalizer.js";

const FRAMEWORK_MARKERS = [
  ["next", "__NEXT_DATA__"],
  ["nuxt", "__NUXT__"],
  ["gatsby", "___gatsby"],
  ["vite-react", "__vite_plugin_react_preamble_installed__"],
  ["angular", "ng-version"],
  ["svelte", "__svelte"]
] as const;

export function analyzeHtml(html: string): PageSignals {
  const $ = cheerio.load(html);
  const bodyText = $("body").text().replace(/\s+/g, " ").trim();
  const frameworkMarkers = FRAMEWORK_MARKERS.filter(([, marker]) => html.includes(marker)).map(([name]) => name);
  const appShellMarkers: string[] = [];

  for (const selector of ["#root", "#app", "#__next", "[data-reactroot]"]) {
    const node = $(selector).first();
    if (node.length && node.text().replace(/\s+/g, "").length < 80) {
      appShellMarkers.push(selector);
    }
  }

  let scriptWeight = 0;
  $("script").each((_, el) => {
    scriptWeight += ($(el).attr("src")?.length ?? 0) * 10;
    scriptWeight += $(el).text().length;
  });

  return {
    textLength: bodyText.length,
    linkCount: $("a[href]").length,
    domNodeCount: $("*").length,
    imageCount: $("img[src]").length,
    scriptCount: $("script").length,
    stylesheetCount: $('link[rel~="stylesheet"]').length,
    scriptWeight,
    frameworkMarkers,
    appShellMarkers
  };
}

export function classifySignals(url: string, raw: PageSignals): RenderingReport {
  const reason: string[] = [];
  let score = 0;

  if (raw.textLength > 500 || raw.linkCount >= 10 || raw.domNodeCount >= 60) {
    score -= 3;
    reason.push("raw-html-has-meaningful-content");
  }
  if (raw.appShellMarkers.length > 0) {
    score += 3;
    reason.push("app-shell-detected");
  }
  if (raw.frameworkMarkers.length > 0) {
    score += 2;
    reason.push(`framework-markers:${raw.frameworkMarkers.join(",")}`);
  }
  if (raw.textLength < 250 && raw.scriptCount > 0) {
    score += 1;
    reason.push("low-text-with-scripts");
  }

  const type = score >= 3 ? "csr" : score <= -2 ? "ssr" : "hybrid";
  return {
    url,
    domain: domainOf(url),
    type,
    score,
    reason,
    raw,
    timestamp: new Date().toISOString()
  };
}

export function compareRawAndRenderedSignals(url: string, raw: PageSignals, rendered: PageSignals): RenderingReport {
  const base = classifySignals(url, raw);
  const reason = [...base.reason];
  const textGrowth = rendered.textLength - raw.textLength;
  const linkGrowth = rendered.linkCount - raw.linkCount;
  let score = base.score;

  if (textGrowth > 500 || linkGrowth >= 5 || rendered.domNodeCount > raw.domNodeCount * 2) {
    score += 3;
    reason.push("rendered-dom-grew-significantly");
  }

  return {
    ...base,
    type: score >= 5 ? "hybrid" : base.type,
    score,
    reason,
    rendered,
    timestamp: new Date().toISOString()
  };
}

export async function detectRendering(url: string, outputDirectory = "output", timeoutMs = 30_000): Promise<RenderingReport> {
  const domain = domainOf(url);
  const reportPath = path.resolve(outputDirectory, domain, "_reports", "rendering.json");
  try {
    return JSON.parse(await readFile(reportPath, "utf8")) as RenderingReport;
  } catch {
    // Cache miss.
  }

  const response = await fetch(url, {
    headers: { "user-agent": "OperationHeistOfflineCopier/0.1" },
    signal: AbortSignal.timeout(timeoutMs)
  });
  const rawHtml = await response.text();
  const raw = analyzeHtml(rawHtml);
  let report = classifySignals(url, raw);

  if (report.type === "hybrid") {
    const browser = await chromium.launch({ headless: true });
    try {
      const page = await browser.newPage();
      await page.goto(url, { waitUntil: "networkidle", timeout: timeoutMs });
      report = compareRawAndRenderedSignals(url, raw, analyzeHtml(await page.content()));
    } finally {
      await browser.close();
    }
  }

  await mkdir(path.dirname(reportPath), { recursive: true });
  await writeFile(reportPath, JSON.stringify(report, null, 2), "utf8");
  return report;
}
