import type { CrawlerConfig } from "../types/index.js";

interface Rule {
  kind: "allow" | "disallow";
  path: string;
}

export interface RobotsGate {
  isAllowed(url: string): boolean;
}

export function parseRobotsTxt(content: string): RobotsGate {
  const rules: Rule[] = [];
  let applies = false;

  for (const rawLine of content.split(/\r?\n/)) {
    const line = rawLine.split("#")[0].trim();
    if (!line) {
      continue;
    }
    const [rawKey, ...rest] = line.split(":");
    const key = rawKey.trim().toLowerCase();
    const value = rest.join(":").trim();

    if (key === "user-agent") {
      applies = value === "*";
      continue;
    }
    if (!applies) {
      continue;
    }
    if ((key === "allow" || key === "disallow") && value) {
      rules.push({ kind: key, path: value });
    }
  }

  return {
    isAllowed(url: string): boolean {
      const pathname = new URL(url).pathname;
      const matching = rules
        .filter((rule) => pathname.startsWith(rule.path))
        .sort((a, b) => b.path.length - a.path.length);
      if (matching.length === 0) {
        return true;
      }
      return matching[0].kind === "allow";
    }
  };
}

export async function loadRobotsGate(config: CrawlerConfig, siteUrl: string): Promise<RobotsGate> {
  if (config.robotsPolicy === "ignore") {
    return { isAllowed: () => true };
  }
  try {
    const origin = new URL(siteUrl).origin;
    const response = await fetch(`${origin}/robots.txt`, {
      headers: { "user-agent": config.userAgent },
      signal: AbortSignal.timeout(config.timeoutMs)
    });
    if (!response.ok) {
      return { isAllowed: () => true };
    }
    return parseRobotsTxt(await response.text());
  } catch {
    return { isAllowed: () => true };
  }
}
