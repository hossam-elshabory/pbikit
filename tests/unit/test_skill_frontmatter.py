"""Pydantic frontmatter boundary and YAML parsing behavior."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import pbikit
from pbikit.skills import SkillFrontmatter, parse_frontmatter


def test_frontmatter_model_accepts_spec_fields_and_metadata_strings() -> None:
    model = SkillFrontmatter.model_validate(
        {
            "name": "demo-skill",
            "description": "Demo description.",
            "license": "MIT",
            "compatibility": "Requires the pbikit CLI.",
            "metadata": {"pbikit.skill-version": pbikit.__version__},
        }
    )

    assert model.name == "demo-skill"
    assert model.metadata == {"pbikit.skill-version": pbikit.__version__}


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
        {"name": "demo", "description": "x", "version": pbikit.__version__},
    ],
)
def test_frontmatter_model_rejects_invalid_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SkillFrontmatter.model_validate(payload)


def test_parse_frontmatter_resolves_folded_description() -> None:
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


def test_parse_frontmatter_keeps_markdown_body() -> None:
    text = "---\nname: demo\ndescription: Demo description.\n---\n# Body\n"

    parsed = parse_frontmatter(text)

    assert parsed.body == "# Body\n"


def test_parse_frontmatter_reports_missing_delimiters() -> None:
    parsed = parse_frontmatter("# No frontmatter\n")

    assert parsed.model is None
    assert parsed.issues[0].message.startswith("SKILL.md must start")


def test_parse_frontmatter_reports_unclosed_frontmatter() -> None:
    parsed = parse_frontmatter("---\nname: demo\ndescription: x\n")

    assert parsed.model is None
    assert parsed.issues[0].message.startswith("SKILL.md has an unclosed")


def test_parse_frontmatter_reports_duplicate_fields() -> None:
    parsed = parse_frontmatter("---\nname: demo\nname: other\ndescription: x\n---\nBody\n")

    assert parsed.model is None
    assert any("Duplicate frontmatter field" in issue.message for issue in parsed.issues)


def test_parse_frontmatter_rejects_non_mapping_frontmatter() -> None:
    parsed = parse_frontmatter("---\n- item\n---\nBody\n")

    assert parsed.model is None
    assert [issue.message for issue in parsed.issues] == ["Frontmatter must be a YAML mapping."]
    assert parsed.issues[0].hint == "Define fields such as name and description in a YAML mapping."
