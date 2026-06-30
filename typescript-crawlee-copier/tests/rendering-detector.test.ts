import { describe, expect, test } from "vitest";
import { analyzeHtml, classifySignals, compareRawAndRenderedSignals } from "../src/crawler/rendering-detector.js";

describe("rendering detector heuristics", () => {
  test("classifies content-rich HTML as SSR", () => {
    const html = `<html><body><main><a href="/a">A</a>${"<p>Useful content here.</p>".repeat(80)}</main></body></html>`;
    const report = classifySignals("https://example.com", analyzeHtml(html));

    expect(report.type).toBe("ssr");
    expect(report.reason).toContain("raw-html-has-meaningful-content");
  });

  test("classifies app-shell HTML as CSR", () => {
    const html = `<html><body><div id="root"></div><script src="/assets/main.js"></script><script>window.__vite_plugin_react_preamble_installed__=true</script></body></html>`;
    const report = classifySignals("https://example.com", analyzeHtml(html));

    expect(report.type).toBe("csr");
    expect(report.reason).toContain("app-shell-detected");
  });

  test("uses rendered growth to classify hybrid pages", () => {
    const raw = analyzeHtml(`<html><body><div id="app"></div><script src="/app.js"></script></body></html>`);
    const rendered = analyzeHtml(`<html><body><div id="app"><a href="/a">A</a>${"<p>Rendered content.</p>".repeat(40)}</div></body></html>`);

    expect(compareRawAndRenderedSignals("https://example.com", raw, rendered).type).toBe("hybrid");
  });
});
