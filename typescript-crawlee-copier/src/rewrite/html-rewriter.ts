import * as cheerio from "cheerio";
import { PathMapper } from "../downloader/path-mapper.js";
import type { RewriteResult } from "../types/index.js";
import { isSkippableUrl, makeAbsoluteUrl, normalizeUrl, sameDomain } from "./url-normalizer.js";

export interface HtmlRewriteInput {
  html: string;
  pageUrl: string;
  mapper: PathMapper;
  downloadExternalAssets: boolean;
}

const RESOURCE_ATTRS: Array<[string, string]> = [
  ["img", "src"],
  ["script", "src"],
  ["link", "href"],
  ["source", "src"],
  ["video", "src"],
  ["video", "poster"],
  ["audio", "src"],
  ["object", "data"],
  ["embed", "src"],
  ["input", "src"],
  ["iframe", "src"]
];

const META_MEDIA_PROPERTIES = new Set([
  "og:image",
  "og:image:url",
  "og:image:secure_url",
  "twitter:image",
  "og:video",
  "og:audio"
]);

function addAsset(
  raw: string,
  input: HtmlRewriteInput,
  pageLocalPath: string,
  assetUrls: Set<string>
): string | undefined {
  if (isSkippableUrl(raw)) {
    return undefined;
  }
  const absolute = normalizeUrl(makeAbsoluteUrl(raw, input.pageUrl));
  const internal = sameDomain(absolute, input.mapper.siteUrl);
  if (!internal && !input.downloadExternalAssets) {
    return undefined;
  }
  const localPath = input.mapper.localPathForUrl(absolute, { asCdn: !internal });
  assetUrls.add(absolute);
  return input.mapper.relativeFrom(pageLocalPath, localPath);
}

function addInternalPage(
  raw: string,
  input: HtmlRewriteInput,
  pageLocalPath: string,
  discoveredInternalUrls: Set<string>
): string | undefined {
  if (isSkippableUrl(raw)) {
    return undefined;
  }
  const absolute = normalizeUrl(makeAbsoluteUrl(raw, input.pageUrl));
  if (!sameDomain(absolute, input.mapper.siteUrl)) {
    return undefined;
  }
  discoveredInternalUrls.add(absolute);
  return input.mapper.relativeFrom(pageLocalPath, input.mapper.localPathForUrl(absolute));
}

export async function rewriteHtml(input: HtmlRewriteInput): Promise<RewriteResult> {
  const $ = cheerio.load(input.html);
  const pageLocalPath = input.mapper.localPathForUrl(input.pageUrl);
  const discoveredInternalUrls = new Set<string>();
  const assetUrls = new Set<string>();

  $("base").remove();

  for (const [selector, attr] of RESOURCE_ATTRS) {
    $(selector).each((_, el) => {
      const tag = $(el);
      const raw = tag.attr(attr);
      if (!raw) {
        return;
      }

      if (selector === "link") {
        const rel = (tag.attr("rel") ?? "").toLowerCase();
        if (["canonical", "alternate", "next", "prev"].includes(rel)) {
          const localPage = addInternalPage(raw, input, pageLocalPath, discoveredInternalUrls);
          if (localPage) {
            tag.attr(attr, localPage);
          }
          return;
        }
      }

      const relative = addAsset(raw, input, pageLocalPath, assetUrls);
      if (relative) {
        tag.attr(attr, relative);
      }
    });
  }

  for (const selector of ["a[href]", "form[action]", "area[href]"]) {
    const attr = selector.includes("action") ? "action" : "href";
    $(selector).each((_, el) => {
      const tag = $(el);
      const raw = tag.attr(attr);
      if (!raw) {
        return;
      }
      const relative = addInternalPage(raw, input, pageLocalPath, discoveredInternalUrls);
      if (relative) {
        tag.attr(attr, relative);
      }
    });
  }

  $("[srcset]").each((_, el) => {
    const tag = $(el);
    const rewritten = (tag.attr("srcset") ?? "")
      .split(",")
      .map((part) => {
        const tokens = part.trim().split(/\s+/);
        if (!tokens[0]) {
          return "";
        }
        const relative = addAsset(tokens[0], input, pageLocalPath, assetUrls);
        if (relative) {
          tokens[0] = relative;
        }
        return tokens.join(" ");
      })
      .filter(Boolean)
      .join(", ");
    tag.attr("srcset", rewritten);
  });

  $("meta[property], meta[name]").each((_, el) => {
    const tag = $(el);
    const key = (tag.attr("property") ?? tag.attr("name") ?? "").toLowerCase();
    if (!META_MEDIA_PROPERTIES.has(key) && key !== "msapplication-tileimage") {
      return;
    }
    const raw = tag.attr("content");
    if (!raw) {
      return;
    }
    const relative = addAsset(raw, input, pageLocalPath, assetUrls);
    if (relative) {
      tag.attr("content", relative);
    }
  });

  return {
    html: $.html(),
    discoveredInternalUrls: [...discoveredInternalUrls],
    assetUrls: [...assetUrls]
  };
}
