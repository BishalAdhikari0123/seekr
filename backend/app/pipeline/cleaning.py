from __future__ import annotations

import html
import re
import unicodedata
from decimal import Decimal
from html.parser import HTMLParser

from pydantic import ConfigDict

from app.connectors.base import RawJob

_WHITESPACE = re.compile(r"\s+")
_TITLE_ABBREVIATIONS = (
    (re.compile(r"\bml\b", re.IGNORECASE), "machine learning"),
)
_COMPANY_SUFFIXES = {
    "inc",
    "incorporated",
    "llc",
    "ltd",
    "limited",
    "plc",
    "corp",
    "corporation",
}
_SENIORITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("executive", re.compile(r"\b(?:chief|executive|c-suite)\b", re.IGNORECASE)),
    ("director", re.compile(r"\bdirector\b", re.IGNORECASE)),
    ("manager", re.compile(r"\bmanager\b", re.IGNORECASE)),
    ("principal", re.compile(r"\bprincipal\b", re.IGNORECASE)),
    ("staff", re.compile(r"\bstaff\b", re.IGNORECASE)),
    ("lead", re.compile(r"\blead\b", re.IGNORECASE)),
    ("senior", re.compile(r"\b(?:senior|sr\.?)\b", re.IGNORECASE)),
    ("mid", re.compile(r"\b(?:mid(?:-level)?|intermediate)\b", re.IGNORECASE)),
    ("junior", re.compile(r"\b(?:junior|jr\.?|entry[- ]level)\b", re.IGNORECASE)),
    ("intern", re.compile(r"\b(?:intern|internship)\b", re.IGNORECASE)),
)
_WORK_MODE_ALIASES = {
    "remote": "remote",
    "fully remote": "remote",
    "remote-first": "remote",
    "work from home": "remote",
    "hybrid": "hybrid",
    "on-site": "on_site",
    "onsite": "on_site",
    "in-office": "on_site",
    "office-based": "on_site",
}
_WORK_MODE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("remote", re.compile(r"\b(?:remote|telecommute|work from home)\b", re.IGNORECASE)),
    ("hybrid", re.compile(r"\bhybrid\b", re.IGNORECASE)),
    ("on_site", re.compile(r"\b(?:on[- ]?site|in[- ]office|office[- ]based)\b", re.IGNORECASE)),
)
_SALARY_PERIOD_ALIASES = {
    "annual": "year",
    "annually": "year",
    "year": "year",
    "yearly": "year",
    "per annum": "year",
    "p.a.": "year",
    "monthly": "month",
    "month": "month",
    "per month": "month",
    "weekly": "week",
    "week": "week",
    "per week": "week",
    "daily": "day",
    "day": "day",
    "per day": "day",
    "hourly": "hour",
    "hour": "hour",
    "per hour": "hour",
}


class _PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


class _DescriptionParser(HTMLParser):
    _BLOCK_TAGS = {
        "article",
        "blockquote",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "ol",
        "p",
        "section",
        "ul",
    }
    _IGNORED_TAGS = {"script", "style", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored_depth = 0

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag in self._IGNORED_TAGS:
            self._ignored_depth += 1
            return
        if self._ignored_depth:
            return
        if tag in self._BLOCK_TAGS or tag in {"br", "hr"}:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("• ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._IGNORED_TAGS and self._ignored_depth:
            self._ignored_depth -= 1
            return
        if not self._ignored_depth and tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth:
            self.parts.append(data)


class JobCleaningError(ValueError):
    """Raised when a source listing contains invalid or contradictory values."""


class CleanedJob(RawJob):
    """A normalized listing ready for deduplication and downstream processing."""

    model_config = ConfigDict(frozen=True)

    normalized_title: str
    normalized_company: str
    company_key: str


def _plain_text(value: str) -> str:
    decoded = value
    for _ in range(2):
        decoded = html.unescape(decoded)
    parser = _PlainTextParser()
    parser.feed(decoded)
    return _WHITESPACE.sub(" ", " ".join(parser.parts)).strip()


def normalize_description(value: str) -> str:
    """Convert plain, HTML, or entity-escaped HTML descriptions to readable text."""
    decoded = value
    for _ in range(2):
        decoded = html.unescape(decoded)
    parser = _DescriptionParser()
    parser.feed(decoded)
    parser.close()
    lines = (_WHITESPACE.sub(" ", line).strip() for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


def normalize_title(value: str) -> str:
    """Clean common markup and whitespace from a source job title."""
    cleaned = _plain_text(value)
    cleaned = cleaned.replace("**", "").replace("__", "")
    return _WHITESPACE.sub(" ", cleaned).strip()


def normalize_title_key(value: str) -> str:
    """Create a comparison title key with common role abbreviations expanded."""
    normalized = normalize_title(value).casefold()
    for pattern, replacement in _TITLE_ABBREVIATIONS:
        normalized = pattern.sub(replacement, normalized)
    return normalized


def normalize_company(value: str) -> tuple[str, str]:
    """Return a display name and comparison key with common legal suffixes removed."""
    display_name = _plain_text(value)
    key = display_name.casefold().replace("&", " and ")
    key = "".join(
        character
        for character in unicodedata.normalize("NFKD", key)
        if not unicodedata.combining(character)
    )
    key = re.sub(r"[^\w]+", " ", key).replace("_", " ")
    tokens = key.split()
    while tokens and tokens[-1] in _COMPANY_SUFFIXES:
        tokens.pop()
    return display_name, " ".join(tokens)


def normalize_location(value: str | None) -> str | None:
    """Trim markup and whitespace while preserving source location wording."""
    if not value:
        return None
    cleaned = _plain_text(value)
    return cleaned or None


def normalize_work_mode(
    source_value: str | None,
    title: str,
    location: str | None,
) -> str | None:
    """Normalize explicit work-mode terms without inferring from job descriptions."""
    if source_value:
        normalized = _WHITESPACE.sub(" ", source_value.strip().casefold())
        alias_value = _WORK_MODE_ALIASES.get(normalized)
        if alias_value:
            return alias_value
        slug = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
        return slug or None

    text = " ".join(part for part in (title, location or "") if part)
    matches = {
        mode for mode, pattern in _WORK_MODE_PATTERNS if pattern.search(text)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def normalize_seniority(value: str) -> str | None:
    """Map common title seniority markers to a small stable vocabulary."""
    for seniority, pattern in _SENIORITY_PATTERNS:
        if pattern.search(value):
            return seniority
    return None


def normalize_salary_period(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    normalized = _WHITESPACE.sub(" ", value.strip().casefold())
    return _SALARY_PERIOD_ALIASES.get(normalized, normalized.replace(" ", "_"))


def _validate_salary(
    minimum: Decimal | None,
    maximum: Decimal | None,
    currency: str | None,
) -> str | None:
    for name, amount in (("minimum", minimum), ("maximum", maximum)):
        if amount is not None and not amount.is_finite():
            raise JobCleaningError(f"{name} salary must be finite")
        if amount is not None and amount < 0:
            raise JobCleaningError(f"{name} salary must not be negative")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise JobCleaningError("minimum salary exceeds maximum salary")
    if currency is None:
        return None
    normalized_currency = currency.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", normalized_currency):
        raise JobCleaningError("salary currency must be a three-letter code")
    return normalized_currency


def clean_job(job: RawJob) -> CleanedJob:
    """Normalize one source listing and reject contradictory salary data."""
    title = normalize_title(job.title)
    if not title:
        raise JobCleaningError("job title is empty after normalization")
    company_name, company_key = normalize_company(job.company_name)
    if not company_name or not company_key:
        raise JobCleaningError("company name is empty after normalization")
    if not job.canonical_url.strip():
        raise JobCleaningError("canonical job URL is empty")
    currency = _validate_salary(
        job.minimum_salary,
        job.maximum_salary,
        job.salary_currency,
    )
    location = normalize_location(job.location)
    fields = job.model_dump()
    fields.update(
        title=title,
        company_name=company_name,
        description=normalize_description(job.description),
        normalized_title=normalize_title_key(title),
        normalized_company=company_name.casefold(),
        company_key=company_key,
        location=location,
        work_mode=normalize_work_mode(job.work_mode, title, location),
        seniority=normalize_seniority(title),
        salary_currency=currency,
        salary_period=normalize_salary_period(job.salary_period),
    )
    return CleanedJob(**fields)


def clean_jobs(jobs: list[RawJob]) -> list[CleanedJob]:
    """Clean each listing in order; the first invalid listing raises an explicit error."""
    return [clean_job(job) for job in jobs]
