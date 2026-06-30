from pathlib import Path

from python_async_copier.sites import read_sites_file


def test_read_sites_file_ignores_blanks_comments_and_normalizes(tmp_path: Path):
    sites_file = tmp_path / "websites.txt"
    sites_file.write_text(
        """
        # target websites
        example.com

        https://two.example/path
        http://three.example
        """,
        encoding="utf-8",
    )

    assert read_sites_file(sites_file) == [
        "https://example.com",
        "https://two.example/path",
        "http://three.example",
    ]
