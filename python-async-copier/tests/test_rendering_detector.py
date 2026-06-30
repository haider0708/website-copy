from python_async_copier.rendering_detector import analyze_html, classify_signals, compare_raw_and_rendered


def test_classifies_content_rich_html_as_ssr():
    html = "<html><body><main><a href='/a'>A</a>" + "<p>Useful content here.</p>" * 80 + "</main></body></html>"
    report = classify_signals("https://example.com", analyze_html(html))

    assert report.rendering_type == "ssr"
    assert "raw-html-has-meaningful-content" in report.reasons


def test_classifies_app_shell_as_csr():
    html = "<html><body><div id='root'></div><script src='/main.js'></script><script>window.__vite_plugin_react_preamble_installed__=true</script></body></html>"
    report = classify_signals("https://example.com", analyze_html(html))

    assert report.rendering_type == "csr"
    assert "app-shell-detected" in report.reasons


def test_rendered_growth_classifies_hybrid():
    raw = analyze_html("<html><body><div id='app'></div><script src='/app.js'></script></body></html>")
    rendered = analyze_html("<html><body><div id='app'><a href='/a'>A</a>" + "<p>Rendered.</p>" * 60 + "</div></body></html>")

    assert compare_raw_and_rendered("https://example.com", raw, rendered).rendering_type == "hybrid"
