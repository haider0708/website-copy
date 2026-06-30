import crypto from "node:crypto";
import path from "node:path";
import { domainOf } from "../rewrite/url-normalizer.js";

const SAFE_COMPONENT_RE = /[<>:"|?*\x00-\x1f]/g;
const HTML_EXTENSIONS = new Set([".html", ".htm", ".php", ".asp", ".aspx", ".jsp", ".shtml"]);

export interface PathMapOptions {
  asCdn?: boolean;
}

function sanitize(component: string): string {
  const cleaned = component.replace(SAFE_COMPONENT_RE, "_");
  if (cleaned.length <= 200) {
    return cleaned;
  }
  const ext = path.extname(cleaned);
  return `${cleaned.slice(0, 200 - ext.length)}${ext}`;
}

function hashQuery(search: string): string {
  return crypto.createHash("md5").update(search.startsWith("?") ? search.slice(1) : search).digest("hex").slice(0, 8);
}

function appendQueryHash(filePath: string, search: string): string {
  if (!search) {
    return filePath;
  }
  const ext = path.extname(filePath);
  const stem = ext ? filePath.slice(0, -ext.length) : filePath;
  return `${stem}_${hashQuery(search)}${ext}`;
}

export class PathMapper {
  readonly outputDirectory: string;
  readonly siteUrl: string;
  readonly domain: string;
  readonly siteRoot: string;

  constructor(outputDirectory: string, siteUrl: string) {
    this.outputDirectory = path.resolve(outputDirectory);
    this.siteUrl = siteUrl;
    this.domain = domainOf(siteUrl);
    this.siteRoot = path.join(this.outputDirectory, this.domain);
  }

  localPathForUrl(rawUrl: string, options: PathMapOptions = {}): string {
    const url = new URL(rawUrl);
    const root = options.asCdn ? path.join(this.siteRoot, "_cdn", sanitize(url.hostname.toLowerCase())) : this.siteRoot;
    let pathname = decodeURIComponent(url.pathname).replace(/^\/+/, "");

    if (!pathname || pathname.endsWith("/")) {
      pathname = path.join(pathname, "index.html");
    }

    const ext = path.extname(pathname);
    if (!options.asCdn && !ext) {
      pathname = `${pathname}.html`;
    }
    if (options.asCdn && !ext && !HTML_EXTENSIONS.has(ext)) {
      pathname = pathname || "index";
    }

    pathname = appendQueryHash(pathname, url.search);
    const parts = pathname.split(/[\\/]+/).filter(Boolean).map(sanitize);
    return path.join(root, ...parts);
  }

  relativeFrom(fromFile: string, toFile: string): string {
    const rel = path.relative(path.dirname(fromFile), toFile).replaceAll("\\", "/");
    return rel || path.basename(toFile);
  }

  isHtmlLike(rawUrl: string): boolean {
    const url = new URL(rawUrl);
    const ext = path.extname(url.pathname).toLowerCase();
    return !ext || HTML_EXTENSIONS.has(ext) || url.pathname.endsWith("/");
  }
}
