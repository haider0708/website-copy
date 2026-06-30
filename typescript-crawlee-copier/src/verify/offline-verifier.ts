import { access, mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import * as cheerio from "cheerio";
import { isSkippableUrl } from "../rewrite/url-normalizer.js";
import { isHtmlFile, listFiles } from "../storage/file-walk.js";

export interface MissingReference {
  file: string;
  reference: string;
}

export interface OfflineVerificationResult {
  ok: boolean;
  missingResources: MissingReference[];
  brokenLocalLinks: MissingReference[];
  unresolvedExternalResources: MissingReference[];
}

async function exists(filePath: string): Promise<boolean> {
  try {
    await access(filePath);
    return true;
  } catch {
    return false;
  }
}

function isExternal(raw: string): boolean {
  return /^https?:\/\//i.test(raw) || raw.startsWith("//");
}

function resolveLocal(filePath: string, reference: string): string {
  return path.resolve(path.dirname(filePath), reference.split("#")[0].split("?")[0]);
}

export async function verifyOfflineSite(siteDir: string, writeReport = false): Promise<OfflineVerificationResult> {
  const missingResources: MissingReference[] = [];
  const brokenLocalLinks: MissingReference[] = [];
  const unresolvedExternalResources: MissingReference[] = [];
  const files = await listFiles(siteDir, isHtmlFile);

  for (const file of files) {
    const $ = cheerio.load(await import("node:fs/promises").then((fs) => fs.readFile(file, "utf8")));
    const resourceRefs: string[] = [];
    const linkRefs: string[] = [];

    for (const [selector, attr] of [
      ["img[src]", "src"],
      ["script[src]", "src"],
      ["link[href]", "href"],
      ["source[src]", "src"],
      ["video[src]", "src"],
      ["audio[src]", "src"],
      ["iframe[src]", "src"]
    ] as const) {
      $(selector).each((_, el) => {
        const ref = $(el).attr(attr);
        if (ref) {
          resourceRefs.push(ref);
        }
      });
    }
    $("a[href]").each((_, el) => {
      const ref = $(el).attr("href");
      if (ref) {
        linkRefs.push(ref);
      }
    });

    for (const ref of resourceRefs) {
      if (isSkippableUrl(ref)) {
        continue;
      }
      if (isExternal(ref)) {
        unresolvedExternalResources.push({ file, reference: ref });
      } else if (!(await exists(resolveLocal(file, ref)))) {
        missingResources.push({ file, reference: ref });
      }
    }

    for (const ref of linkRefs) {
      if (isSkippableUrl(ref) || isExternal(ref)) {
        continue;
      }
      if (!(await exists(resolveLocal(file, ref)))) {
        brokenLocalLinks.push({ file, reference: ref });
      }
    }
  }

  const result = {
    ok: missingResources.length === 0 && brokenLocalLinks.length === 0 && unresolvedExternalResources.length === 0,
    missingResources,
    brokenLocalLinks,
    unresolvedExternalResources
  };

  if (writeReport) {
    const reportDir = path.join(siteDir, "_reports");
    await mkdir(reportDir, { recursive: true });
    await writeFile(path.join(reportDir, "verification.json"), JSON.stringify(result, null, 2), "utf8");
  }

  return result;
}
