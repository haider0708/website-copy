import pytest

from python_async_copier.config import CrawlerConfig


def test_config_applies_safe_defaults_and_normalizes_sites():
    config = CrawlerConfig(sites=["example.com"])

    assert config.sites == ["https://example.com"]
    assert config.output_directory == "output"
    assert config.request_concurrency == 16
    assert config.browser_concurrency == 2
    assert config.asset_concurrency == 16
    assert config.robots_policy == "respect"
    assert config.download_external_assets is True
    assert config.include_form_actions is False
    assert ".html" in config.allowed_extensions
    assert ".css" in config.allowed_extensions


def test_config_rejects_invalid_values():
    with pytest.raises(ValueError):
        CrawlerConfig(sites=[], request_concurrency=0, robots_policy="bypass")
