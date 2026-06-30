from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx

from python_async_copier.config import CrawlerConfig


@dataclass(frozen=True)
class RobotsRule:
    path: str
    allow: bool


@dataclass
class RobotsGate:
    rules: list[RobotsRule] = field(default_factory=list)
    allow_all: bool = False

    def is_allowed(self, url: str) -> bool:
        if self.allow_all:
            return True
        path = urlparse(url).path or "/"
        matches = [rule for rule in self.rules if path.startswith(rule.path)]
        if not matches:
            return True
        best = max(matches, key=lambda rule: len(rule.path))
        return best.allow


def parse_robots_txt(text: str, user_agent: str = "*") -> RobotsGate:
    groups: list[tuple[list[str], list[RobotsRule]]] = []
    agents: list[str] = []
    rules: list[RobotsRule] = []

    def flush() -> None:
        nonlocal agents, rules
        if agents or rules:
            groups.append((agents, rules))
        agents = []
        rules = []

    for original in text.splitlines():
        line = original.split("#", 1)[0].strip()
        if not line:
            flush()
            continue
        if ":" not in line:
            continue
        key, value = [part.strip() for part in line.split(":", 1)]
        key = key.lower()
        if key == "user-agent":
            if rules:
                flush()
            agents.append(value.lower())
        elif key in {"allow", "disallow"} and agents:
            if value == "":
                continue
            rules.append(RobotsRule(path=value, allow=key == "allow"))
    flush()

    wanted = user_agent.lower()
    selected: list[RobotsRule] = []
    for group_agents, group_rules in groups:
        if "*" in group_agents or wanted in group_agents:
            selected.extend(group_rules)
    return RobotsGate(selected)


async def load_robots_gate(config: CrawlerConfig, site_url: str, client: httpx.AsyncClient) -> RobotsGate:
    if config.robots_policy == "ignore":
        return RobotsGate(allow_all=True)
    robots_url = urljoin(site_url.rstrip("/") + "/", "robots.txt")
    try:
        response = await client.get(robots_url)
        if response.status_code >= 400:
            return RobotsGate()
        return parse_robots_txt(response.text, config.user_agent)
    except httpx.HTTPError:
        return RobotsGate()
