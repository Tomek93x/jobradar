"""robots.txt per RFC 9309.

The standard library's urllib.robotparser applies the *first* matching rule and ignores the
`*` and `$` wildcards. Real files rely on both (e.g. No Fluff Jobs starts with `Allow: /`
and then disallows `/pl/posting/`), so it would allow paths the portal forbids. Here the most
specific (longest) matching rule wins, and Allow wins a tie, as RFC 9309 requires.
"""

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit


@dataclass(frozen=True)
class Rule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]


def _compile(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
    return re.compile(regex + ("$" if anchored else ""))


def _normalise_path(path: str) -> str:
    return unquote(path) or "/"


@dataclass
class RobotsTxt:
    groups: dict[str, list[Rule]] = field(default_factory=dict)
    allow_all: bool = False
    disallow_all: bool = False

    @classmethod
    def parse(cls, text: str) -> "RobotsTxt":
        robots = cls()
        agents: list[str] = []
        in_rules = False  # a user-agent line after rules starts a new group
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                for agent in agents:
                    robots.groups.setdefault(agent, [])
            elif key in ("allow", "disallow") and agents:
                in_rules = True
                if not value:
                    continue  # "Disallow:" with no path allows everything
                pattern = _normalise_path(value)
                rule = Rule(key == "allow", pattern, _compile(pattern))
                for agent in agents:
                    robots.groups[agent].append(rule)
            elif agents:
                in_rules = True  # other directives (crawl-delay, content-signal) end the header
        return robots

    def rules_for(self, user_agent: str) -> list[Rule]:
        token = user_agent.lower()
        if token in self.groups:
            return self.groups[token]
        return self.groups.get("*", [])

    def can_fetch(self, user_agent: str, url: str) -> bool:
        if self.disallow_all:
            return False
        if self.allow_all:
            return True
        parts = urlsplit(url)
        path = _normalise_path(parts.path) + (f"?{parts.query}" if parts.query else "")
        best: Rule | None = None
        for rule in self.rules_for(user_agent):
            if rule.regex.match(path) and (
                best is None
                or len(rule.pattern) > len(best.pattern)
                or (len(rule.pattern) == len(best.pattern) and rule.allow)
            ):
                best = rule
        return best is None or best.allow
