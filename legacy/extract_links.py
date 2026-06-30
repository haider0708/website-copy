#!/usr/bin/env python3
"""
Parallel External Links Extractor
Extracts ALL external links from cloned websites using 64 worker threads.
Classifies links by type (navigation, resource) and groups by domain.

Usage:
  python extract_links.py                          # all external links, all sites
  python extract_links.py --filter-domain .tn      # only .tn domains
  python extract_links.py --website medtour.tn     # specific site only
"""

import os
import sys
import json
import logging
import argparse
import threading
from pathlib import Path
from urllib.parse import urlparse
from collections import defaultdict
from typing import Set, Dict, List, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import warnings
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from tqdm import tqdm

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

MAX_WORKERS = 64

logger = logging.getLogger("extract_links")


def setup_logging(level: str = "INFO"):
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )


def load_config(path: str = "config.json") -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


# ---------------------------------------------------------------------------
# Link info tuple: (url, domain, link_type, source_file)
#   link_type: "navigation" (<a>), "resource" (<img>,<script>,<link>...), "other"
# ---------------------------------------------------------------------------

_TAG_TYPE_MAP = {
    ("a", "href"): "navigation",
    ("img", "src"): "resource",
    ("link", "href"): "resource",
    ("script", "src"): "resource",
    ("source", "src"): "resource",
    ("source", "srcset"): "resource",
    ("video", "src"): "resource",
    ("video", "poster"): "resource",
    ("audio", "src"): "resource",
    ("object", "data"): "resource",
    ("embed", "src"): "resource",
    ("iframe", "src"): "resource",
    ("form", "action"): "navigation",
    ("area", "href"): "navigation",
}


class LinksExtractor:
    def __init__(self, clone_directory: str = "cloned_websites", target_website: Optional[str] = None,
                 filter_domain: Optional[str] = None, skip_domains: Optional[List[str]] = None):
        self.clone_dir = Path(clone_directory)
        self.target_website = target_website
        self.filter_domain = filter_domain.lower() if filter_domain else None
        self.skip_domains = set(d.lower() for d in (skip_domains or []))

        self._lock = threading.Lock()
        # {url: {"domain": str, "type": str, "files": [str], "count": int}}
        self.links: Dict[str, dict] = defaultdict(lambda: {"domain": "", "type": "", "files": [], "count": 0})
        self.unique_domains: Set[str] = set()

        self.files_processed = 0
        self.files_failed = 0

    @staticmethod
    def extract_domain(url: str) -> str:
        try:
            return urlparse(url).netloc.lower()
        except Exception:
            return ""

    @staticmethod
    def normalize_url(url: str) -> str:
        try:
            parsed = urlparse(url)
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
        except Exception:
            return url

    def _should_include(self, url: str, link_domain: str) -> bool:
        """Check if URL passes domain filter and skip list."""
        if link_domain in self.skip_domains:
            return False
        if self.filter_domain:
            return link_domain.endswith(self.filter_domain)
        return True

    def _extract_from_html(self, html_path: Path, website_domain: str) -> List[Tuple[str, str, str, str]]:
        """Extract external links from one HTML file. Returns [(url, domain, type, filepath)]."""
        results = []
        try:
            with open(html_path, "r", encoding="utf-8", errors="ignore", buffering=65536) as f:
                content = f.read()
            soup = BeautifulSoup(content, "lxml")

            for (tag_name, attr), link_type in _TAG_TYPE_MAP.items():
                for tag in soup.find_all(tag_name, **{attr: True}):
                    raw = tag[attr]

                    # Handle srcset (comma-separated)
                    if attr == "srcset":
                        urls_to_check = [item.strip().split()[0] for item in raw.split(",") if item.strip()]
                    else:
                        urls_to_check = [raw]

                    for url in urls_to_check:
                        if url.startswith("//"):
                            url = "https:" + url
                        if not (url.startswith("http://") or url.startswith("https://")):
                            continue

                        link_domain = self.extract_domain(url)
                        if link_domain and link_domain != website_domain and self._should_include(url, link_domain):
                            normalized = self.normalize_url(url)
                            results.append((normalized, link_domain, link_type, str(html_path)))
        except Exception as exc:
            logger.debug("Error processing %s: %s", html_path, exc)
        return results

    def _process_file(self, args: Tuple[Path, str]) -> List[Tuple[str, str, str, str]]:
        return self._extract_from_html(args[0], args[1])

    def scan_all(self) -> bool:
        if not self.clone_dir.exists():
            logger.error("Directory not found: %s", self.clone_dir)
            return False

        if self.target_website:
            target = self.clone_dir / self.target_website
            if not target.exists():
                logger.error("Website directory not found: %s", self.target_website)
                return False
            website_dirs = [target]
        else:
            website_dirs = [d for d in self.clone_dir.iterdir() if d.is_dir()]

        if not website_dirs:
            logger.error("No cloned websites found")
            return False

        logger.info("=" * 80)
        logger.info("PARALLEL EXTERNAL LINKS EXTRACTOR")
        logger.info("=" * 80)
        logger.info("Websites to scan: %d", len(website_dirs))
        if self.filter_domain:
            logger.info("Domain filter: *%s", self.filter_domain)
        if self.skip_domains:
            logger.info("Skipping domains: %s", ", ".join(self.skip_domains))
        logger.info("Worker threads: %d", MAX_WORKERS)

        # Discover files
        file_tasks: List[Tuple[Path, str]] = []
        for website_dir in website_dirs:
            website_domain = website_dir.name
            html_files = list(website_dir.rglob("*.html")) + list(website_dir.rglob("*.htm"))
            for html_file in html_files:
                file_tasks.append((html_file, website_domain))

        if not file_tasks:
            logger.error("No HTML files found")
            return False

        logger.info("Found %d HTML files to scan", len(file_tasks))

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(self._process_file, task): task for task in file_tasks}
            with tqdm(total=len(file_tasks), desc="Scanning files", unit="file") as pbar:
                try:
                    for future in as_completed(futures):
                        try:
                            results = future.result()
                            with self._lock:
                                for url, domain, link_type, filepath in results:
                                    entry = self.links[url]
                                    entry["domain"] = domain
                                    entry["type"] = link_type
                                    entry["files"].append(filepath)
                                    entry["count"] += 1
                                    self.unique_domains.add(domain)
                                self.files_processed += 1
                        except Exception as exc:
                            logger.debug("Worker error: %s", exc)
                            with self._lock:
                                self.files_failed += 1
                        pbar.update(1)
                except KeyboardInterrupt:
                    logger.warning("Scan interrupted")
                    executor.shutdown(wait=False, cancel_futures=True)
                    return False

        logger.info("Processed %d files (%d failed)", self.files_processed, self.files_failed)
        return True

    def save_results(self):
        output_dir = self.clone_dir

        # ---- external_domains.txt ----
        domains_file = output_dir / "external_domains.txt"
        with open(domains_file, "w", encoding="utf-8") as f:
            f.write("=" * 80 + "\n")
            f.write("EXTERNAL DOMAINS\n")
            f.write("=" * 80 + "\n\n")
            # Count links per domain
            domain_counts: Dict[str, int] = defaultdict(int)
            for data in self.links.values():
                domain_counts[data["domain"]] += data["count"]
            for domain in sorted(self.unique_domains):
                f.write(f"{domain}  ({domain_counts[domain]} occurrences)\n")

        # ---- external_urls.txt ----
        urls_file = output_dir / "external_urls.txt"
        with open(urls_file, "w", encoding="utf-8") as f:
            f.write("=" * 80 + "\n")
            f.write("EXTERNAL URLS\n")
            f.write("=" * 80 + "\n\n")

            # Group by type
            nav_links = {u: d for u, d in self.links.items() if d["type"] == "navigation"}
            res_links = {u: d for u, d in self.links.items() if d["type"] == "resource"}

            f.write(f"--- NAVIGATION LINKS ({len(nav_links)}) ---\n\n")
            for url in sorted(nav_links):
                data = nav_links[url]
                f.write(f"{url}\n  Domain: {data['domain']}  |  Found in {len(set(data['files']))} file(s)  |  {data['count']} occurrence(s)\n\n")

            f.write(f"\n--- RESOURCE LINKS ({len(res_links)}) ---\n\n")
            for url in sorted(res_links):
                data = res_links[url]
                f.write(f"{url}\n  Domain: {data['domain']}  |  Found in {len(set(data['files']))} file(s)  |  {data['count']} occurrence(s)\n\n")

        # ---- external_links.json ----
        json_file = output_dir / "external_links.json"
        data_out = {
            "total_domains": len(self.unique_domains),
            "total_urls": len(self.links),
            "navigation_links": sum(1 for d in self.links.values() if d["type"] == "navigation"),
            "resource_links": sum(1 for d in self.links.values() if d["type"] == "resource"),
            "domains": sorted(list(self.unique_domains)),
            "urls": {
                url: {
                    "domain": info["domain"],
                    "type": info["type"],
                    "files": sorted(list(set(info["files"]))),
                    "count": info["count"],
                }
                for url, info in sorted(self.links.items())
            },
        }
        with open(json_file, "w", encoding="utf-8", buffering=65536) as f:
            json.dump(data_out, f, indent=2, ensure_ascii=False)

        logger.info("=" * 80)
        logger.info("RESULTS")
        logger.info("=" * 80)
        logger.info("Unique domains: %d", len(self.unique_domains))
        logger.info("Unique URLs: %d", len(self.links))
        logger.info("  Navigation links: %d", data_out["navigation_links"])
        logger.info("  Resource links: %d", data_out["resource_links"])
        logger.info("Files processed: %d", self.files_processed)
        logger.info("Output files:")
        logger.info("  %s", domains_file)
        logger.info("  %s", urls_file)
        logger.info("  %s", json_file)
        logger.info("=" * 80)


def main():
    parser = argparse.ArgumentParser(
        description="Extract ALL external links from cloned websites (parallel, 64 threads)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python extract_links.py                          # all external links
  python extract_links.py --filter-domain .tn      # only .tn domains
  python extract_links.py --website medtour.tn     # specific site
  python extract_links.py --skip-domain cdn.example.com
""",
    )
    parser.add_argument("--website", metavar="DOMAIN", help="Scan specific website only")
    parser.add_argument("--filter-domain", metavar="SUFFIX", help="Only include domains ending with this (e.g. .tn)")
    parser.add_argument("--skip-domain", metavar="DOMAIN", action="append", default=[], help="Skip this domain (repeatable)")
    parser.add_argument("--directory", default="cloned_websites", help="Cloned websites directory")

    args = parser.parse_args()

    cfg = load_config()
    setup_logging(cfg.get("log_level", "INFO"))

    skip_domains = list(set(cfg.get("skip_domains", []) + args.skip_domain))

    extractor = LinksExtractor(
        clone_directory=args.directory,
        target_website=args.website,
        filter_domain=args.filter_domain,
        skip_domains=skip_domains,
    )

    if extractor.scan_all():
        extractor.save_results()
    else:
        logger.error("Scan failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
