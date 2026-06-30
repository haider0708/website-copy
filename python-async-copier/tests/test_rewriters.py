from pathlib import Path

from python_async_copier.downloader.path_mapper import PathMapper
from python_async_copier.rewrite.css_rewriter import rewrite_css
from python_async_copier.rewrite.html_rewriter import rewrite_html


def test_html_rewriter_rewrites_internal_links_assets_and_srcset(tmp_path: Path):
    mapper = PathMapper(tmp_path, "https://example.com")
    html = """
    <html><head><link rel="stylesheet" href="/style.css"><meta property="og:image" content="https://cdn.example.net/og.png"></head>
    <body><a href="/about">About</a><a href="https://external.test/a">External</a><img src="/img/a.png" srcset="/img/a.png 1x, https://cdn.example.net/b.png 2x"><script src="/app.js"></script></body></html>
    """

    result = rewrite_html(html, "https://example.com/index.html", mapper, download_external_assets=True)

    assert 'href="about.html"' in result.html
    assert 'href="https://external.test/a"' in result.html
    assert 'src="img/a.png"' in result.html
    assert "_cdn/cdn.example.net/og.png" in result.html
    assert "https://example.com/about" in result.discovered_internal_urls
    assert "https://example.com/style.css" in result.asset_urls
    assert "https://cdn.example.net/b.png" in result.asset_urls


def test_css_rewriter_rewrites_url_and_imports(tmp_path: Path):
    mapper = PathMapper(tmp_path, "https://example.com")
    css_path = mapper.local_path("https://example.com/css/site.css")
    css = '@import "/css/theme.css"; .hero{background:url("https://cdn.example.net/img/bg.png?v=1")} .logo{background:url("../img/logo.svg")}'

    result = rewrite_css(css, "https://example.com/css/site.css", css_path, mapper, download_external_assets=True)

    assert '@import "theme.css"' in result.css
    assert '../_cdn/cdn.example.net/img/bg_38609a28.png' in result.css
    assert 'url("../img/logo.svg")' in result.css
    assert "https://example.com/css/theme.css" in result.asset_urls
    assert "https://cdn.example.net/img/bg.png?v=1" in result.asset_urls
