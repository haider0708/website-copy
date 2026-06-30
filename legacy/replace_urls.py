#!/usr/bin/env python3
"""
Parallel URL Replacer — HTML-aware
Replaces ALL external <a> navigation links in cloned websites with a custom URL.
Resource links (images, CSS, JS, fonts) are left untouched.

Uses BeautifulSoup for safe HTML-aware replacement (no substring corruption).
Parallel scanning and replacement with 64 worker threads.

Usage:
  python replace_urls.py preview                                   # see what will be replaced
  python replace_urls.py "https://your-url.com"                    # dry run
  python replace_urls.py "https://your-url.com" --execute          # apply changes
  python replace_urls.py "https://your-url.com" --website x.tn --execute
  python replace_urls.py "https://your-url.com" --skip-domain keep-this.com --execute
"""

import os
import sys
import json
import shutil
import logging
import argparse
import threading
from pathlib import Path
from urllib.parse import urlparse
from collections import defaultdict
from typing import Dict, Set, List, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import warnings
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from tqdm import tqdm

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

MAX_WORKERS = 64

logger = logging.getLogger("replace_urls")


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


class URLReplacer:
    def __init__(self, clone_directory: str = "cloned_websites",
                 target_website: Optional[str] = None,
                 skip_domains: Optional[List[str]] = None):
        self.clone_dir = Path(clone_directory)
        self.target_website = target_website
        self.skip_domains = set(d.lower() for d in (skip_domains or []))

        self._lock = threading.Lock()
        # {url: {"files": [path], "count": int}}
        self.external_nav_urls: Dict[str, dict] = defaultdict(lambda: {"files": [], "count": 0})
        self.html_files: List[Path] = []

        self.files_scanned = 0
        self.files_modified = 0
        self.total_replacements = 0

    @staticmethod
    def _extract_domain(url: str) -> str:
        try:
            return urlparse(url).netloc.lower()
        except Exception:
            return ""

    def _should_skip(self, domain: str) -> bool:
        return domain in self.skip_domains

    def _is_external(self, href: str, website_domain: str) -> bool:
        """Check if an href is an external navigation link."""
        if not href or href.startswith(("data:", "javascript:", "mailto:", "tel:", "#")):
            return False
        # Make protocol-relative absolute for checking
        check_url = href
        if check_url.startswith("//"):
            check_url = "https:" + check_url
        if not (check_url.startswith("http://") or check_url.startswith("https://")):
            return False  # relative link = internal
        link_domain = self._extract_domain(check_url)
        if not link_domain or link_domain == website_domain:
            return False
        if self._should_skip(link_domain):
            return False
        return True

    # ---- Scanning (parallel) ----

    def _scan_single_file(self, args: Tuple[Path, str]) -> List[Tuple[str, str, int]]:
        """Scan one HTML file for external <a> hrefs. Returns [(url, filepath, count)]."""
        html_file, website_domain = args
        results = []
        try:
            with open(html_file, "r", encoding="utf-8", errors="ignore", buffering=65536) as f:
                content = f.read()
            soup = BeautifulSoup(content, "lxml")
            seen_in_file: Dict[str, int] = defaultdict(int)
            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"]
                if self._is_external(href, website_domain):
                    # Normalize
                    url = href
                    if url.startswith("//"):
                        url = "https:" + url
                    seen_in_file[url] += 1
            for url, count in seen_in_file.items():
                results.append((url, str(html_file), count))
        except Exception as exc:
            logger.debug("Error scanning %s: %s", html_file, exc)
        return results

    def scan_html_files(self) -> bool:
        logger.info("=" * 80)
        logger.info("PARALLEL HTML SCANNER — External Navigation Links")
        logger.info("=" * 80)
        logger.info("Worker threads: %d", MAX_WORKERS)

        if not self.clone_dir.exists():
            logger.error("Directory not found: %s", self.clone_dir)
            return False

        if self.target_website:
            search_dir = self.clone_dir / self.target_website
            if not search_dir.exists():
                logger.error("Website not found: %s", self.target_website)
                return False
            logger.info("Target: %s", self.target_website)
        else:
            search_dir = self.clone_dir

        # Discover HTML files
        self.html_files = list(search_dir.rglob("*.html")) + list(search_dir.rglob("*.htm"))
        if not self.html_files:
            logger.error("No HTML files found in %s", search_dir)
            return False

        logger.info("Found %d HTML files", len(self.html_files))
        if self.skip_domains:
            logger.info("Skipping domains: %s", ", ".join(self.skip_domains))

        # Build tasks: (file, website_domain)
        file_tasks: List[Tuple[Path, str]] = []
        for hf in self.html_files:
            # Derive website domain from path structure: cloned_websites/<domain>/...
            try:
                rel = hf.relative_to(self.clone_dir)
                website_domain = rel.parts[0]
            except (ValueError, IndexError):
                website_domain = ""
            file_tasks.append((hf, website_domain))

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(self._scan_single_file, t): t for t in file_tasks}
            with tqdm(total=len(file_tasks), desc="Scanning", unit="file") as pbar:
                try:
                    for future in as_completed(futures):
                        try:
                            results = future.result()
                            with self._lock:
                                for url, filepath, count in results:
                                    entry = self.external_nav_urls[url]
                                    entry["files"].append(filepath)
                                    entry["count"] += count
                                self.files_scanned += 1
                        except Exception as exc:
                            logger.debug("Worker error: %s", exc)
                        pbar.update(1)
                except KeyboardInterrupt:
                    logger.warning("Scan interrupted")
                    executor.shutdown(wait=False, cancel_futures=True)
                    return False

        logger.info("Scanned %d files", self.files_scanned)
        logger.info("External navigation URLs found: %d", len(self.external_nav_urls))
        return len(self.external_nav_urls) > 0

    # ---- Replacement (parallel, HTML-aware via BeautifulSoup) ----

    def _replace_in_single_file(self, args: Tuple[Path, str, str, Set[str]]) -> Tuple[str, int]:
        """Replace external <a> hrefs in one file using BeautifulSoup. Returns (path, count)."""
        html_file, website_domain, new_url, urls_set = args
        try:
            with open(html_file, "r", encoding="utf-8", errors="ignore", buffering=65536) as f:
                content = f.read()

            soup = BeautifulSoup(content, "lxml")
            replaced = 0

            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"]
                check = href
                if check.startswith("//"):
                    check = "https:" + check

                if check in urls_set:
                    a_tag["href"] = new_url
                    replaced += 1

            if replaced > 0:
                with open(html_file, "w", encoding="utf-8", buffering=65536) as f:
                    f.write(str(soup))

            return (str(html_file), replaced)
        except Exception as exc:
            logger.debug("Replace error %s: %s", html_file, exc)
            return (str(html_file), 0)

    def _count_in_single_file(self, args: Tuple[Path, str, Set[str]]) -> Tuple[str, int]:
        """Dry-run count of replacements in one file."""
        html_file, website_domain, urls_set = args
        try:
            with open(html_file, "r", encoding="utf-8", errors="ignore", buffering=65536) as f:
                content = f.read()

            soup = BeautifulSoup(content, "lxml")
            count = 0
            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"]
                check = href
                if check.startswith("//"):
                    check = "https:" + check
                if check in urls_set:
                    count += 1
            return (str(html_file), count)
        except Exception:
            return (str(html_file), 0)

    def replace_all(self, new_url: str, dry_run: bool = False, backup: bool = True):
        if not self.external_nav_urls:
            logger.info("No external navigation URLs to replace")
            return

        logger.info("=" * 80)
        logger.info("%sPARALLEL URL REPLACEMENT", "DRY RUN — " if dry_run else "")
        logger.info("=" * 80)
        logger.info("Worker threads: %d", MAX_WORKERS)
        logger.info("Replacement URL: %s", new_url)
        logger.info("Unique URLs to replace: %d", len(self.external_nav_urls))
        if self.skip_domains:
            logger.info("Skipped domains: %s", ", ".join(self.skip_domains))

        # Build set of URLs for O(1) lookup
        urls_set = set(self.external_nav_urls.keys())

        # Collect unique files
        all_files: Set[str] = set()
        for data in self.external_nav_urls.values():
            all_files.update(data["files"])
        file_list = [Path(f) for f in all_files]

        logger.info("Files to process: %d", len(file_list))

        # Backup before modification
        if not dry_run and backup:
            backup_dir = self.clone_dir / "_backup_before_replace"
            if not backup_dir.exists():
                logger.info("Creating backup in %s", backup_dir)
                for fp in file_list:
                    try:
                        rel = fp.relative_to(self.clone_dir)
                        dest = backup_dir / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(fp, dest)
                    except Exception as exc:
                        logger.debug("Backup failed for %s: %s", fp, exc)

        # Build tasks
        task_list = []
        for fp in file_list:
            try:
                rel = fp.relative_to(self.clone_dir)
                website_domain = rel.parts[0]
            except (ValueError, IndexError):
                website_domain = ""
            task_list.append((fp, website_domain))

        total_replaced = 0
        files_modified = 0

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            if dry_run:
                futures = {
                    executor.submit(self._count_in_single_file, (fp, wd, urls_set)): fp
                    for fp, wd in task_list
                }
            else:
                futures = {
                    executor.submit(self._replace_in_single_file, (fp, wd, new_url, urls_set)): fp
                    for fp, wd in task_list
                }

            with tqdm(total=len(task_list), desc="Processing", unit="file") as pbar:
                try:
                    for future in as_completed(futures):
                        try:
                            file_path, count = future.result()
                            if count > 0:
                                with self._lock:
                                    total_replaced += count
                                    files_modified += 1
                                rel = Path(file_path).relative_to(self.clone_dir)
                                prefix = "[DRY RUN] " if dry_run else "[REPLACED] "
                                tqdm.write(f"  {prefix}{rel}: {count} link(s)")
                        except Exception:
                            pass
                        pbar.update(1)
                except KeyboardInterrupt:
                    logger.warning("Replacement interrupted")
                    executor.shutdown(wait=False, cancel_futures=True)
                    return

        self.total_replacements = total_replaced
        self.files_modified = files_modified

        logger.info("=" * 80)
        logger.info("SUMMARY")
        logger.info("=" * 80)
        if dry_run:
            logger.info("Would replace %d link(s) in %d file(s)", total_replaced, files_modified)
            logger.info("Run with --execute to apply")
        else:
            logger.info("Replaced %d link(s) in %d file(s)", total_replaced, files_modified)
            logger.info("All external <a> hrefs now point to: %s", new_url)
            if backup:
                logger.info("Originals backed up to: %s", self.clone_dir / "_backup_before_replace")
        logger.info("=" * 80)

    def show_preview(self):
        if not self.external_nav_urls:
            logger.info("No external navigation URLs found")
            return

        logger.info("=" * 80)
        logger.info("EXTERNAL NAVIGATION LINKS TO REPLACE")
        logger.info("=" * 80)
        if self.skip_domains:
            logger.info("Skipped domains: %s", ", ".join(self.skip_domains))

        sorted_urls = sorted(self.external_nav_urls.items(), key=lambda x: x[1]["count"], reverse=True)
        logger.info("Found %d unique external <a> URLs\n", len(sorted_urls))
        logger.info("Top 50 (by occurrence):")

        for i, (url, data) in enumerate(sorted_urls[:50], 1):
            files_count = len(set(data["files"]))
            logger.info("  %d. %s", i, url)
            logger.info("     -> %d occurrence(s) in %d file(s)", data["count"], files_count)

        if len(sorted_urls) > 50:
            logger.info("  ... and %d more", len(sorted_urls) - 50)

        total_occ = sum(d["count"] for d in self.external_nav_urls.values())
        total_files = len(set(f for d in self.external_nav_urls.values() for f in d["files"]))

        # Group by domain
        domain_counts: Dict[str, int] = defaultdict(int)
        for url in self.external_nav_urls:
            domain_counts[self._extract_domain(url)] += 1

        logger.info("\nDomains (%d unique):", len(domain_counts))
        for domain in sorted(domain_counts, key=domain_counts.get, reverse=True)[:30]:
            logger.info("  %s (%d URLs)", domain, domain_counts[domain])

        logger.info("\nTotal occurrences: %d | Files affected: %d", total_occ, total_files)


def main():
    parser = argparse.ArgumentParser(
        description="Replace ALL external navigation links with a single URL (64 parallel workers)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python replace_urls.py preview
  python replace_urls.py preview --website medtour.tn
  python replace_urls.py "https://your-redirect.com"
  python replace_urls.py "https://your-redirect.com" --execute
  python replace_urls.py "https://your-redirect.com" --website medtour.tn --execute
  python replace_urls.py "https://redirect.com" --skip-domain keep.com --execute
  python replace_urls.py "https://redirect.com" --no-backup --execute

Notes:
  - Only replaces <a href="..."> navigation links (HTML-aware via BeautifulSoup)
  - Resource links (images, CSS, JS, fonts) are NEVER touched
  - Backs up originals to _backup_before_replace/ (use --no-backup to skip)
  - Skip specific domains with --skip-domain (repeatable) or skip_domains in config.json
""",
    )
    parser.add_argument("url", help='New URL for all external links (or "preview")')
    parser.add_argument("--execute", action="store_true", help="Apply changes (default is dry run)")
    parser.add_argument("--website", metavar="DOMAIN", help="Target specific website")
    parser.add_argument("--skip-domain", metavar="DOMAIN", action="append", default=[], help="Skip domain (repeatable)")
    parser.add_argument("--no-backup", action="store_true", help="Skip backup before replacement")
    parser.add_argument("--directory", default="cloned_websites", help="Cloned websites directory")

    args = parser.parse_args()

    cfg = load_config()
    setup_logging(cfg.get("log_level", "INFO"))

    skip_domains = list(set(cfg.get("skip_domains", []) + args.skip_domain))

    replacer = URLReplacer(
        clone_directory=args.directory,
        target_website=args.website,
        skip_domains=skip_domains,
    )

    if not replacer.scan_html_files():
        logger.info("No external navigation URLs found")
        return

    if args.url == "preview":
        replacer.show_preview()
        logger.info("\nTo replace, run:")
        if args.website:
            logger.info('  python replace_urls.py "https://your-url.com" --website %s --execute', args.website)
        else:
            logger.info('  python replace_urls.py "https://your-url.com" --execute')
        return

    replacer.replace_all(args.url, dry_run=not args.execute, backup=not args.no_backup)


if __name__ == "__main__":
    main()
