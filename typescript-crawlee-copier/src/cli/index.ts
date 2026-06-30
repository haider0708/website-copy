#!/usr/bin/env node
import path from "node:path";
import { Command } from "commander";
import { crawlSite } from "../crawler/crawler-factory.js";
import { detectRendering } from "../crawler/rendering-detector.js";
import { loadConfig, parseCrawlerConfig } from "../config/schema.js";
import { extractExternalLinks } from "../links/external-link-extractor.js";
import { replaceExternalLinks } from "../links/external-link-replacer.js";
import { readJsonReport, writeJsonReport } from "../reports/reporter.js";
import { verifyOfflineSite } from "../verify/offline-verifier.js";
import { readSitesFile } from "./sites.js";

function domainFromSite(site: string): string {
  if (/^https?:\/\//i.test(site)) {
    return new URL(site).host.toLowerCase();
  }
  return site.toLowerCase();
}

async function sitesFromInputs(site?: string, file?: string): Promise<string[]> {
  const sites: string[] = [];
  if (file) {
    sites.push(...await readSitesFile(file));
  }
  if (site) {
    sites.push(...parseCrawlerConfig({ sites: [site] }).sites);
  }
  return sites;
}

async function configWithInputs(configPath: string | undefined, site?: string, file?: string) {
  const config = await loadConfig(configPath ?? "crawler.config.json");
  const sites = await sitesFromInputs(site, file);
  return sites.length > 0 ? parseCrawlerConfig({ ...config, sites }) : config;
}

async function offlineSitesFromInputs(site?: string, file?: string): Promise<string[]> {
  const sites = await sitesFromInputs(site, file);
  if (sites.length === 0) {
    throw new Error("Pass --site or --file.");
  }
  return sites;
}

function siteDir(outputDirectory: string, site: string): string {
  return path.resolve(outputDirectory, domainFromSite(site));
}

function collectUrl(value: string, previous: string[]): string[] {
  return [...previous, ...value.split(",").map((item) => item.trim()).filter(Boolean)];
}

function printExternalLinkSummary(result: Awaited<ReturnType<typeof extractExternalLinks>>, dir: string): void {
  const totalOccurrences = result.records.reduce((sum, record) => sum + record.count, 0);
  const domainCounts = new Map<string, number>();
  for (const record of result.records) {
    domainCounts.set(record.domain, (domainCounts.get(record.domain) ?? 0) + record.count);
  }
  console.log(`External links: ${result.totalUrls} unique URLs, ${totalOccurrences} total occurrences`);
  console.log(`External domains: ${result.totalDomains}`);
  const topDomains = [...domainCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
  if (topDomains.length > 0) {
    console.log("Top domains:");
    for (const [domain, count] of topDomains) {
      console.log(`  ${domain}: ${count}`);
    }
  }
  console.log(`Reports: ${path.join(dir, "_reports")}`);
}

async function runExtract(options: any): Promise<void> {
  const config = await loadConfig(options.config);
  const outputDirectory = options.directory ?? config.outputDirectory;
  const sites = await offlineSitesFromInputs(options.site, options.file);
  let totalUrls = 0;
  let totalOccurrences = 0;
  const domains = new Map<string, number>();

  for (const site of sites) {
    const dir = siteDir(outputDirectory, site);
    const result = await extractExternalLinks(dir, domainFromSite(site), {
      includeFormActions: options.includeForms ?? config.includeFormActions,
      includeAreaHrefs: options.includeAreas ?? config.includeAreaHrefs,
      skipDomains: config.skipDomains,
      writeReports: true
    });
    console.log(`\n[${domainFromSite(site)}]`);
    printExternalLinkSummary(result, dir);
    totalUrls += result.totalUrls;
    totalOccurrences += result.records.reduce((sum, record) => sum + record.count, 0);
    for (const record of result.records) {
      domains.set(record.domain, (domains.get(record.domain) ?? 0) + record.count);
    }
  }

  if (sites.length > 1) {
    console.log("\nAll sites summary:");
    console.log(`Sites scanned: ${sites.length}`);
    console.log(`External links: ${totalUrls} unique URL records, ${totalOccurrences} total occurrences`);
    console.log(`External domains: ${domains.size}`);
  }
}

async function runReplace(options: any): Promise<void> {
  const urls = options.url as string[];
  if (urls.length === 0) {
    throw new Error("Pass at least one --url.");
  }
  const config = await loadConfig(options.config);
  const outputDirectory = options.directory ?? config.outputDirectory;
  const sites = await offlineSitesFromInputs(options.site, options.file);
  const mode = options.execute ? "changed" : "would change";
  const source = urls.length > 1 ? "random URL list" : urls[0];
  let totalReplacements = 0;
  let totalFiles = 0;

  for (const site of sites) {
    const dir = siteDir(outputDirectory, site);
    const result = await replaceExternalLinks(dir, domainFromSite(site), {
      replacementUrl: urls[0],
      replacementUrls: urls.length > 1 ? urls : undefined,
      replacementRules: config.replacementRules,
      execute: Boolean(options.execute),
      includeDomains: options.includeDomain ?? [],
      skipDomains: [...config.skipDomains, ...(options.skipDomain ?? [])],
      includeFormActions: config.includeFormActions,
      includeAreaHrefs: config.includeAreaHrefs
    });
    await writeJsonReport(dir, options.execute ? "replacement-execute" : "replacement-dry-run", result);
    totalReplacements += result.totalReplacements;
    totalFiles += result.filesChanged;
    console.log(`${dir}: ${mode} ${result.totalReplacements} external navigation links in ${result.filesChanged} files`);
    if (result.backupDirectory) {
      console.log(`Backups: ${result.backupDirectory}`);
    }
  }

  console.log(`Replacement source: ${source}`);
  if (sites.length > 1) {
    console.log(`All sites summary: ${mode} ${totalReplacements} links in ${totalFiles} files across ${sites.length} sites`);
  }
}

const program = new Command();

program
  .name("offline-copier")
  .description("Crawlee-powered offline website copier with external link replacement.")
  .version("0.1.0");

program
  .command("copy")
  .option("--site <url>", "Single site URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--force-rendering <type>", "Force rendering type: ssr, csr, or hybrid")
  .option("--resume", "Resume from saved crawl state and skip completed work")
  .action(async (options) => {
    const config = await configWithInputs(options.config, options.site, options.file);
    for (const site of config.sites) {
      const result = await crawlSite(config, site, { forceRendering: options.forceRendering, resume: Boolean(options.resume) });
      console.log(`${result.domain}: saved ${result.pagesSaved} pages, ${result.assetsDownloaded} assets to ${siteDir(config.outputDirectory, site)}`);
      if (result.resumed) {
        console.log(`Resume skipped ${result.pagesSkippedByResume} completed pages and ${result.assetsSkippedByResume} completed assets.`);
      }
    }
  });

program
  .command("extract")
  .option("--site <domain>", "Site domain or URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .option("--include-forms", "Include form action links")
  .option("--include-areas", "Include area href links")
  .action(runExtract);

program
  .command("extract-external")
  .option("--site <domain>", "Site domain or URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .option("--include-forms", "Include form action links")
  .option("--include-areas", "Include area href links")
  .action(runExtract);

program
  .command("replace")
  .option("--site <domain>", "Site domain or URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--url <url>", "Replacement URL. Repeat --url or use commas for a random list", collectUrl, [])
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .option("--execute", "Modify files; default is dry-run")
  .option("--include-domain <domain...>", "Only replace these external domains")
  .option("--skip-domain <domain...>", "Skip these external domains")
  .action(runReplace);

program
  .command("change-url")
  .option("--site <domain>", "Site domain or URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--url <url>", "Replacement URL. Repeat --url or use commas for a random list", collectUrl, [])
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .option("--execute", "Modify files; default is dry-run")
  .option("--include-domain <domain...>", "Only replace these external domains")
  .option("--skip-domain <domain...>", "Skip these external domains")
  .action(runReplace);

program
  .command("detect-rendering")
  .requiredOption("--site <url>", "Site URL to classify")
  .option("--config <path>", "Config path", "crawler.config.json")
  .action(async (options) => {
    const config = await loadConfig(options.config);
    const report = await detectRendering(options.site, config.outputDirectory, config.timeoutMs);
    console.log(JSON.stringify(report, null, 2));
  });

program
  .command("crawl")
  .option("--site <url>", "Single site URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--force-rendering <type>", "Force rendering type: ssr, csr, or hybrid")
  .option("--resume", "Resume from saved crawl state and skip completed work")
  .action(async (options) => {
    const config = await configWithInputs(options.config, options.site, options.file);
    for (const site of config.sites) {
      const result = await crawlSite(config, site, { forceRendering: options.forceRendering, resume: Boolean(options.resume) });
      console.log(JSON.stringify(result, null, 2));
    }
  });

program
  .command("extract-external-links")
  .option("--site <domain>", "Site domain or URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .option("--include-forms", "Include form action links")
  .option("--include-areas", "Include area href links")
  .action(runExtract);

program
  .command("replace-external-links")
  .option("--site <domain>", "Site domain or URL")
  .option("--file <path>", "Text file with one URL per line")
  .option("--url <url>", "Replacement URL", collectUrl, [])
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .option("--execute", "Modify files; default is dry-run")
  .option("--include-domain <domain...>", "Only replace these external domains")
  .option("--skip-domain <domain...>", "Skip these external domains")
  .action(runReplace);

program
  .command("verify-offline")
  .requiredOption("--site <domain>", "Site domain or URL")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .action(async (options) => {
    const config = await loadConfig(options.config);
    const outputDirectory = options.directory ?? config.outputDirectory;
    const result = await verifyOfflineSite(siteDir(outputDirectory, options.site), true);
    console.log(JSON.stringify(result, null, 2));
    process.exitCode = result.ok ? 0 : 2;
  });

program
  .command("report")
  .requiredOption("--site <domain>", "Site domain or URL")
  .option("--config <path>", "Config path", "crawler.config.json")
  .option("--directory <path>", "Override output directory")
  .action(async (options) => {
    const config = await loadConfig(options.config);
    const outputDirectory = options.directory ?? config.outputDirectory;
    const dir = siteDir(outputDirectory, options.site);
    const report = {
      crawl: await readJsonReport(dir, "crawl-summary"),
      rendering: await readJsonReport(dir, "rendering"),
      verification: await readJsonReport(dir, "verification"),
      externalLinks: await readJsonReport(dir, "external-links")
    };
    console.log(JSON.stringify(report, null, 2));
  });

program.parseAsync().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
});
