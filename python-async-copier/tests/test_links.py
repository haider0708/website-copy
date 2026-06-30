from pathlib import Path

from python_async_copier.links.external_link_extractor import extract_external_links
from python_async_copier.links.external_link_replacer import ReplacementRule, replace_external_links


def test_external_link_extractor_ignores_resources(tmp_path: Path):
    html = tmp_path / "index.html"
    html.write_text('<a href="https://external.test/a">A</a><img src="https://cdn.test/i.png"><form action="https://forms.test/post"></form>', encoding="utf-8")

    result = extract_external_links(tmp_path, "example.com", include_form_actions=True)

    assert sorted(record.domain for record in result.records) == ["external.test", "forms.test"]
    assert all("cdn.test" not in record.url for record in result.records)


def test_replacer_dry_run_and_execute_with_rules(tmp_path: Path):
    html = tmp_path / "index.html"
    html.write_text('<a href="https://one.test/a">One</a><a href="https://skip.test/a">Skip</a><img src="https://cdn.test/i.png">', encoding="utf-8")

    dry = replace_external_links(tmp_path, "example.com", "https://fallback.test", execute=False)
    assert dry.total_replacements == 2
    assert "https://one.test/a" in html.read_text(encoding="utf-8")

    done = replace_external_links(
        tmp_path,
        "example.com",
        "https://fallback.test",
        execute=True,
        skip_domains=["skip.test"],
        replacement_rules=[ReplacementRule(domains=["one.test"], replacement_url="https://one-replacement.test")],
    )
    updated = html.read_text(encoding="utf-8")

    assert done.total_replacements == 1
    assert done.backup_directory is not None
    assert 'href="https://one-replacement.test"' in updated
    assert 'href="https://skip.test/a"' in updated
    assert 'src="https://cdn.test/i.png"' in updated


def test_replacer_can_randomly_choose_from_multiple_urls(tmp_path: Path):
    html = tmp_path / "index.html"
    html.write_text('<a href="https://one.test/a">One</a><a href="https://two.test/a">Two</a>', encoding="utf-8")

    done = replace_external_links(
        tmp_path,
        "example.com",
        "https://fallback.test",
        replacement_urls=["https://first.test", "https://second.test"],
        random_seed=7,
        execute=True,
    )
    updated = html.read_text(encoding="utf-8")

    assert done.total_replacements == 2
    assert "https://one.test/a" not in updated
    assert "https://two.test/a" not in updated
    assert any(url in updated for url in ["https://first.test", "https://second.test"])
    assert all(change.replacement_url in {"https://first.test", "https://second.test"} for change in done.changes)
