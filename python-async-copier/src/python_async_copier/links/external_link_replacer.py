from __future__ import annotations

import shutil
import random
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from selectolax.parser import HTMLParser, Node

from python_async_copier.rewrite.url_normalizer import absolute_url, bare_domain, domain_of, is_skippable, same_domain
from python_async_copier.storage.file_walk import html_files


@dataclass
class ReplacementRule:
    domains: list[str] = field(default_factory=list)
    skip_domains: list[str] = field(default_factory=list)
    replacement_url: str | None = None


@dataclass
class ReplacementChange:
    file: str
    original_url: str
    replacement_url: str
    link_type: str


@dataclass
class ReplacementResult:
    total_replacements: int
    files_changed: int
    changes: list[ReplacementChange] = field(default_factory=list)
    backup_directory: Path | None = None


def _set_attr(node: Node, attr: str, value: str) -> None:
    node.attrs[attr] = value


def _selectors(include_form_actions: bool, include_area_hrefs: bool) -> list[tuple[str, str, str]]:
    selectors = [("a[href]", "href", "anchor")]
    if include_form_actions:
        selectors.append(("form[action]", "action", "form"))
    if include_area_hrefs:
        selectors.append(("area[href]", "href", "area"))
    return selectors


def _replacement_for(
    domain: str,
    fallback_url: str,
    *,
    include_domains: set[str],
    skip_domains: set[str],
    replacement_rules: list[ReplacementRule],
    replacement_urls: list[str],
    rng: random.Random,
) -> str | None:
    bare = bare_domain(domain)
    if bare in skip_domains:
        return None
    if include_domains and bare not in include_domains:
        return None
    for rule in replacement_rules:
        rule_skips = {bare_domain(item) for item in rule.skip_domains}
        if bare in rule_skips:
            return None
        rule_domains = {bare_domain(item) for item in rule.domains}
        if not rule_domains or bare in rule_domains:
            return rule.replacement_url or fallback_url
    return rng.choice(replacement_urls) if replacement_urls else fallback_url


def _validate_replacement_urls(urls: list[str]) -> None:
    if not urls:
        raise ValueError("at least one replacement URL is required")
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"invalid replacement URL: {url}")


def replace_external_links(
    root: str | Path,
    website_domain: str,
    replacement_url: str,
    *,
    execute: bool = False,
    include_domains: list[str] | tuple[str, ...] | None = None,
    skip_domains: list[str] | tuple[str, ...] | None = None,
    replacement_rules: list[ReplacementRule] | None = None,
    replacement_urls: list[str] | tuple[str, ...] | None = None,
    random_seed: int | None = None,
    include_form_actions: bool = False,
    include_area_hrefs: bool = False,
) -> ReplacementResult:
    root_path = Path(root)
    include = {bare_domain(item) for item in include_domains or []}
    skip = {bare_domain(item) for item in skip_domains or []}
    rules = replacement_rules or []
    random_choices = list(replacement_urls or [])
    _validate_replacement_urls(random_choices or [replacement_url])
    rng = random.Random(random_seed)
    source_base = f"https://{bare_domain(website_domain)}"
    changes: list[ReplacementChange] = []
    changed_files: dict[Path, str] = {}

    for html_path in html_files(root_path):
        original = html_path.read_text(encoding="utf-8", errors="ignore")
        tree = HTMLParser(original)
        rel_file = html_path.relative_to(root_path).as_posix()
        file_changed = False
        for selector, attr, link_type in _selectors(include_form_actions, include_area_hrefs):
            for node in tree.css(selector):
                raw = node.attributes.get(attr)
                if not raw or is_skippable(raw) or not raw.startswith(("http://", "https://", "//")):
                    continue
                url = absolute_url(raw, source_base)
                if same_domain(url, website_domain):
                    continue
                domain = domain_of(url)
                replacement = _replacement_for(
                    domain,
                    replacement_url,
                    include_domains=include,
                    skip_domains=skip,
                    replacement_rules=rules,
                    replacement_urls=random_choices,
                    rng=rng,
                )
                if not replacement:
                    continue
                changes.append(
                    ReplacementChange(
                        file=rel_file,
                        original_url=url,
                        replacement_url=replacement,
                        link_type=link_type,
                    )
                )
                if execute:
                    _set_attr(node, attr, replacement)
                    file_changed = True
        if execute and file_changed:
            changed_files[html_path] = tree.html

    backup_dir: Path | None = None
    if execute and changed_files:
        backup_dir = root_path / "_backups" / f"replace-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
        for html_path, new_html in changed_files.items():
            relative = html_path.relative_to(root_path)
            backup_path = backup_dir / relative
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(html_path, backup_path)
            html_path.write_text(new_html, encoding="utf-8")

    return ReplacementResult(
        total_replacements=len(changes),
        files_changed=len({change.file for change in changes}) if not execute else len(changed_files),
        changes=changes,
        backup_directory=backup_dir,
    )
