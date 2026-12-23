"""Pydantic frontmatter boundary and YAML parsing behavior."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from pdikit.skills.frontmatter import SkillFrontmatter, parse_frontmatter


def test_frontmatter_model_accepts_spec_fields_and_metadata_strings() -> None:
    model = SkillFrontmatter.model_validate(
        {
            "name": "demo-skill",
            "description": "Demo description.",
            "license": "MIT",
            "compatibility": "Requires the pdikit CLI.",
            "metadata": {"pdikit.skill-version": "0.1.0"},
        }
    )

    assert model.name == "demo-skill"
    assert model.metadata == {"pdikit.skill-version": "0.1.0"}


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Demo", "description": "x"},
        {"name": "bad_name", "description": "x"},
        {"name": "bad--name", "description": "x"},
        {"name": "x" * 65, "description": "x"},
        {"name": "demo", "description": ""},
        {"name": "demo", "description": "x" * 1025},
        {"name": "demo", "description": "x", "compatibility": "x" * 501},
        {"name": "demo", "description": "x", "license": 123},
        {"name": "demo", "description": "x", "metadata": {"version": 1}},
        {"name": "demo", "description": "x", "version": "0.1.0"},
    ],
)
def test_frontmatter_model_rejects_invalid_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SkillFrontmatter.model_validate(payload)


def test_parse_frontmatter_resolves_folded_description_and_keeps_body() -> None:
    text = (
        "---\n"
        "name: demo\n"
        "description: >\n"
        "  A folded description that spans\n"
        "  two source lines.\n"
        "license: MIT\n"
        "---\n"
        "# Body\n"
    )

    parsed = parse_frontmatter(text)

    assert parsed.issues == ()
    assert parsed.model is not None
    assert parsed.model.description == "A folded description that spans two source lines.\n"
    assert parsed.body == "# Body\n"


def test_parse_frontmatter_reports_missing_unclosed_and_duplicate_fields() -> None:
    missing = parse_frontmatter("# No frontmatter\n")
    unclosed = parse_frontmatter("---\nname: demo\ndescription: x\n")
    duplicate = parse_frontmatter("---\nname: demo\nname: other\ndescription: x\n---\nBody\n")

    assert missing.model is None
    assert missing.issues[0].message.startswith("SKILL.md must start")
    assert unclosed.model is None
    assert unclosed.issues[0].message.startswith("SKILL.md has an unclosed")
    assert duplicate.model is None
    assert any("Duplicate frontmatter field" in issue.message for issue in duplicate.issues)
