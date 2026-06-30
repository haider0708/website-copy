from __future__ import annotations

from pathlib import Path

from python_async_copier.config import CrawlerConfig


def read_sites_file(path: str | Path) -> list[str]:
    raw_sites = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        raw_sites.append(clean)
    if not raw_sites:
        raise ValueError(f"site file has no URLs: {path}")
    return CrawlerConfig(sites=raw_sites).sites


def domains_from_sites(sites: list[str]) -> list[str]:
    return [site for site in sites]
