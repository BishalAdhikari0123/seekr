from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv


def load_local_environment() -> None:
    """Load the repository's local .env without overriding shell variables."""
    repository_root = Path(__file__).resolve().parents[3]
    load_dotenv(repository_root / ".env", override=False)
