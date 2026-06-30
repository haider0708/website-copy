#!/usr/bin/env python3
"""
Website Cloner v4 — Stealth Crawler with Parallel Asset Downloads

Uses patchright (stealth Chromium) for HTML pages to bypass WAF/bot detection.
ThreadPoolExecutor for parallel static asset downloads (CSS, JS, images, fonts).
Rotating user agents, viewports, locales, and timezones per site.
Single browser worker + concurrent asset pool — fast and reliable.
"""

import os
import sys
import json
import time
import random
import hashlib
import logging
import re
import traceback
import threading
import warnings
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse, unquote, urlunparse
from pathlib import Path
from typing import Set, Dict, Optional, List, Tuple
from datetime import datetime
from collections import deque
from concurrent.futures import ThreadPoolExecutor, Future

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry as Urllib3Retry
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from tqdm import tqdm

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

try:
    from patchright.sync_api import sync_playwright as sync_patchright
    PATCHRIGHT_AVAILABLE = True
except ImportError:
    PATCHRIGHT_AVAILABLE = False

logger = logging.getLogger("crawler")

# ---------------------------------------------------------------------------
# Fingerprint pools
# ---------------------------------------------------------------------------

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
]

VIEWPORTS = [
    {"width": 1920, "height": 1080},
    {"width": 1366, "height": 768},
    {"width": 1536, "height": 864},
    {"width": 1440, "height": 900},
    {"width": 1680, "height": 1050},
]

LOCALES = ["en-US", "en-GB", "fr-FR"]
TIMEZONES = ["America/New_York", "Europe/London", "Europe/Paris", "America/Chicago"]

# ---------------------------------------------------------------------------
# Regex / constants
# ---------------------------------------------------------------------------

_SAFE_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
_CSS_URL_RE = re.compile(r'url\(\s*["\']?\s*([^"\')\s]+)\s*["\']?\s*\)', re.I)
_CSS_IMPORT_RE = re.compile(r'@import\s+["\']([^"\']+)["\']', re.I)
_META_REFRESH_RE = re.compile(r'url\s*=\s*["\']?([^"\';\s>]+)', re.I)
_MAX_COMPONENT = 200
_HTML_EXTENSIONS = frozenset({".html", ".htm", ".php", ".asp", ".aspx", ".jsp", ".shtml"})
_SKIP_SCHEMES = frozenset({"data:", "javascript:", "mailto:", "tel:", "blob:", "about:", "ws:", "wss:"})
_TEXT_EXTS = frozenset({".css", ".js", ".html", ".htm", ".svg", ".json", ".xml", ".txt", ".map"})

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def setup_logging(level: str = "INFO"):
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def sanitize(name: str) -> str:
    name = _SAFE_RE.sub("_", name)
    if len(name) > _MAX_COMPONENT:
        b, e = os.path.splitext(name)
        name = b[: _MAX_COMPONENT - len(e)] + e
    return name


def build_session(ua: str, max_retries: int = 3, pool: int = 30) -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "DNT": "1",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Sec-CH-UA": '"Chromium";v="124", "Not A(Brand";v="8"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Windows"',
        "Cache-Control": "max-age=0",
    })
    adapter = HTTPAdapter(
        max_retries=Urllib3Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
        ),
        pool_connections=pool,
        pool_maxsize=pool,
    )
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    return s


# ---------------------------------------------------------------------------
# Crawler
# ---------------------------------------------------------------------------


class WebsiteCrawler:
    def __init__(self, config_path: str = "config.json"):
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)

        self._ua = random.choice(USER_AGENTS)
        self.session = build_session(self._ua, self.config.get("max_retries", 3))
        self.timeout = self.config.get("timeout", 30)
        self.delay_min = self.config.get("delay_min", 1.0)
        self.delay_max = self.config.get("delay_max", 3.0)
        self._cdn_enabled = self.config.get("download_cdn_resources", True)
        self.cdn_dirname = self.config.get("cdn_directory", "_cdn")
        self._asset_workers = self.config.get("asset_workers", 8)
        self._allowed_ext = set(self.config.get("allowed_extensions", []))

        self.visited: Set[str] = set()
        self.pending: Set[str] = set()
        self.failed: Dict[str, str] = {}
        self.downloaded_cdn: Dict[str, Path] = {}

        # Thread safety
        self._lock = threading.Lock()
        self._css_processed: Set[str] = set()

        # Browser (lazy init)
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None

    # ---- Random delay ----

    def _delay(self):
        time.sleep(random.uniform(self.delay_min, self.delay_max))

    # ---- Fingerprint ----

    def _pick_fingerprint(self) -> dict:
        return {
            "user_agent": random.choice(USER_AGENTS),
            "viewport": random.choice(VIEWPORTS),
            "locale": random.choice(LOCALES),
            "timezone_id": random.choice(TIMEZONES),
            "color_scheme": random.choice(["light", "dark"]),
        }

    # ---- Browser lifecycle ----

    def _start_browser(self):
        if not PATCHRIGHT_AVAILABLE:
            logger.error("patchright not installed. Run: pip install patchright && patchright install chromium")
            sys.exit(1)
        try:
            self._pw = sync_patchright().start()
            self._browser = self._pw.chromium.launch(headless=True)
            logger.info("Patchright browser launched (stealth mode)")
        except Exception as exc:
            logger.error("Failed to launch browser: %s", exc)
            logger.error("Try running: patchright install chromium")
            sys.exit(1)

    def _new_context(self):
        """Fresh browser context with a random fingerprint. Call once per site."""
        if self._browser is None:
            self._start_browser()

        if self._page:
            try:
                self._page.close()
            except Exception:
                pass
        if self._context:
            try:
                self._context.close()
            except Exception:
                pass

        fp = self._pick_fingerprint()
        self._ua = fp["user_agent"]
        self.session.headers["User-Agent"] = self._ua

        self._context = self._browser.new_context(
            user_agent=fp["user_agent"],
            viewport=fp["viewport"],
            locale=fp["locale"],
            timezone_id=fp["timezone_id"],
            color_scheme=fp["color_scheme"],
        )
        self._page = self._context.new_page()

        logger.info(
            "New fingerprint: %s | %dx%d | %s | %s",
            fp["user_agent"][:60] + "...",
            fp["viewport"]["width"],
            fp["viewport"]["height"],
            fp["locale"],
            fp["timezone_id"],
        )

    def _ensure_page(self):
        """Recreate page if closed/crashed."""
        if self._page is None or self._page.is_closed():
            self._page = self._context.new_page()

    def _close_browser(self):
        for attr in ("_page", "_context", "_browser"):
            obj = getattr(self, attr, None)
            if obj:
                try:
                    obj.close()
                except Exception:
                    pass
                setattr(self, attr, None)
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    # ---- URL helpers ----

    @staticmethod
    def _bare(url: str) -> str:
        n = urlparse(url).netloc.lower()
        return n[4:] if n.startswith("www.") else n

    @staticmethod
    def same_domain(url: str, base: str) -> bool:
        return WebsiteCrawler._bare(url) == WebsiteCrawler._bare(base)

    @staticmethod
    def _is_skippable(raw: str) -> bool:
        if not raw:
            return True
        low = raw.strip().lower()
        return any(low.startswith(s) for s in _SKIP_SCHEMES)

    @staticmethod
    def normalize(url: str) -> str:
        p = urlparse(url)
        scheme = p.scheme.lower()
        netloc = p.netloc.lower()
        path = p.path
        while "//" in path:
            path = path.replace("//", "/")
        out = f"{scheme}://{netloc}{path}"
        if p.query:
            out += f"?{p.query}"
        # Fragment is always stripped
        return out

    def norm_to_base(self, url: str, base: str) -> str:
        p = urlparse(url)
        bp = urlparse(base)
        if self._bare(url) == self._bare(base) and p.netloc.lower() != bp.netloc.lower():
            url = urlunparse(p._replace(netloc=bp.netloc))
        return self.normalize(url)

    @staticmethod
    def abs_url(raw: str, current: str) -> str:
        if raw.startswith("//"):
            return "https:" + raw
        return urljoin(current, raw)

    def _enqueue(self, url: str, to_visit: deque):
        """Add URL to queue only if not already visited or pending."""
        if url not in self.visited and url not in self.pending:
            to_visit.append(url)
            self.pending.add(url)

    def local_path(self, url: str, base_dir: Path) -> Path:
        p = urlparse(url)
        path = unquote(p.path)
        if path.startswith("/"):
            path = path[1:]
        if not path or path.endswith("/"):
            path = os.path.join(path, "index.html")
        if not os.path.splitext(path)[1]:
            path += ".html"
        if p.query:
            h = hashlib.md5(p.query.encode()).hexdigest()[:8]
            b, e = os.path.splitext(path)
            path = f"{b}_{h}{e}"
        parts = Path(path).parts or ("index.html",)
        return base_dir / Path(*(sanitize(x) for x in parts))

    def cdn_path(self, url: str, base_dir: Path) -> Path:
        p = urlparse(url)
        dom = sanitize(p.netloc)
        path = unquote(p.path).lstrip("/")
        if p.query:
            h = hashlib.md5(p.query.encode()).hexdigest()[:8]
            b, e = os.path.splitext(path)
            path = f"{b}_{h}{e}"
        parts = [sanitize(x) for x in Path(path).parts] if path else ["index"]
        return base_dir / self.cdn_dirname / dom / Path(*parts)

    # ---- Download: browser for HTML, HTTP+fallback for assets ----

    def _load_page(self, url: str) -> Optional[str]:
        """Load HTML page through the stealth browser. Returns content or None."""
        self._ensure_page()
        try:
            resp = self._page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
            if resp and resp.status >= 400:
                logger.warning("HTTP %d from browser: %s", resp.status, url)
                return None
            try:
                self._page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            return self._page.content()
        except Exception as exc:
            logger.debug("Browser page failed %s: %s", url, exc)
            try:
                self._page.close()
            except Exception:
                pass
            self._page = self._context.new_page()
            return None

    def _load_html_http(self, url: str) -> Optional[str]:
        """HTTP fallback for HTML pages when browser fails."""
        try:
            resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            if resp.status_code < 400:
                ct = resp.headers.get("Content-Type", "").lower()
                if "text/html" in ct or "text/xhtml" in ct:
                    return resp.text
        except Exception:
            pass
        return None

    def _download_http(self, url: str, output_path: Path,
                       browser_fallback: bool = True) -> Tuple[bool, str]:
        """Download static resource via HTTP. Optionally falls back to browser on 403."""
        try:
            resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            if resp.status_code == 403 and browser_fallback:
                logger.info("HTTP 403, browser fallback: %s", url)
                return self._download_via_browser(url, output_path)
            resp.raise_for_status()
            ct = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "wb") as f:
                f.write(resp.content)
            return True, ct
        except requests.RequestException:
            if browser_fallback:
                return self._download_via_browser(url, output_path)
            return False, ""

    def _download_via_browser(self, url: str, output_path: Path) -> Tuple[bool, str]:
        """Download any resource through a fresh browser page (fallback). Main thread only."""
        if threading.current_thread() is not threading.main_thread():
            return False, ""
        try:
            dl_page = self._context.new_page()
            try:
                resp = dl_page.goto(url, wait_until="load", timeout=self.timeout * 1000)
                if resp and resp.ok:
                    body = resp.body()
                    ct = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(output_path, "wb") as f:
                        f.write(body)
                    return True, ct
            finally:
                dl_page.close()
        except Exception as exc:
            logger.debug("Browser download failed %s: %s", url, exc)
        return False, ""

    def _download_cdn(self, url: str, base_dir: Path) -> Optional[Path]:
        """Download CDN resource. Thread-safe."""
        with self._lock:
            if url in self.downloaded_cdn:
                return self.downloaded_cdn[url]

        lp = self.cdn_path(url, base_dir)
        if lp.exists():
            with self._lock:
                self.downloaded_cdn[url] = lp
            return lp

        with self._lock:
            # Double-check under lock to prevent race condition
            if url in self.downloaded_cdn:
                return self.downloaded_cdn[url]
            self.downloaded_cdn[url] = lp  # reserve

        is_main = threading.current_thread() is threading.main_thread()
        ok, _ = self._download_http(url, lp, browser_fallback=is_main)
        if ok:
            logger.debug("CDN saved: %s", url)
            return lp
        with self._lock:
            self.downloaded_cdn.pop(url, None)
        return None

    # ---- CSS processing (with circular import guard) ----

    def process_css(self, css_path: Path, css_url: str, base_dir: Path, base_url: str = ""):
        """Download + localize all url() and @import references inside a CSS file."""
        resolved_key = str(css_path.resolve())
        with self._lock:
            if resolved_key in self._css_processed:
                return
            self._css_processed.add(resolved_key)

        try:
            content = css_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return
        if not base_url:
            base_url = css_url
        original = content
        is_main = threading.current_thread() is threading.main_thread()

        def _rw_url(m):
            raw = m.group(1).strip("'\"")
            if raw.startswith(("data:", "#")):
                return m.group(0)
            a = self.abs_url(raw, css_url)
            if not urlparse(a).scheme.startswith("http"):
                return m.group(0)
            if self.same_domain(a, base_url):
                local = self.local_path(a, base_dir)
                if not local.exists():
                    self._download_http(a, local, browser_fallback=is_main)
                if local.exists():
                    rel = os.path.relpath(local, css_path.parent).replace("\\", "/")
                    return f"url('{rel}')"
            else:
                local = self._download_cdn(a, base_dir)
                if local:
                    rel = os.path.relpath(local, css_path.parent).replace("\\", "/")
                    return f"url('{rel}')"
            return m.group(0)

        content = _CSS_URL_RE.sub(_rw_url, content)

        def _rw_import(m):
            raw = m.group(1)
            if raw.startswith("data:"):
                return m.group(0)
            a = self.abs_url(raw, css_url)
            if not urlparse(a).scheme.startswith("http"):
                return m.group(0)
            local = None
            if self.same_domain(a, base_url):
                local = self.local_path(a, base_dir)
                if not local.exists():
                    self._download_http(a, local, browser_fallback=is_main)
            else:
                local = self._download_cdn(a, base_dir)
            if not local or not local.exists():
                return m.group(0)
            # Recursive — circular guard prevents infinite loop
            self.process_css(local, a, base_dir, base_url)
            rel = os.path.relpath(local, css_path.parent).replace("\\", "/")
            return f'@import "{rel}"'

        content = _CSS_IMPORT_RE.sub(_rw_import, content)
        if content != original:
            css_path.write_text(content, encoding="utf-8")

    def css_urls(self, text: str, css_url: str, base: str) -> Set[str]:
        urls: Set[str] = set()
        for m in _CSS_URL_RE.finditer(text):
            raw = m.group(1).strip("'\"")
            if not raw.startswith("data:"):
                a = self.abs_url(raw, css_url)
                if self.same_domain(a, base):
                    urls.add(self.norm_to_base(a, base))
        for m in _CSS_IMPORT_RE.finditer(text):
            a = self.abs_url(m.group(1), css_url)
            if self.same_domain(a, base):
                urls.add(self.norm_to_base(a, base))
        return urls

    # ---- HTML processing (single-parse: extract + rewrite) ----

    def process_html(self, html: str, cur_url: str, base_url: str,
                     base_dir: Path) -> Tuple[Set[str], str]:
        soup = BeautifulSoup(html, "lxml")
        cur_path = self.local_path(cur_url, base_dir)
        new_urls: Set[str] = set()

        for t in soup.find_all("base"):
            t.decompose()

        # Resource tags — localize internal, CDN-download external
        res_attrs = [
            ("img", "src"), ("script", "src"), ("link", "href"),
            ("source", "src"), ("video", "src"), ("video", "poster"),
            ("audio", "src"), ("object", "data"), ("embed", "src"),
            ("input", "src"), ("iframe", "src"),
        ]
        for tag_name, attr in res_attrs:
            for tag in soup.find_all(tag_name, **{attr: True}):
                # link canonical/alternate → URL discovery only, not resource download
                if tag_name == "link":
                    rel_val = " ".join(tag.get("rel", [])).lower()
                    if rel_val in ("canonical", "alternate", "next", "prev"):
                        raw = tag.get(attr)
                        if raw and not self._is_skippable(raw):
                            a = self.abs_url(raw, cur_url)
                            if urlparse(a).scheme.startswith("http") and self.same_domain(a, base_url):
                                n = self.norm_to_base(a, base_url)
                                new_urls.add(n)
                                tag[attr] = os.path.relpath(
                                    self.local_path(n, base_dir), cur_path.parent
                                ).replace("\\", "/")
                        continue

                raw = tag.get(attr)
                if not raw or self._is_skippable(raw):
                    continue
                a = self.abs_url(raw, cur_url)
                if not urlparse(a).scheme.startswith("http"):
                    continue
                if self.same_domain(a, base_url):
                    n = self.norm_to_base(a, base_url)
                    new_urls.add(n)
                    rel = os.path.relpath(self.local_path(n, base_dir), cur_path.parent).replace("\\", "/")
                    tag[attr] = rel
                elif self._cdn_enabled:
                    local = self._download_cdn(a, base_dir)
                    if local:
                        rel = os.path.relpath(local, cur_path.parent).replace("\\", "/")
                        tag[attr] = rel
                        if local.suffix.lower() == ".css":
                            self.process_css(local, a, base_dir, base_url)

        # Navigation tags — internal only, no CDN
        for tag_name, attr in [("a", "href"), ("form", "action"), ("area", "href")]:
            for tag in soup.find_all(tag_name, **{attr: True}):
                raw = tag.get(attr)
                if not raw or self._is_skippable(raw):
                    continue
                a = self.abs_url(raw, cur_url)
                if not urlparse(a).scheme.startswith("http"):
                    continue
                if self.same_domain(a, base_url):
                    n = self.norm_to_base(a, base_url)
                    new_urls.add(n)
                    rel = os.path.relpath(self.local_path(n, base_dir), cur_path.parent).replace("\\", "/")
                    tag[attr] = rel

        # Meta refresh redirect
        for meta in soup.find_all("meta", attrs={"http-equiv": re.compile(r"refresh", re.I)}):
            content = meta.get("content", "")
            match = _META_REFRESH_RE.search(content)
            if match:
                raw = match.group(1)
                a = self.abs_url(raw, cur_url)
                if urlparse(a).scheme.startswith("http") and self.same_domain(a, base_url):
                    n = self.norm_to_base(a, base_url)
                    new_urls.add(n)
                    local_rel = os.path.relpath(
                        self.local_path(n, base_dir), cur_path.parent
                    ).replace("\\", "/")
                    meta["content"] = _META_REFRESH_RE.sub(f"url={local_rel}", content)

        # OG / Twitter meta images (property attribute)
        for meta in soup.find_all("meta", attrs={"property": True}):
            prop = meta.get("property", "").lower()
            if prop not in ("og:image", "og:image:url", "og:image:secure_url",
                            "twitter:image", "og:video", "og:audio"):
                continue
            raw = meta.get("content", "")
            if not raw or self._is_skippable(raw):
                continue
            a = self.abs_url(raw, cur_url)
            if not urlparse(a).scheme.startswith("http"):
                continue
            if self.same_domain(a, base_url):
                n = self.norm_to_base(a, base_url)
                new_urls.add(n)
                meta["content"] = os.path.relpath(
                    self.local_path(n, base_dir), cur_path.parent
                ).replace("\\", "/")
            elif self._cdn_enabled:
                local = self._download_cdn(a, base_dir)
                if local:
                    meta["content"] = os.path.relpath(local, cur_path.parent).replace("\\", "/")

        # Twitter meta images (name attribute)
        for meta in soup.find_all("meta", attrs={"name": True}):
            name_val = meta.get("name", "").lower()
            if name_val not in ("twitter:image", "msapplication-tileimage"):
                continue
            raw = meta.get("content", "")
            if not raw or self._is_skippable(raw):
                continue
            a = self.abs_url(raw, cur_url)
            if not urlparse(a).scheme.startswith("http"):
                continue
            if self.same_domain(a, base_url):
                n = self.norm_to_base(a, base_url)
                new_urls.add(n)
                meta["content"] = os.path.relpath(
                    self.local_path(n, base_dir), cur_path.parent
                ).replace("\\", "/")
            elif self._cdn_enabled:
                local = self._download_cdn(a, base_dir)
                if local:
                    meta["content"] = os.path.relpath(local, cur_path.parent).replace("\\", "/")

        # srcset
        for tag in soup.find_all(srcset=True):
            parts_out = []
            for item in tag["srcset"].split(","):
                tokens = item.strip().split()
                if not tokens:
                    continue
                raw = tokens[0]
                a = self.abs_url(raw, cur_url)
                if urlparse(a).scheme.startswith("http"):
                    if self.same_domain(a, base_url):
                        n = self.norm_to_base(a, base_url)
                        new_urls.add(n)
                        tokens[0] = os.path.relpath(self.local_path(n, base_dir), cur_path.parent).replace("\\", "/")
                    elif self._cdn_enabled:
                        local = self._download_cdn(a, base_dir)
                        if local:
                            tokens[0] = os.path.relpath(local, cur_path.parent).replace("\\", "/")
                parts_out.append(" ".join(tokens))
            tag["srcset"] = ", ".join(parts_out)

        # Inline styles
        for tag in soup.find_all(style=True):
            tag["style"] = self._rw_inline(tag["style"], cur_url, base_url, base_dir, cur_path, new_urls)
        for tag in soup.find_all("style"):
            if tag.string:
                tag.string = self._rw_inline(tag.string, cur_url, base_url, base_dir, cur_path, new_urls)

        return new_urls, str(soup)

    def _rw_inline(self, css: str, cur_url: str, base_url: str,
                   base_dir: Path, cur_path: Path, new_urls: Set[str]) -> str:
        def _r(m):
            raw = m.group(1).strip("'\"")
            if raw.startswith(("data:", "#")):
                return m.group(0)
            a = self.abs_url(raw, cur_url)
            if not urlparse(a).scheme.startswith("http"):
                return m.group(0)
            if self.same_domain(a, base_url):
                n = self.norm_to_base(a, base_url)
                new_urls.add(n)
                rel = os.path.relpath(self.local_path(n, base_dir), cur_path.parent).replace("\\", "/")
                return f"url('{rel}')"
            elif self._cdn_enabled:
                local = self._download_cdn(a, base_dir)
                if local:
                    rel = os.path.relpath(local, cur_path.parent).replace("\\", "/")
                    return f"url('{rel}')"
            return m.group(0)
        return _CSS_URL_RE.sub(_r, css)

    # ---- Sitemap + robots.txt discovery ----

    def discover_sitemap(self, base_url: str) -> Set[str]:
        urls: Set[str] = set()
        origin = f"{urlparse(base_url).scheme}://{urlparse(base_url).netloc}"

        # Discover sitemap paths from robots.txt
        sitemap_locs: List[str] = []
        try:
            resp = self.session.get(f"{origin}/robots.txt", timeout=self.timeout)
            if resp.status_code == 200:
                for line in resp.text.splitlines():
                    stripped = line.strip()
                    if stripped.lower().startswith("sitemap:"):
                        sm_url = stripped.split(":", 1)[1].strip()
                        if sm_url.startswith("http"):
                            sitemap_locs.append(sm_url)
        except Exception:
            pass

        # Default sitemap paths + those discovered from robots.txt
        defaults = [
            f"{origin}/sitemap.xml",
            f"{origin}/sitemap_index.xml",
            f"{origin}/wp-sitemap.xml",
        ]
        seen: Set[str] = set()
        for loc in sitemap_locs + defaults:
            if loc in seen:
                continue
            seen.add(loc)
            try:
                resp = self.session.get(loc, timeout=self.timeout)
                if resp.status_code == 200 and "xml" in resp.headers.get("Content-Type", ""):
                    found = self._parse_sitemap(resp.text, base_url)
                    urls.update(found)
                    if found:
                        logger.info("Sitemap %s: %d URLs", loc, len(found))
            except Exception:
                continue
        return urls

    def _parse_sitemap(self, xml_text: str, base_url: str) -> Set[str]:
        urls: Set[str] = set()
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return urls
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

        for loc in root.findall(".//sm:sitemap/sm:loc", ns):
            if loc.text:
                try:
                    resp = self.session.get(loc.text.strip(), timeout=self.timeout)
                    if resp.status_code == 200:
                        urls.update(self._parse_sitemap(resp.text, base_url))
                except Exception:
                    continue

        for loc in root.findall(".//sm:url/sm:loc", ns):
            if loc.text:
                u = loc.text.strip()
                if self.same_domain(u, base_url):
                    urls.add(self.norm_to_base(u, base_url))

        # Fallback: some sitemaps omit namespace
        if not urls:
            for loc in root.iter():
                if loc.tag.endswith("loc") and loc.text:
                    u = loc.text.strip()
                    if u.startswith("http") and self.same_domain(u, base_url):
                        urls.add(self.norm_to_base(u, base_url))
        return urls

    # ---- Load website list ----

    def load_websites(self) -> List[str]:
        sites: List[str] = []
        with open(self.config.get("input_file", "list-websites.txt"), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    if not line.startswith(("http://", "https://")):
                        line = f"https://{line}"
                    sites.append(line)
        return sites

    def resolve_url(self, url: str) -> Optional[str]:
        """Resolve URL using browser (handles JS redirects + WAF) then HTTP fallback."""
        p = urlparse(url)
        variants = [url]
        if p.scheme == "https":
            variants.append(urlunparse(p._replace(scheme="http")))
        elif p.scheme == "http":
            variants.insert(0, urlunparse(p._replace(scheme="https")))

        for v in variants:
            try:
                self._ensure_page()
                resp = self._page.goto(v, wait_until="domcontentloaded", timeout=self.timeout * 1000)
                if resp and resp.status < 400:
                    final = self._page.url
                    logger.info("Resolved %s -> %s", url, final)
                    return final
            except Exception:
                continue

        for v in variants:
            try:
                resp = self.session.head(v, timeout=self.timeout, allow_redirects=True)
                if resp.status_code < 400:
                    logger.info("Resolved (HTTP) %s -> %s", url, resp.url)
                    return resp.url
            except Exception:
                continue

        logger.error("Cannot reach %s", url)
        return None

    # ---- State (resume support) ----

    def _state_path(self, d: Path) -> Path:
        return d / "_crawl_state.json"

    def _load_state(self, d: Path) -> dict:
        sp = self._state_path(d)
        if sp.exists():
            try:
                with open(sp, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"visited": [], "queue": [], "failed": {}}

    def _save_state(self, d: Path, pending: list):
        """Atomic state save — write to temp file then rename."""
        data = {
            "visited": list(self.visited),
            "queue": pending,
            "failed": self.failed,
            "timestamp": datetime.now().isoformat(),
        }
        sp = self._state_path(d)
        tmp = sp.with_suffix(".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            tmp.replace(sp)  # Atomic on same filesystem
        except Exception as exc:
            logger.debug("State save failed: %s", exc)
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    # ---- Parallel asset download (thread pool worker) ----

    def _download_asset(self, url: str, lp: Path, base_url: str, base_dir: Path,
                        is_css: bool) -> List[str]:
        """Thread pool worker for static asset download (HTTP only). Returns CSS-discovered URLs."""
        new_urls: List[str] = []
        try:
            resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            resp.raise_for_status()
            ct = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            lp.parent.mkdir(parents=True, exist_ok=True)
            with open(lp, "wb") as f:
                f.write(resp.content)

            is_actually_css = "text/css" in ct or is_css
            if is_actually_css:
                try:
                    c = lp.read_text(encoding="utf-8", errors="ignore")
                    new_urls = list(self.css_urls(c, url, base_url))
                    self.process_css(lp, url, base_dir, base_url)
                except Exception:
                    pass
        except Exception as exc:
            with self._lock:
                self.failed[url] = str(exc)
        return new_urls

    # ---- Main crawl loop ----

    def crawl_website(self, base_url: str):
        logger.info("=" * 70)
        logger.info("Crawling: %s", base_url)
        logger.info("=" * 70)

        self._new_context()

        resolved = self.resolve_url(base_url)
        if not resolved:
            logger.error("Skipping unreachable: %s", base_url)
            return
        base_url = resolved

        domain = urlparse(base_url).netloc
        base_dir = Path(self.config.get("output_directory", "cloned_websites")) / domain
        base_dir.mkdir(parents=True, exist_ok=True)

        fh = logging.FileHandler(str(base_dir / "_crawl.log"), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"))
        logger.addHandler(fh)

        # Resume support
        state = self._load_state(base_dir)
        to_visit: deque = deque()

        if state["visited"]:
            self.visited = set(state["visited"])
            to_visit.extend(state["queue"])
            self.pending = set(state["queue"])
            self.failed = state.get("failed", {})
            logger.info("Resuming: %d visited, %d queued", len(self.visited), len(to_visit))
        else:
            start_url = self.normalize(base_url)
            to_visit.append(start_url)
            self.pending.add(start_url)
            sitemap = self.discover_sitemap(base_url)
            for u in sitemap:
                self._enqueue(u, to_visit)
            if sitemap:
                logger.info("Sitemap: %d URLs seeded", len(sitemap))

        count = len(self.visited)
        pbar = tqdm(desc=f"Crawling {domain}", unit="pages", initial=count)

        # Thread pool for parallel asset downloads
        asset_pool = ThreadPoolExecutor(max_workers=self._asset_workers)
        asset_futures: List[Tuple[Future, str]] = []

        try:
            while to_visit or asset_futures:
                # Collect completed asset futures
                still_pending: List[Tuple[Future, str]] = []
                for future, asset_url in asset_futures:
                    if future.done():
                        try:
                            css_discovered = future.result()
                            for u in (css_discovered or []):
                                self._enqueue(u, to_visit)
                        except Exception as exc:
                            with self._lock:
                                self.failed[asset_url] = str(exc)
                    else:
                        still_pending.append((future, asset_url))
                asset_futures = still_pending

                if not to_visit:
                    if asset_futures:
                        time.sleep(0.1)
                        continue
                    break

                url = to_visit.popleft()
                self.pending.discard(url)
                if url in self.visited:
                    continue
                self.visited.add(url)
                count += 1
                pbar.update(1)
                pbar.set_postfix({"queued": len(to_visit), "assets": len(asset_futures), "failed": len(self.failed)})

                try:
                    lp = self.local_path(url, base_dir)
                    parsed = urlparse(url)
                    ext = os.path.splitext(parsed.path.lower())[1]

                    is_html_url = (
                        not ext
                        or ext in _HTML_EXTENSIONS
                        or parsed.path in ("", "/")
                        or parsed.path.endswith("/")
                    )
                    is_css_url = ext == ".css" or ".css" in parsed.path.lower()

                    # Enforce allowed extensions
                    if ext and self._allowed_ext and ext not in self._allowed_ext and not is_html_url:
                        continue

                    # ---- Already downloaded (resume) ----
                    if lp.exists() and lp.stat().st_size > 0:
                        file_ext = lp.suffix.lower()
                        if file_ext in _TEXT_EXTS:
                            try:
                                lp.read_bytes().decode("utf-8")
                            except (UnicodeDecodeError, Exception):
                                logger.info("Re-downloading corrupted: %s", lp.name)
                                lp.unlink(missing_ok=True)

                    if lp.exists() and lp.stat().st_size > 0:
                        if is_html_url:
                            try:
                                c = lp.read_text(encoding="utf-8", errors="ignore")
                                new_urls, _ = self.process_html(c, url, base_url, base_dir)
                                for u in new_urls:
                                    self._enqueue(u, to_visit)
                            except Exception:
                                pass
                        elif is_css_url:
                            try:
                                c = lp.read_text(encoding="utf-8", errors="ignore")
                                for u in self.css_urls(c, url, base_url):
                                    self._enqueue(u, to_visit)
                            except Exception:
                                pass
                        continue

                    # ---- Download ----
                    if is_html_url:
                        html = self._load_page(url)
                        if not html:
                            html = self._load_html_http(url)
                        if html:
                            new_urls, rewritten = self.process_html(html, url, base_url, base_dir)
                            lp.parent.mkdir(parents=True, exist_ok=True)
                            lp.write_text(rewritten, encoding="utf-8")
                            for u in new_urls:
                                self._enqueue(u, to_visit)
                        else:
                            self.failed[url] = "Both browser and HTTP failed"
                        # Delay only for browser-navigated pages
                        self._delay()
                    else:
                        # Submit static asset to thread pool (parallel, no delay)
                        future = asset_pool.submit(
                            self._download_asset, url, lp, base_url, base_dir, is_css_url
                        )
                        asset_futures.append((future, url))

                except Exception as page_exc:
                    logger.warning("Error on %s: %s", url, page_exc)
                    self.failed[url] = str(page_exc)

                # Save state periodically
                if count % 50 == 0:
                    self._save_state(base_dir, list(to_visit))

        except KeyboardInterrupt:
            logger.warning("Interrupted — saving state for resume")
            self._save_state(base_dir, list(to_visit))
            try:
                asset_pool.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                asset_pool.shutdown(wait=False)
            raise
        except Exception:
            logger.error("Crash during crawl — saving state for resume")
            logger.error(traceback.format_exc())
            self._save_state(base_dir, list(to_visit))
            try:
                asset_pool.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                asset_pool.shutdown(wait=False)
            raise
        finally:
            asset_pool.shutdown(wait=True)
            pbar.close()
            logger.removeHandler(fh)
            fh.close()

        # Retry failed (main thread — browser available for fallback)
        self._retry_failed(base_url, base_dir)
        self._save_state(base_dir, [])

        logger.info("Done: %s — %d pages, %d CDN, %d failed",
                     domain, count, len(self.downloaded_cdn), len(self.failed))
        self._write_summary(base_url, base_dir, count)

    # ---- Retry ----

    def _retry_failed(self, base_url: str, base_dir: Path):
        if not self.failed:
            return
        retry_list = list(self.failed.keys())
        logger.info("Retrying %d failed URLs...", len(retry_list))
        recovered = 0

        for url in retry_list:
            lp = self.local_path(url, base_dir)
            if lp.exists() and lp.stat().st_size > 0:
                self.failed.pop(url, None)
                recovered += 1
                continue

            ext = os.path.splitext(urlparse(url).path.lower())[1]
            is_html = not ext or ext in _HTML_EXTENSIONS

            if is_html:
                html = self._load_page(url)
                if not html:
                    html = self._load_html_http(url)
                if html:
                    _, rewritten = self.process_html(html, url, base_url, base_dir)
                    lp.parent.mkdir(parents=True, exist_ok=True)
                    lp.write_text(rewritten, encoding="utf-8")
                    self.failed.pop(url, None)
                    recovered += 1
            else:
                ok, _ = self._download_http(url, lp, browser_fallback=True)
                if ok:
                    self.failed.pop(url, None)
                    recovered += 1
            self._delay()

        logger.info("Retry: %d / %d recovered", recovered, len(retry_list))

    # ---- Summary ----

    def _write_summary(self, base_url: str, base_dir: Path, count: int):
        summary = {
            "base_url": base_url,
            "pages_crawled": count,
            "cdn_resources": len(self.downloaded_cdn),
            "failed_count": len(self.failed),
            "failed_urls": self.failed,
            "timestamp": datetime.now().isoformat(),
        }
        with open(base_dir / "_crawl_summary.json", "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

        with open(base_dir / "_crawl_summary.txt", "w", encoding="utf-8") as f:
            f.write(f"Crawl Summary\n{'=' * 70}\n\n")
            f.write(f"Base URL: {base_url}\n")
            f.write(f"Pages crawled: {count}\n")
            f.write(f"CDN resources: {len(self.downloaded_cdn)}\n")
            f.write(f"Failed: {len(self.failed)}\n\n")
            if self.failed:
                f.write("Failed URLs:\n")
                for u, err in sorted(self.failed.items()):
                    f.write(f"  {u}\n    -> {err}\n")

    # ---- Verification ----

    def verify_site(self, base_dir: Path) -> list:
        missing = []
        for f in list(base_dir.rglob("*.html")) + list(base_dir.rglob("*.htm")):
            try:
                soup = BeautifulSoup(f.read_text(encoding="utf-8", errors="ignore"), "lxml")
                for tag in soup.find_all(["img", "script", "link", "source", "video", "audio", "iframe"]):
                    for attr in ("src", "href"):
                        ref = tag.get(attr)
                        if ref and not ref.startswith(("http://", "https://", "data:", "javascript:", "mailto:", "#", "//")):
                            if not (f.parent / ref).resolve().exists():
                                missing.append((str(f), ref))
            except Exception:
                continue
        if missing:
            logger.warning("Missing resources: %d", len(missing))
            for src, ref in missing[:20]:
                logger.warning("  %s -> %s", src, ref)
            if len(missing) > 20:
                logger.warning("  ... and %d more", len(missing) - 20)
        else:
            logger.info("Verification OK — all resources present")
        return missing

    # ---- Run all sites ----

    def run(self):
        sites = self.load_websites()
        skip = set(self.config.get("skip_domains", []))

        logger.info("Loaded %d websites | delay %.1f-%.1fs | %d asset workers | stealth mode",
                     len(sites), self.delay_min, self.delay_max, self._asset_workers)

        verify = "--verify" in sys.argv

        try:
            for site in sites:
                domain = (urlparse(site).netloc
                          or site.replace("https://", "").replace("http://", "").split("/")[0])
                if any(s in domain for s in skip):
                    logger.info("Skipping %s (in skip_domains)", site)
                    continue

                self.visited.clear()
                self.pending.clear()
                self.failed.clear()
                self.downloaded_cdn.clear()
                with self._lock:
                    self._css_processed.clear()

                try:
                    self.crawl_website(site)
                    if verify:
                        sd = Path(self.config.get("output_directory", "cloned_websites")) / domain
                        if sd.exists():
                            self.verify_site(sd)
                except KeyboardInterrupt:
                    logger.warning("Stopped by user — progress saved, rerun to resume")
                    break
                except Exception:
                    logger.error("Error crawling %s:\n%s", site, traceback.format_exc())
                    continue
        finally:
            self._close_browser()

        logger.info("=" * 70)
        logger.info("All done!")
        logger.info("=" * 70)


def main():
    cp = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "config.json"
    with open(cp, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    setup_logging(cfg.get("log_level", "INFO"))

    if not PATCHRIGHT_AVAILABLE:
        print("ERROR: patchright not installed.")
        print("Run:  pip install patchright && patchright install chromium")
        sys.exit(1)

    WebsiteCrawler(cp).run()


if __name__ == "__main__":
    main()
