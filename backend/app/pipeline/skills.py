from __future__ import annotations

import re
from collections.abc import Mapping

from app.connectors.base import RawJob
from app.pipeline.cleaning import _plain_text

DEFAULT_SKILL_ALIASES: dict[str, str] = {
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud Platform",
    "google cloud": "Google Cloud Platform",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "typescript": "TypeScript",
    "ts": "TypeScript",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "scikit-learn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "react": "React",
    "react.js": "React",
    "reactjs": "React",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "python": "Python",
    "py": "Python",
    "sql": "SQL",
    "machine learning": "Machine Learning",
    "ml": "Machine Learning",
}


class SkillExtractor:
    """Extract canonical skills using word-bounded taxonomy aliases."""

    def __init__(self, aliases: Mapping[str, str] | None = None) -> None:
        source_aliases = aliases if aliases is not None else DEFAULT_SKILL_ALIASES
        normalized_aliases: dict[str, str] = {}
        for alias, canonical in source_aliases.items():
            clean_alias = alias.strip().casefold()
            clean_canonical = canonical.strip()
            if not clean_alias or not clean_canonical:
                raise ValueError("skill aliases and canonical names must be non-empty")
            existing = normalized_aliases.get(clean_alias)
            if existing is not None and existing != clean_canonical:
                raise ValueError(f"conflicting canonical names for skill alias: {alias}")
            normalized_aliases[clean_alias] = clean_canonical
            normalized_aliases.setdefault(clean_canonical.casefold(), clean_canonical)
        if not normalized_aliases:
            raise ValueError("at least one skill alias is required")
        self._patterns: list[tuple[re.Pattern[str], str]] = []
        for alias, canonical in sorted(
            normalized_aliases.items(),
            key=lambda item: len(item[0]),
            reverse=True,
        ):
            escaped_alias = re.escape(alias).replace(r"\ ", r"\s+")
            pattern = re.compile(r"(?<!\w)" + escaped_alias + r"(?!\w)", re.IGNORECASE)
            self._patterns.append((pattern, canonical))

    def extract(self, text: str) -> list[str]:
        """Return unique canonical skills ordered by first occurrence."""
        plain_text = _plain_text(text)
        matches: list[tuple[int, int, str]] = []
        for pattern, canonical in self._patterns:
            for match in pattern.finditer(plain_text):
                if any(
                    match.start() < end and start < match.end()
                    for start, end, _ in matches
                ):
                    continue
                matches.append((match.start(), match.end(), canonical))
        matches.sort(key=lambda item: item[0])

        found: list[str] = []
        seen: set[str] = set()
        for _, _, canonical in matches:
            key = canonical.casefold()
            if key not in seen:
                seen.add(key)
                found.append(canonical)
        return found

    def extract_from_job(self, job: RawJob) -> list[str]:
        """Extract skills from a source job's title and description."""
        return self.extract(f"{job.title}\n{job.description}")
