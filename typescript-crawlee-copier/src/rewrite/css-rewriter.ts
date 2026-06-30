import path from "node:path";
import postcss from "postcss";
import valueParser from "postcss-value-parser";
import { PathMapper } from "../downloader/path-mapper.js";
import { isSkippableUrl, makeAbsoluteUrl, normalizeUrl, sameDomain } from "./url-normalizer.js";

export interface CssRewriteInput {
  css: string;
  cssUrl: string;
  cssLocalPath: string;
  mapper: PathMapper;
  downloadExternalAssets: boolean;
}

export interface CssRewriteResult {
  css: string;
  assetUrls: string[];
  localAssetPaths: string[];
}

function mapCssAsset(raw: string, input: CssRewriteInput): { url: string; localPath: string; relative: string } | undefined {
  if (isSkippableUrl(raw)) {
    return undefined;
  }
  const absolute = normalizeUrl(makeAbsoluteUrl(raw, input.cssUrl));
  const isInternal = sameDomain(absolute, input.mapper.siteUrl);
  if (!isInternal && !input.downloadExternalAssets) {
    return undefined;
  }
  const localPath = input.mapper.localPathForUrl(absolute, { asCdn: !isInternal });
  return {
    url: absolute,
    localPath,
    relative: input.mapper.relativeFrom(input.cssLocalPath, localPath)
  };
}

export async function rewriteCss(input: CssRewriteInput): Promise<CssRewriteResult> {
  const root = postcss.parse(input.css, { from: input.cssUrl });
  const assetUrls = new Set<string>();
  const localAssetPaths = new Set<string>();

  root.walkAtRules("import", (rule) => {
    const parsed = valueParser(rule.params);
    let replaced = false;
    parsed.walk((node) => {
      const isImportString = node.type === "string";
      const isImportUrl = node.type === "function" && node.value.toLowerCase() === "url" && node.nodes[0];
      if (!isImportString && !isImportUrl) {
        return;
      }
      const raw = isImportString ? node.value : valueParser.stringify(node.nodes);
      const mapped = mapCssAsset(raw, input);
      if (!mapped) {
        return;
      }
      assetUrls.add(mapped.url);
      localAssetPaths.add(mapped.localPath);
      if (isImportString) {
        node.value = mapped.relative;
      } else {
        node.nodes = [{ type: "string", value: mapped.relative, quote: '"' } as any];
      }
      replaced = true;
    });
    if (replaced) {
      rule.params = parsed.toString();
    }
  });

  root.walkDecls((decl) => {
    if (!decl.value.includes("url(")) {
      return;
    }
    const parsed = valueParser(decl.value);
    parsed.walk((node) => {
      if (node.type !== "function" || node.value.toLowerCase() !== "url") {
        return;
      }
      const raw = valueParser.stringify(node.nodes).trim().replace(/^['"]|['"]$/g, "");
      const mapped = mapCssAsset(raw, input);
      if (!mapped) {
        return;
      }
      assetUrls.add(mapped.url);
      localAssetPaths.add(mapped.localPath);
      node.nodes = [{ type: "string", value: mapped.relative, quote: '"' } as any];
    });
    decl.value = parsed.toString();
  });

  return {
    css: root.toString(),
    assetUrls: [...assetUrls],
    localAssetPaths: [...localAssetPaths].map((p) => path.resolve(p))
  };
}
