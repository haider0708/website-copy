from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

import httpx
from selectolax.parser import HTMLParser

from python_async_copier.crawler.browser_pool import BrowserPool
from python_async_copier.rewrite.url_normalizer import domain_of


FRAMEWORK_MARKERS = {
    "next": "__NEXT_DATA__",
    "nuxt": "__NUXT__",
    "gatsby": "___gatsby",
    "vite-react": "__vite_plugin_react_preamble_installed__",
    "angular": "ng-version",
    "svelte": "__svelte",
}


@dataclass
class PageSignals:
    text_length: int
    link_count: int
    dom_node_count: int
    image_count: int
    script_count: int
    stylesheet_count: int
    script_weight: int
    framework_markers: list[str] = field(default_factory=list)
    app_shell_markers: list[str] = field(default_factory=list)


@dataclass
class RenderingReport:
    url: str
    domain: str
    rendering_type: str
    score: int
    reasons: list[str]
    raw: PageSignals
    rendered: PageSignals | None = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> dict:
        return asdict(self)


def analyze_html(html: str) -> PageSignals:
    tree = HTMLParser(html)
    text = (tree.body.text(separator=" ") if tree.body else tree.text(separator=" ")).strip()
    scripts = tree.css("script")
    framework_markers = [name for name, marker in FRAMEWORK_MARKERS.items() if marker in html]
    app_shell_markers: list[str] = []
    for selector in ("#root", "#app", "#__next", "[data-reactroot]"):
        node = tree.css_first(selector)
        if node and len(node.text(strip=True)) < 80:
            app_shell_markers.append(selector)
    return PageSignals(
        text_length=len(" ".join(text.split())),
        link_count=len(tree.css("a[href]")),
        dom_node_count=len(tree.css("*")),
        image_count=len(tree.css("img[src]")),
        script_count=len(scripts),
        stylesheet_count=len(tree.css('link[rel="stylesheet"]')),
        script_weight=sum(len(script.attributes.get("src", "")) * 10 + len(script.text()) for script in scripts),
        framework_markers=framework_markers,
        app_shell_markers=app_shell_markers,
    )


def classify_signals(url: str, raw: PageSignals) -> RenderingReport:
    reasons: list[str] = []
    score = 0
    if raw.text_length > 500 or raw.link_count >= 10 or raw.dom_node_count >= 60:
        score -= 3
        reasons.append("raw-html-has-meaningful-content")
    if raw.app_shell_markers:
        score += 3
        reasons.append("app-shell-detected")
    if raw.framework_markers:
        score += 2
        reasons.append(f"framework-markers:{','.join(raw.framework_markers)}")
    if raw.text_length < 250 and raw.script_count > 0:
        score += 1
        reasons.append("low-text-with-scripts")
    rendering_type = "csr" if score >= 3 else "ssr" if score <= -2 else "hybrid"
    return RenderingReport(url=url, domain=domain_of(url), rendering_type=rendering_type, score=score, reasons=reasons, raw=raw)


def compare_raw_and_rendered(url: str, raw: PageSignals, rendered: PageSignals) -> RenderingReport:
    report = classify_signals(url, raw)
    score = report.score
    reasons = list(report.reasons)
    if rendered.text_length - raw.text_length > 500 or rendered.link_count - raw.link_count >= 5 or rendered.dom_node_count > raw.dom_node_count * 2:
        score += 3
        reasons.append("rendered-dom-grew-significantly")
    return RenderingReport(
        url=url,
        domain=domain_of(url),
        rendering_type="hybrid" if score >= 5 else report.rendering_type,
        score=score,
        reasons=reasons,
        raw=raw,
        rendered=rendered,
    )


async def detect_rendering(url: str, timeout_seconds: float = 30) -> RenderingReport:
    async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
    final_url = str(response.url)
    raw = analyze_html(response.text)
    report = classify_signals(final_url, raw)
    if report.rendering_type != "hybrid":
        return report
    pool = BrowserPool(concurrency=1, timeout_seconds=timeout_seconds)
    try:
        rendered_html = await pool.render_html(final_url)
        return compare_raw_and_rendered(final_url, raw, analyze_html(rendered_html))
    except Exception:
        report.reasons.append("playwright-render-unavailable")
        return report
    finally:
        await pool.close()
