from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


DEFAULT_ALLOWED_EXTENSIONS = [
    ".html",
    ".htm",
    ".php",
    ".asp",
    ".aspx",
    ".jsp",
    ".css",
    ".js",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".avif",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".otf",
    ".pdf",
    ".doc",
    ".docx",
    ".zip",
    ".mp4",
    ".webm",
    ".mp3",
    ".wav",
    ".json",
    ".xml",
    ".txt",
    ".map",
]


class ReplacementRule(BaseModel):
    domains: list[str] = Field(default_factory=list)
    skip_domains: list[str] = Field(default_factory=list)
    replacement_url: str | None = None


class CrawlerConfig(BaseModel):
    sites: list[str]
    output_directory: str = "output"
    max_pages: int = Field(default=500, gt=0)
    max_depth: int = Field(default=5, ge=0)
    request_concurrency: int = Field(default=16, gt=0)
    browser_concurrency: int = Field(default=2, gt=0)
    asset_concurrency: int = Field(default=16, gt=0)
    timeout_seconds: float = Field(default=30, gt=0)
    retries: int = Field(default=3, ge=0)
    delay_min_seconds: float = Field(default=0.25, ge=0)
    delay_max_seconds: float = Field(default=1.5, ge=0)
    allowed_extensions: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_EXTENSIONS))
    skip_domains: list[str] = Field(default_factory=list)
    download_external_assets: bool = True
    replacement_url: str = ""
    replacement_rules: list[ReplacementRule] = Field(default_factory=list)
    robots_policy: Literal["respect", "ignore"] = "respect"
    user_agent: str = "PythonAsyncOfflineCopier/0.1"
    log_level: str = "INFO"
    include_form_actions: bool = False
    include_area_hrefs: bool = False

    @field_validator("sites")
    @classmethod
    def normalize_sites(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("sites must contain at least one site")
        normalized = []
        for site in value:
            with_scheme = site if site.startswith(("http://", "https://")) else f"https://{site}"
            normalized.append(with_scheme.rstrip("/"))
        return normalized

    @field_validator("allowed_extensions")
    @classmethod
    def normalize_extensions(cls, value: list[str]) -> list[str]:
        return [ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in value]

    @field_validator("skip_domains")
    @classmethod
    def normalize_domains(cls, value: list[str]) -> list[str]:
        return [domain.lower() for domain in value]

    @model_validator(mode="after")
    def validate_delays(self) -> "CrawlerConfig":
        if self.delay_max_seconds < self.delay_min_seconds:
            raise ValueError("delay_max_seconds must be >= delay_min_seconds")
        return self


def load_config(path: str | Path = "crawler.config.json") -> CrawlerConfig:
    return CrawlerConfig.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
