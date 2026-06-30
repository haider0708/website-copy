from pathlib import Path

from python_async_copier.downloader.path_mapper import PathMapper
from python_async_copier.rewrite.url_normalizer import absolute_url, normalize_url, same_domain


def test_url_normalization_and_domain_comparison():
    assert normalize_url("HTTPS://WWW.Example.COM//Blog/?q=1#top") == "https://www.example.com/Blog/?q=1"
    assert absolute_url("//cdn.example.com/a.js", "https://example.com") == "https://cdn.example.com/a.js"
    assert same_domain("https://www.example.com/a", "https://example.com") is True
    assert same_domain("https://cdn.example.com/a", "https://example.com") is False


def test_path_mapper_maps_pages_assets_and_cdn(tmp_path: Path):
    mapper = PathMapper(tmp_path, "https://example.com")

    assert mapper.local_path("https://example.com/") == tmp_path / "example.com" / "index.html"
    assert mapper.local_path("https://example.com/blog/post").name == "post.html"
    assert mapper.local_path("https://example.com/search?q=test").name == "search_e33b78ef.html"

    cdn = mapper.local_path("https://cdn.example.net/lib/app.css?v=1", as_cdn=True)
    assert cdn.parts[-4:] == ("_cdn", "cdn.example.net", "lib", "app_38609a28.css")
    assert mapper.relative_from(mapper.local_path("https://example.com/blog/"), mapper.local_path("https://example.com/style.css")) == "../style.css"
