from __future__ import annotations

from urllib.parse import urljoin, urlparse, urlunparse

SKIP_SCHEMES = ("data:", "javascript:", "mailto:", "tel:", "blob:", "about:", "ws:", "wss:")


def is_skippable(raw: str | None) -> bool:
    if not raw:
        return True
    lower = raw.strip().lower()
    return lower.startswith("#") or lower.startswith(SKIP_SCHEMES)


def absolute_url(raw: str, base_url: str) -> str:
    if raw.startswith("//"):
        return f"https:{raw}"
    return urljoin(base_url, raw)


def normalize_url(raw: str, base_url: str | None = None) -> str:
    url = absolute_url(raw, base_url) if base_url else raw
    parsed = urlparse(url)
    path = parsed.path
    while "//" in path:
        path = path.replace("//", "/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", parsed.query, ""))


def domain_of(raw: str) -> str:
    return urlparse(raw).hostname.lower() if urlparse(raw).hostname else ""


def bare_domain(raw_or_domain: str) -> str:
    domain = domain_of(raw_or_domain) if "://" in raw_or_domain else raw_or_domain.lower()
    return domain[4:] if domain.startswith("www.") else domain


def same_domain(url: str, base_url: str) -> bool:
    return bare_domain(url) == bare_domain(base_url)
