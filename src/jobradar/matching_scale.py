"""Human-readable match scale for raw cosine similarity.

Embedding similarities live in a narrow band (gemini-embedding-001: ~0.70 for unrelated job texts,
~0.90 for near-identical ones), so showing "0.86" or "86%" would mislead. The band is stretched
linearly onto 0-100 and clamped; the bounds come from settings so they can be re-calibrated.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MatchLevel:
    key: str  # CSS suffix: high / good / mid / low
    label: str


LEVELS = (
    (75, MatchLevel("high", "bardzo dobre")),
    (55, MatchLevel("good", "dobre")),
    (35, MatchLevel("mid", "częściowe")),
    (0, MatchLevel("low", "słabe")),
)


def match_percent(similarity: float, low: float, high: float) -> int:
    if high <= low:
        raise ValueError("high must be greater than low")
    scaled = (similarity - low) / (high - low) * 100
    return round(min(max(scaled, 0.0), 100.0))


def match_level(percent: int) -> MatchLevel:
    for threshold, level in LEVELS:
        if percent >= threshold:
            return level
    raise AssertionError("unreachable")
