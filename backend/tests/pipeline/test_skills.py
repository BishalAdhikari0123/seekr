import pytest

from app.pipeline.skills import SkillExtractor


def test_skill_extractor_normalizes_aliases_and_avoids_substring_matches() -> None:
    extractor = SkillExtractor()

    skills = extractor.extract(
        "Built APIs with JS and PostgreSQL; used sklearn. The word sqlserver is unrelated."
    )

    assert skills == ["JavaScript", "PostgreSQL", "scikit-learn"]


def test_skill_extractor_matches_html_text_and_custom_aliases() -> None:
    extractor = SkillExtractor({"llm": "Large Language Models"})

    skills = extractor.extract("<p>LLM systems and Large Language Models</p>")

    assert skills == ["Large Language Models"]


def test_skill_extractor_rejects_empty_alias_map() -> None:
    with pytest.raises(ValueError, match="at least one"):
        SkillExtractor({})
