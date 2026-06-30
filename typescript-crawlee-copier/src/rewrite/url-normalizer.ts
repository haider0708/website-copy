const SKIP_SCHEMES = ["data:", "javascript:", "mailto:", "tel:", "blob:", "about:", "ws:", "wss:"];

export function isSkippableUrl(raw: string | undefined | null): boolean {
  if (!raw) {
    return true;
  }
  const lower = raw.trim().toLowerCase();
  return lower.startsWith("#") || SKIP_SCHEMES.some((scheme) => lower.startsWith(scheme));
}

export function makeAbsoluteUrl(raw: string, baseUrl: string): string {
  if (raw.startsWith("//")) {
    return `https:${raw}`;
  }
  return new URL(raw, baseUrl).toString();
}

export function normalizeUrl(raw: string, baseUrl?: string): string {
  const url = baseUrl ? new URL(makeAbsoluteUrl(raw, baseUrl)) : new URL(raw);
  url.protocol = url.protocol.toLowerCase();
  url.hostname = url.hostname.toLowerCase();
  url.hash = "";
  while (url.pathname.includes("//")) {
    url.pathname = url.pathname.replaceAll("//", "/");
  }
  return url.toString();
}

export function domainOf(raw: string): string {
  return new URL(raw).hostname.toLowerCase();
}

export function bareDomain(rawOrDomain: string): string {
  const domain = rawOrDomain.includes("://") ? domainOf(rawOrDomain) : rawOrDomain.toLowerCase();
  return domain.startsWith("www.") ? domain.slice(4) : domain;
}

export function sameDomain(url: string, baseUrl: string): boolean {
  return bareDomain(url) === bareDomain(baseUrl);
}

export function isHttpUrl(raw: string): boolean {
  return /^https?:\/\//i.test(raw);
}
