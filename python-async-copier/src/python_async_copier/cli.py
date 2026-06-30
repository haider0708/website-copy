from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console

from python_async_copier.config import CrawlerConfig, load_config
from python_async_copier.crawler.async_site_crawler import crawl_many, crawl_site
from python_async_copier.links.external_link_extractor import extract_external_links
from python_async_copier.links.external_link_replacer import replace_external_links
from python_async_copier.rendering_detector import detect_rendering
from python_async_copier.reports.reporter import read_json, write_json
from python_async_copier.rewrite.url_normalizer import domain_of
from python_async_copier.sites import read_sites_file
from python_async_copier.verify.offline_verifier import verify_offline_site

app = typer.Typer(no_args_is_help=True, help="Async offline website copier.")
console = Console()


def _site_inputs(site: str | None = None, file: Path | None = None) -> list[str]:
    sites: list[str] = []
    if file:
        sites.extend(read_sites_file(file))
    if site:
        sites.extend(CrawlerConfig(sites=[site]).sites)
    return sites


def _load_config(config_path: Path | None, site: str | None = None, file: Path | None = None) -> CrawlerConfig:
    input_sites = _site_inputs(site, file)
    if config_path:
        config = load_config(config_path)
        if input_sites:
            return config.model_copy(update={"sites": input_sites})
        return config
    if not input_sites:
        raise typer.BadParameter("Pass --site, --file, or --config.")
    return CrawlerConfig(sites=input_sites)


def _sites_for_offline(site: str | None, file: Path | None) -> list[str]:
    sites = _site_inputs(site, file)
    if not sites:
        raise typer.BadParameter("Pass --site or --file.")
    return sites


def _site_root(site: str, output_directory: str = "output") -> Path:
    url = site if site.startswith(("http://", "https://")) else f"https://{site}"
    return Path(output_directory) / domain_of(url)


def _print_extract_summary(result, root: Path) -> None:
    total_occurrences = sum(record.count for record in result.records)
    domain_counts: dict[str, int] = {}
    for record in result.records:
        domain_counts[record.domain] = domain_counts.get(record.domain, 0) + record.count
    top_domains = sorted(domain_counts.items(), key=lambda item: item[1], reverse=True)[:10]
    console.print(f"External links: {len(result.records)} unique URLs, {total_occurrences} total occurrences")
    console.print(f"External domains: {len(domain_counts)}")
    if top_domains:
        console.print("Top domains:")
        for domain, count in top_domains:
            console.print(f"  {domain}: {count}")
    console.print(f"Reports: {root / '_reports'}")


def _extract_for_sites(
    sites: list[str],
    output_directory: str,
    *,
    include_form_actions: bool,
    include_area_hrefs: bool,
) -> None:
    total_urls = 0
    total_occurrences = 0
    domains: dict[str, int] = {}
    for site in sites:
        root = _site_root(site, output_directory)
        result = extract_external_links(
            root,
            site,
            include_form_actions=include_form_actions,
            include_area_hrefs=include_area_hrefs,
            write_reports=True,
        )
        console.print(f"\n[{domain_of(site)}]")
        _print_extract_summary(result, root)
        total_urls += len(result.records)
        total_occurrences += sum(record.count for record in result.records)
        for record in result.records:
            domains[record.domain] = domains.get(record.domain, 0) + record.count
    if len(sites) > 1:
        console.print("\nAll sites summary:")
        console.print(f"Sites scanned: {len(sites)}")
        console.print(f"External links: {total_urls} unique URL records, {total_occurrences} total occurrences")
        console.print(f"External domains: {len(domains)}")


def _replace_for_sites(
    sites: list[str],
    urls: list[str],
    output_directory: str,
    *,
    execute: bool,
    include_domain: list[str] | None,
    skip_domain: list[str] | None,
) -> None:
    if not urls:
        raise typer.BadParameter("Pass at least one --url.")
    total_replacements = 0
    total_files = 0
    mode = "changed" if execute else "would change"
    source = "random URL list" if len(urls) > 1 else urls[0]
    for site in sites:
        root = _site_root(site, output_directory)
        result = replace_external_links(
            root,
            site,
            urls[0],
            execute=execute,
            include_domains=include_domain or [],
            skip_domains=skip_domain or [],
            replacement_urls=urls if len(urls) > 1 else None,
        )
        report_dir = root / "_reports"
        write_json(report_dir / ("replacement-execute.json" if execute else "replacement-dry-run.json"), result)
        total_replacements += result.total_replacements
        total_files += result.files_changed
        console.print(f"{root}: {mode} {result.total_replacements} external navigation links in {result.files_changed} files")
        if execute and result.backup_directory:
            console.print(f"Backups: {result.backup_directory}")
    console.print(f"Replacement source: {source}")
    if len(sites) > 1:
        console.print(f"All sites summary: {mode} {total_replacements} links in {total_files} files across {len(sites)} sites")


@app.command("copy")
def copy_command(
    site: str | None = typer.Option(None, "--site", help="Site URL to copy."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    config: Path | None = typer.Option(None, "--config", exists=True, dir_okay=False, help="Config JSON path."),
    force_rendering: str | None = typer.Option(None, "--force-rendering", help="Force ssr, csr, or hybrid."),
    resume: bool = typer.Option(False, "--resume", help="Resume from saved crawl state and skip completed work."),
) -> None:
    crawl_command(site=site, file=file, config=config, force_rendering=force_rendering, resume=resume)


@app.command("extract")
def extract_command(
    site: str | None = typer.Option(None, "--site", help="Copied site domain or original URL."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
    include_form_actions: bool = typer.Option(False, "--include-form-actions", help="Include form action links."),
    include_area_hrefs: bool = typer.Option(False, "--include-area-hrefs", help="Include image-map area links."),
) -> None:
    _extract_for_sites(
        _sites_for_offline(site, file),
        output_directory,
        include_form_actions=include_form_actions,
        include_area_hrefs=include_area_hrefs,
    )


@app.command("extract-external")
def extract_external_command(
    site: str | None = typer.Option(None, "--site", help="Copied site domain or original URL."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
    include_form_actions: bool = typer.Option(False, "--include-form-actions", help="Include form action links."),
    include_area_hrefs: bool = typer.Option(False, "--include-area-hrefs", help="Include image-map area links."),
) -> None:
    extract_command(
        site=site,
        file=file,
        output_directory=output_directory,
        include_form_actions=include_form_actions,
        include_area_hrefs=include_area_hrefs,
    )


@app.command("replace")
def replace_command(
    site: str | None = typer.Option(None, "--site", help="Copied site domain or original URL."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    url: list[str] = typer.Option(..., "--url", help="Replacement URL. Repeat --url for a random list."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
    execute: bool = typer.Option(False, "--execute", help="Modify files. Without this, only reports planned changes."),
    include_domain: list[str] = typer.Option(None, "--include-domain", help="Only replace these domains."),
    skip_domain: list[str] = typer.Option(None, "--skip-domain", help="Skip these domains."),
) -> None:
    urls = [item for item in url if item]
    _replace_for_sites(
        _sites_for_offline(site, file),
        urls,
        output_directory,
        execute=execute,
        include_domain=include_domain,
        skip_domain=skip_domain,
    )


@app.command("change-url")
def change_url_command(
    site: str | None = typer.Option(None, "--site", help="Copied site domain or original URL."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    url: list[str] = typer.Option(..., "--url", help="Replacement URL. Repeat --url for a random list."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
    execute: bool = typer.Option(False, "--execute", help="Modify files. Without this, only reports planned changes."),
    include_domain: list[str] = typer.Option(None, "--include-domain", help="Only replace these domains."),
    skip_domain: list[str] = typer.Option(None, "--skip-domain", help="Skip these domains."),
) -> None:
    replace_command(
        site=site,
        file=file,
        url=url,
        output_directory=output_directory,
        execute=execute,
        include_domain=include_domain,
        skip_domain=skip_domain,
    )


@app.command("detect-rendering")
def detect_rendering_command(
    site: str = typer.Option(..., "--site", help="Site URL to classify."),
    output_directory: str = typer.Option("output", "--output-directory", help="Directory for cached reports."),
    timeout_seconds: float = typer.Option(30, "--timeout-seconds", help="HTTP timeout."),
) -> None:
    report = asyncio.run(detect_rendering(site, timeout_seconds))
    report_dir = Path(output_directory) / report.domain / "_reports"
    write_json(report_dir / "rendering.json", report)
    console.print(f"{report.domain}: {report.rendering_type} ({', '.join(report.reasons) or 'no strong signals'})")


@app.command("crawl")
def crawl_command(
    site: str | None = typer.Option(None, "--site", help="Site URL to crawl."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    config: Path | None = typer.Option(None, "--config", exists=True, dir_okay=False, help="Config JSON path."),
    force_rendering: str | None = typer.Option(None, "--force-rendering", help="Force ssr, csr, or hybrid."),
    resume: bool = typer.Option(False, "--resume", help="Resume from saved crawl state and skip completed work."),
) -> None:
    crawler_config = _load_config(config, site, file)
    if force_rendering not in {None, "ssr", "csr", "hybrid"}:
        raise typer.BadParameter("--force-rendering must be ssr, csr, or hybrid.")
    if site and not file:
        results = [asyncio.run(crawl_site(crawler_config, crawler_config.sites[0], force_rendering=force_rendering, resume=resume))]
    else:
        results = asyncio.run(crawl_many(crawler_config, force_rendering=force_rendering, resume=resume))
    for result in results:
        console.print(
            f"{result.domain}: saved {result.pages_saved} pages, {result.assets_downloaded} assets to {result.output_directory}"
        )
        if result.resumed:
            console.print(
                f"Resume skipped {result.pages_skipped_by_resume} completed pages and {result.assets_skipped_by_resume} completed assets."
            )


@app.command("extract-external-links")
def extract_external_links_command(
    site: str | None = typer.Option(None, "--site", help="Copied site domain or original URL."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
    include_form_actions: bool = typer.Option(False, "--include-form-actions", help="Include form action links."),
    include_area_hrefs: bool = typer.Option(False, "--include-area-hrefs", help="Include image-map area links."),
) -> None:
    extract_command(
        site=site,
        file=file,
        output_directory=output_directory,
        include_form_actions=include_form_actions,
        include_area_hrefs=include_area_hrefs,
    )


@app.command("replace-external-links")
def replace_external_links_command(
    site: str | None = typer.Option(None, "--site", help="Copied site domain or original URL."),
    file: Path | None = typer.Option(None, "--file", exists=True, dir_okay=False, help="Text file with one URL per line."),
    url: str = typer.Option(..., "--url", help="Replacement URL."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
    execute: bool = typer.Option(False, "--execute", help="Modify files. Without this, only reports planned changes."),
    include_domain: list[str] = typer.Option(None, "--include-domain", help="Only replace these domains."),
    skip_domain: list[str] = typer.Option(None, "--skip-domain", help="Skip these domains."),
) -> None:
    _replace_for_sites(
        _sites_for_offline(site, file),
        [url],
        output_directory,
        execute=execute,
        include_domain=include_domain,
        skip_domain=skip_domain,
    )


@app.command("verify-offline")
def verify_offline_command(
    site: str = typer.Option(..., "--site", help="Copied site domain or original URL."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
) -> None:
    root = _site_root(site, output_directory)
    result = verify_offline_site(root, write_report=True)
    status = "passed" if result.ok else "failed"
    console.print(f"{root}: verification {status}")
    if not result.ok:
        console.print(
            f"missing assets={len(result.missing_resources)}, broken links={len(result.broken_local_links)}, external resources={len(result.unresolved_external_resources)}"
        )


@app.command("report")
def report_command(
    site: str = typer.Option(..., "--site", help="Copied site domain or original URL."),
    output_directory: str = typer.Option("output", "--output-directory", help="Output directory."),
) -> None:
    report_dir = _site_root(site, output_directory) / "_reports"
    if not report_dir.exists():
        raise typer.BadParameter(f"No reports found at {report_dir}")
    for report in sorted(report_dir.glob("*.json")):
        payload = read_json(report)
        if isinstance(payload, dict):
            summary = ", ".join(str(key) for key in list(payload)[:5])
        else:
            summary = f"{len(payload)} records" if hasattr(payload, "__len__") else "report"
        console.print(f"{report.name}: {summary}")
