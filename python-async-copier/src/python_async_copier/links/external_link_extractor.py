from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from selectolax.parser import HTMLParser

from python_async_copier.reports.reporter import write_json, write_lines
from python_async_copier.rewrite.url_normalizer import absolute_url, bare_domain, domain_of, is_skippable, same_domain
from python_async_copier.storage.file_walk import html_files


@dataclass
class ExternalLinkRecord:
    url: str
    domain: str
    type: str
    files: list[str] = field(default_factory=list)
    count: int = 0


@dataclass
class ExternalLinksResult:
    records: list[ExternalLinkRecord]
    report_directory: Path | None = None


def _navigation_selectors(include_form_actions: bool, include_area_hrefs: bool) -> list[tuple[str, str, str]]:
    selectors = [("a[href]", "href", "anchor")]
    if include_form_actions:
        selectors.append(("form[action]", "action", "form"))
    if include_area_hrefs:
        selectors.append(("area[href]", "href", "area"))
    return selectors


def _external_url(raw: str, source_base: str, website_domain: str) -> str | None:
    if is_skippable(raw):
        return None
    if not raw.startswith(("http://", "https://", "//")):
        return None
    url = absolute_url(raw, source_base)
    if same_domain(url, website_domain):
        return None
    return url


def extract_external_links(
    root: str | Path,
    website_domain: str,
    *,
    include_form_actions: bool = False,
    include_area_hrefs: bool = False,
    skip_domains: list[str] | tuple[str, ...] = (),
    write_reports: bool = False,
) -> ExternalLinksResult:
    root_path = Path(root)
    source_base = f"https://{bare_domain(website_domain)}"
    skipped = {bare_domain(domain) for domain in skip_domains}
    records: dict[tuple[str, str], ExternalLinkRecord] = {}

    for html_path in html_files(root_path):
        html = html_path.read_text(encoding="utf-8", errors="ignore")
        tree = HTMLParser(html)
        rel_file = html_path.relative_to(root_path).as_posix()
        for selector, attr, link_type in _navigation_selectors(include_form_actions, include_area_hrefs):
            for node in tree.css(selector):
                raw = node.attributes.get(attr)
                url = _external_url(raw or "", source_base, website_domain)
                if not url:
                    continue
                domain = domain_of(url)
                if bare_domain(domain) in skipped:
                    continue
                key = (url, link_type)
                if key not in records:
                    records[key] = ExternalLinkRecord(url=url, domain=domain, type=link_type)
                records[key].count += 1
                if rel_file not in records[key].files:
                    records[key].files.append(rel_file)

    result = ExternalLinksResult(records=sorted(records.values(), key=lambda item: (item.domain, item.url, item.type)))
    if write_reports:
        report_dir = root_path / "_reports"
        result.report_directory = report_dir
        write_json(report_dir / "external-links.json", result.records)
        write_lines(report_dir / "external-links.txt", [record.url for record in result.records])
        write_lines(report_dir / "external-domains.txt", sorted({record.domain for record in result.records}))
    return result
