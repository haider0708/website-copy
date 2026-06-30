from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

from selectolax.parser import HTMLParser

from python_async_copier.reports.reporter import write_json, write_lines
from python_async_copier.rewrite.url_normalizer import is_skippable
from python_async_copier.storage.file_walk import html_files


RESOURCE_SELECTORS = [
    ("img[src]", "src"),
    ("script[src]", "src"),
    ("link[href]", "href"),
    ("source[src]", "src"),
    ("video[src]", "src"),
    ("video[poster]", "poster"),
    ("audio[src]", "src"),
    ("object[data]", "data"),
    ("embed[src]", "src"),
    ("input[src]", "src"),
    ("iframe[src]", "src"),
]


@dataclass
class VerificationIssue:
    file: str
    url: str
    reason: str


@dataclass
class VerificationResult:
    ok: bool
    missing_resources: list[VerificationIssue] = field(default_factory=list)
    broken_local_links: list[VerificationIssue] = field(default_factory=list)
    unresolved_external_resources: list[VerificationIssue] = field(default_factory=list)
    report_directory: Path | None = None


def _is_external(raw: str) -> bool:
    return raw.startswith(("http://", "https://", "//"))


def _resolve_local(source: Path, raw: str, root: Path) -> Path | None:
    if is_skippable(raw) or _is_external(raw):
        return None
    parsed = urlparse(raw)
    local = unquote(parsed.path)
    if not local:
        return None
    base = root if local.startswith("/") else source.parent
    return (base / local.lstrip("/")).resolve()


def _under_root(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root.resolve())
        return True
    except ValueError:
        return False


def verify_offline_site(root: str | Path, *, write_report: bool = False) -> VerificationResult:
    root_path = Path(root).resolve()
    missing_resources: list[VerificationIssue] = []
    broken_links: list[VerificationIssue] = []
    external_resources: list[VerificationIssue] = []

    for html_path in html_files(root_path):
        html = html_path.read_text(encoding="utf-8", errors="ignore")
        tree = HTMLParser(html)
        rel_file = html_path.relative_to(root_path).as_posix()
        for selector, attr in RESOURCE_SELECTORS:
            for node in tree.css(selector):
                raw = node.attributes.get(attr)
                if not raw or is_skippable(raw):
                    continue
                if _is_external(raw):
                    external_resources.append(VerificationIssue(rel_file, raw, "external-resource"))
                    continue
                target = _resolve_local(html_path, raw, root_path)
                if target and (not _under_root(target, root_path) or not target.exists()):
                    missing_resources.append(VerificationIssue(rel_file, raw, "missing-resource"))
        for node in tree.css("a[href], area[href]"):
            raw = node.attributes.get("href")
            if not raw or is_skippable(raw) or _is_external(raw):
                continue
            target = _resolve_local(html_path, raw, root_path)
            if target and (not _under_root(target, root_path) or not target.exists()):
                broken_links.append(VerificationIssue(rel_file, raw, "broken-local-link"))

    result = VerificationResult(
        ok=not missing_resources and not broken_links and not external_resources,
        missing_resources=missing_resources,
        broken_local_links=broken_links,
        unresolved_external_resources=external_resources,
    )
    if write_report:
        report_dir = root_path / "_reports"
        result.report_directory = report_dir
        write_json(report_dir / "verification.json", result)
        lines = []
        lines.extend(f"missing_resource {item.file} {item.url}" for item in missing_resources)
        lines.extend(f"broken_local_link {item.file} {item.url}" for item in broken_links)
        lines.extend(f"external_resource {item.file} {item.url}" for item in external_resources)
        write_lines(report_dir / "verification.txt", lines)
    return result
