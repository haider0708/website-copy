from pathlib import Path

from python_async_copier.crawler.robots import parse_robots_txt
from python_async_copier.verify.offline_verifier import verify_offline_site


def test_robots_parser_honors_longest_matching_rule():
    robots = parse_robots_txt("User-agent: *\nDisallow: /private\nAllow: /private/public\n")

    assert robots.is_allowed("https://example.com/") is True
    assert robots.is_allowed("https://example.com/private/secret") is False
    assert robots.is_allowed("https://example.com/private/public/page") is True


def test_offline_verifier_reports_missing_assets_and_links(tmp_path: Path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "ok.css").write_text("body{}", encoding="utf-8")
    (tmp_path / "index.html").write_text('<link rel="stylesheet" href="assets/ok.css"><img src="assets/missing.png"><a href="missing.html">Missing</a>', encoding="utf-8")

    result = verify_offline_site(tmp_path)

    assert result.ok is False
    assert len(result.missing_resources) == 1
    assert len(result.broken_local_links) == 1
