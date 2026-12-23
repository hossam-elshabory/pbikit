"""Skill directory validation rules, references, budgets, and layouts."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from pdikit.skills.validator import (
    validate_bundled_skills,
    validate_external_skills,
    validate_skill_directory,
)

COMPATIBILITY = "Requires the pdikit CLI on PATH; operates offline on local TMDL semantic models."


def _frontmatter(name: str, *, description: str = "Valid skill description.") -> str:
    return f"---\nname: {name}\ndescription: {description}\nlicense: MIT\n---\n"


def _bundled_frontmatter(name: str, *, version: str = "0.1.0") -> str:
    return (
        "---\n"
        f"name: {name}\n"
        'description: "Valid bundled skill description."\n'
        "license: MIT\n"
        f"compatibility: {COMPATIBILITY}\n"
        "metadata:\n"
        f'  pdikit.skill-version: "{version}"\n'
        f'  pdikit.min-cli-version: "{version}"\n'
        "---\n"
    )


def _write_skill(
    root: Path,
    *,
    skill_md: str | None = None,
    frontmatter: str | None = None,
    body: str = "# Skill\n\nBody text.\n",
    files: dict[str, str] | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if skill_md is None:
        skill_md = (frontmatter if frontmatter is not None else _frontmatter(root.name)) + body
    (root / "SKILL.md").write_text(skill_md, encoding="utf-8")
    for relative, content in (files or {}).items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def _messages(root: Path, *, bundled: bool = False, package_version: str | None = None) -> str:
    issues = validate_skill_directory(root, bundled=bundled, package_version=package_version)
    return "\n".join(f"{issue.path} {issue.field or ''} {issue.message}" for issue in issues)


def test_valid_external_skill_passes(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        body=("# Demo\n\nRead [pitfalls](references/pitfalls.md) when details are needed.\n"),
        files={"references/pitfalls.md": "# Pitfalls\n\nDetails.\n"},
    )

    assert validate_skill_directory(root) == ()


def test_name_must_match_directory(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        frontmatter=_frontmatter("other-name"),
    )

    messages = _messages(root)

    assert "must match directory name" in messages


def test_name_must_be_lowercase_ascii_hyphenated(tmp_path: Path) -> None:
    root = _write_skill(tmp_path / "Bad_Name", frontmatter=_frontmatter("Bad_Name"))

    messages = _messages(root)

    assert "String should match pattern" in messages


def test_exact_skill_md_casing_and_presence(tmp_path: Path) -> None:
    root = tmp_path / "demo-skill"
    root.mkdir()
    (root / "skill.md").write_text(_frontmatter("demo-skill"), encoding="utf-8")

    messages = _messages(root)

    assert "must be named exactly 'SKILL.md'" in messages

    missing = tmp_path / "empty-skill"
    missing.mkdir()
    assert "is missing 'SKILL.md'" in _messages(missing)


@pytest.mark.parametrize(
    "bad_key",
    ["version: 0.1.0\n", "min_cli_version: 0.1.0\n", "disable-model-invocation: true\n"],
)
def test_unknown_top_level_keys_are_rejected(tmp_path: Path, bad_key: str) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        frontmatter=(
            f"---\nname: demo-skill\ndescription: Valid description.\nlicense: MIT\n{bad_key}---\n"
        ),
    )

    messages = _messages(root)

    assert "Unknown frontmatter field" in messages


def test_non_string_metadata_value_is_rejected(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        frontmatter=(
            "---\n"
            "name: demo-skill\n"
            "description: Valid description.\n"
            "metadata:\n"
            "  pdikit.skill-version: 1\n"
            "---\n"
        ),
    )

    messages = _messages(root)

    assert "metadata" in messages


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('description: ""\n', "description"),
        ("description: " + "x" * 1025 + "\n", "description"),
        ("description: Valid.\ncompatibility: " + "x" * 501 + "\n", "compatibility"),
        ("description: Valid.\nlicense: 123\n", "license"),
    ],
)
def test_invalid_description_compatibility_and_license_rejected(
    tmp_path: Path,
    line: str,
    expected: str,
) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        frontmatter=(f"---\nname: demo-skill\n{line}---\n"),
    )

    messages = _messages(root)

    assert expected in messages


def test_missing_unclosed_and_malformed_frontmatter_are_rejected(tmp_path: Path) -> None:
    missing = _write_skill(
        tmp_path / "missing-frontmatter",
        skill_md="# No frontmatter\n",
    )
    unclosed = _write_skill(
        tmp_path / "unclosed-frontmatter",
        skill_md="---\nname: unclosed-frontmatter\ndescription: x\n",
    )
    malformed = _write_skill(
        tmp_path / "malformed-frontmatter",
        skill_md="---\nname: [unterminated\n---\n",
    )

    assert "must start with a '---'" in _messages(missing)
    assert "unclosed YAML frontmatter" in _messages(unclosed)
    assert "Invalid YAML frontmatter" in _messages(malformed)


def test_dangling_missing_reference_is_rejected(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        body="See [missing](references/missing.md) when needed.\n",
    )

    assert "does not resolve to a file" in _messages(root)


def test_escaping_and_absolute_references_are_rejected(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        body=("See [escape](../outside.md) and [absolute](/etc/passwd).\n"),
    )

    messages = _messages(root)

    assert "must not contain '..' path segments" in messages
    assert "must be a relative POSIX path" in messages


def test_two_level_references_and_orphan_references_are_rejected(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        body="See [deep](references/sub/deep.md) when needed.\n",
        files={
            "references/sub/deep.md": "# Deep\n",
            "references/orphan.md": "# Orphan\n",
        },
    )

    messages = _messages(root)

    assert "at most one directory level" in messages
    assert "Reference file 'references/orphan.md' is not linked from SKILL.md" in messages


def test_skill_md_and_reference_size_budgets_are_enforced(tmp_path: Path) -> None:
    long_skill = _write_skill(
        tmp_path / "long-skill",
        frontmatter=_frontmatter("long-skill"),
        body="\n".join(f"line {index}" for index in range(501)) + "\n",
    )
    long_reference = _write_skill(
        tmp_path / "long-reference",
        body="See [long](references/long.md) when needed.\n",
        files={"references/long.md": "x" * 20_001},
    )

    assert "budget is 500 lines" in _messages(long_skill)
    assert "budget is 20000 characters" in _messages(long_reference)


def test_bundled_layout_rejects_non_markdown_scripts_and_assets(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill") + "# Demo\n",
        files={
            "scripts/run.py": "print('x')\n",
            "assets/data.json": "{}\n",
            "references/notes.txt": "not markdown\n",
        },
    )

    messages = _messages(root, bundled=True, package_version="0.1.0")

    assert "unsupported directory 'scripts'" in messages
    assert "unsupported directory 'assets'" in messages
    assert "must be a Markdown (.md) file" in messages


def test_external_layout_allows_scripts_and_assets(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        body=(
            "Read [notes](references/notes.md) and run [helper](scripts/helper.py); "
            "use [template](assets/template.json).\n"
        ),
        files={
            "references/notes.md": "# Notes\n",
            "scripts/helper.py": "print('ok')\n",
            "assets/template.json": "{}\n",
        },
    )

    assert validate_skill_directory(root) == ()


def test_bundled_metadata_versions_must_match_package_version(tmp_path: Path) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill", version="0.1.0") + "# Demo\n",
    )

    assert validate_skill_directory(root, bundled=True, package_version="0.1.0") == ()
    messages = _messages(root, bundled=True, package_version="0.2.0")
    assert "package version is '0.2.0'" in messages


def test_bundled_license_compatibility_and_description_target_are_enforced(
    tmp_path: Path,
) -> None:
    root = _write_skill(
        tmp_path / "demo-skill",
        skill_md=(
            "---\n"
            "name: demo-skill\n"
            f'description: "{"x" * 501}"\n'
            "license: Apache-2.0\n"
            "compatibility: Wrong compatibility.\n"
            "metadata:\n"
            '  pdikit.skill-version: "0.1.0"\n'
            '  pdikit.min-cli-version: "0.1.0"\n'
            "---\n"
            "# Demo\n"
        ),
    )

    messages = _messages(root, bundled=True, package_version="0.1.0")

    assert "description must be at most 500 characters" in messages
    assert "license must be 'MIT'" in messages
    assert "compatibility does not match" in messages


def test_validate_external_skills_accepts_valid_and_reports_invalid(tmp_path: Path) -> None:
    valid = _write_skill(tmp_path / "valid-skill")
    invalid = _write_skill(
        tmp_path / "invalid-skill",
        frontmatter=_frontmatter("wrong-name"),
    )

    report = validate_external_skills([valid, invalid])

    assert report.validated == ("valid-skill",)
    assert any(issue.skill == "invalid-skill" for issue in report.issues)


def test_validate_external_skills_rejects_missing_or_non_directory_paths(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")

    report = validate_external_skills([tmp_path / "missing", file_path])

    assert report.validated == ()
    assert len(report.issues) == 2
    assert all("is not a directory" in issue.message for issue in report.issues)


def test_bundled_skills_report_has_no_issues() -> None:
    report = validate_bundled_skills()

    assert report.issues == ()
    assert report.validated == (
        "pdikit",
        "pdikit-measure-authoring",
        "pdikit-model-editing",
        "pdikit-model-validation",
    )
