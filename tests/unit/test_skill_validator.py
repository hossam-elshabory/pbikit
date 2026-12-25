"""Skill directory validation rules, references, budgets, and layouts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import pbikit
import pbikit.skills.validator as validator_module
from pbikit.skills import (
    BUNDLED_SKILL_NAMES,
    MAX_FILE_BYTES,
    SkillIssue,
    SkillScope,
    SkillValidationError,
    bundled_skill_scope,
    list_bundled_skills,
    validate_bundled_skills,
    validate_external_skills,
    validate_skill_directory,
)

if TYPE_CHECKING:
    from collections.abc import Callable

COMPATIBILITY = "Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models."
VERSION = pbikit.__version__


def _frontmatter(name: str, *, description: str = "Valid skill description.") -> str:
    return f"---\nname: {name}\ndescription: {description}\nlicense: MIT\n---\n"


def _bundled_frontmatter(  # noqa: PLR0913
    name: str,
    *,
    version: str | None = None,
    description: str = "Valid bundled skill description.",
    license_value: str = "MIT",
    compatibility: str = COMPATIBILITY,
    extra: str = "",
) -> str:
    metadata_version = VERSION if version is None else version
    return (
        "---\n"
        f"name: {name}\n"
        f'description: "{description}"\n'
        f"license: {license_value}\n"
        f"compatibility: {compatibility}\n"
        f"{extra}"
        "metadata:\n"
        f'  pbikit.skill-version: "{metadata_version}"\n'
        f'  pbikit.min-cli-version: "{metadata_version}"\n'
        "---\n"
    )


def _bundled_scope(package_version: str | None = None) -> SkillScope:
    return bundled_skill_scope(VERSION if package_version is None else package_version)


def _find_issue(
    issues: tuple[SkillIssue, ...],
    *,
    path: str,
    field: str | None = None,
) -> SkillIssue:
    matches = [
        issue for issue in issues if issue.path == path and (field is None or issue.field == field)
    ]
    assert matches, f"no issue for path={path!r} field={field!r}: {issues!r}"
    return matches[0]


def _write_bundled_catalogue(
    root: Path,
    write_skill: Callable[..., Path],
) -> None:
    for name in BUNDLED_SKILL_NAMES:
        write_skill(
            root / name,
            skill_md=_bundled_frontmatter(name) + "# Demo\n",
        )


def test_valid_external_skill_passes(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="# Demo\n\nRead [pitfalls](references/pitfalls.md) when details are needed.\n",
        files={"references/pitfalls.md": "# Pitfalls\n\nDetails.\n"},
    )

    assert validate_skill_directory(root) == ()


def test_name_must_match_directory(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        frontmatter=_frontmatter("other-name"),
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md", field="name")
    assert issue.skill == "demo-skill"
    assert "must match directory name" in issue.message
    assert issue.hint is not None


def test_name_must_be_lowercase_ascii_hyphenated(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(tmp_path / "Bad_Name", frontmatter=_frontmatter("Bad_Name"))

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md", field="name")
    assert "String should match pattern" in issue.message


@pytest.mark.skipif(sys.platform == "win32", reason="Windows filesystems are case-insensitive")
def test_skill_entry_file_casing_must_be_exact(tmp_path: Path) -> None:
    root = tmp_path / "demo-skill"
    root.mkdir()
    (root / "skill.md").write_text(_frontmatter("demo-skill"), encoding="utf-8", newline="\n")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="skill.md")
    assert issue.skill == "demo-skill"
    assert "must be named exactly 'SKILL.md'" in issue.message


def test_missing_skill_file_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "empty-skill"
    root.mkdir()

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert issue.skill == "empty-skill"
    assert "is missing 'SKILL.md'" in issue.message


@pytest.mark.parametrize(
    ("bad_line", "field"),
    [
        (f"version: {VERSION}\n", "version"),
        (f"min_cli_version: {VERSION}\n", "min_cli_version"),
        ("disable-model-invocation: true\n", "disable-model-invocation"),
    ],
)
def test_unknown_top_level_keys_are_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    bad_line: str,
    field: str,
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        frontmatter=(
            f"---\nname: demo-skill\ndescription: Valid description.\nlicense: MIT\n{bad_line}---\n"
        ),
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md", field=field)
    assert issue.message == f"Unknown frontmatter field '{field}'."
    assert issue.hint is not None
    assert "Agent Skills spec fields" in issue.hint


def test_non_string_metadata_value_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        frontmatter=(
            "---\n"
            "name: demo-skill\n"
            "description: Valid description.\n"
            "metadata:\n"
            "  pbikit.skill-version: 1\n"
            "---\n"
        ),
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md", field="metadata.pbikit.skill-version")
    assert issue.message == "Input should be a valid string"
    assert issue.hint is not None
    assert "string keys to quoted string values" in issue.hint


@pytest.mark.parametrize(
    ("line", "expected_field", "expected_message"),
    [
        ('description: ""\n', "description", "at least 1 character"),
        ("description: " + "x" * 1025 + "\n", "description", "at most 1024 characters"),
        (
            "description: Valid.\ncompatibility: " + "x" * 501 + "\n",
            "compatibility",
            "at most 500 characters",
        ),
        ("description: Valid.\nlicense: 123\n", "license", "valid string"),
    ],
)
def test_invalid_description_compatibility_and_license_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    line: str,
    expected_field: str,
    expected_message: str,
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        frontmatter=f"---\nname: demo-skill\n{line}---\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md", field=expected_field)
    assert expected_message in issue.message


def test_missing_frontmatter_delimiter_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(tmp_path / "missing-frontmatter", skill_md="# No frontmatter\n")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert issue.field is None
    assert "must start with a '---'" in issue.message


def test_unclosed_frontmatter_delimiter_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "unclosed-frontmatter",
        skill_md="---\nname: unclosed-frontmatter\ndescription: x\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "unclosed YAML frontmatter" in issue.message


def test_malformed_frontmatter_yaml_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "malformed-frontmatter",
        skill_md="---\nname: [unterminated\n---\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "Invalid YAML frontmatter" in issue.message


def test_dangling_missing_reference_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="See [missing](references/missing.md) when needed.\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert issue.message.startswith("Reference 'references/missing.md' does not resolve to a file")
    assert issue.hint is not None


def test_parent_traversal_reference_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="See [escape](../outside.md) when needed.\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "must not contain '..' path segments" in issue.message
    assert issue.hint is not None


def test_absolute_reference_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="See [absolute](/etc/passwd) when needed.\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "must be a relative POSIX path" in issue.message


def test_two_level_reference_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="See [deep](references/sub/deep.md) when needed.\n",
        files={"references/sub/deep.md": "# Deep\n"},
    )

    issues = validate_skill_directory(root)

    link_issue = _find_issue(issues, path="SKILL.md")
    assert "at most one directory level" in link_issue.message
    layout_issue = _find_issue(issues, path="references/sub/deep.md")
    assert "nested more than one level" in layout_issue.message


def test_orphan_reference_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        files={"references/orphan.md": "# Orphan\n"},
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/orphan.md")
    assert issue.message == "Reference file 'references/orphan.md' is not linked from SKILL.md."
    assert issue.hint is not None


def test_skill_md_line_budget_is_enforced(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "long-skill",
        frontmatter=_frontmatter("long-skill"),
        body="\n".join(f"line {index}" for index in range(501)) + "\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "budget is 500 lines" in issue.message
    assert issue.hint is not None


def test_reference_character_budget_is_enforced(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "long-reference",
        body="See [long](references/long.md) when needed.\n",
        files={"references/long.md": "x" * 20_001},
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/long.md")
    assert "budget is 20000 characters" in issue.message
    assert issue.hint is not None


def test_oversized_external_reference_fails_before_being_read(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "big-reference",
        body="See [big](references/big.md) when needed.\n",
    )
    (root / "references").mkdir()
    # Invalid UTF-8 bytes: reading the file first would report an encoding failure
    # instead of the size diagnostic.
    (root / "references" / "big.md").write_bytes(b"\xff" * (MAX_FILE_BYTES + 1))

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/big.md")
    assert f"has {MAX_FILE_BYTES + 1} bytes" in issue.message
    assert f"budget is {MAX_FILE_BYTES} bytes" in issue.message
    assert issue.hint is not None
    assert str(tmp_path) not in issue.message
    assert len([item for item in issues if item.path == "references/big.md"]) == 1


def test_oversized_external_skill_file_reports_size_diagnostic(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "big-skill",
        frontmatter=_frontmatter("big-skill"),
        body="x" * MAX_FILE_BYTES + "\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "bytes; the budget is" in issue.message
    assert issue.hint is not None


def test_character_budget_still_applies_at_the_byte_boundary(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "boundary-reference",
        body="See [big](references/big.md) when needed.\n",
        files={"references/big.md": "\u00e9" * 20_001},
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/big.md")
    assert "budget is 20000 characters" in issue.message
    assert "bytes; the budget is" not in issue.message


def test_external_non_markdown_reference_budget_is_enforced(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="Read [data](references/data.txt) when needed.\n",
        files={"references/data.txt": "x" * 20_001},
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/data.txt")
    assert "budget is 20000 characters" in issue.message


def test_external_non_markdown_reference_must_be_utf8(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="Read [data](references/data.bin) when needed.\n",
    )
    (root / "references").mkdir()
    (root / "references" / "data.bin").write_bytes(b"\xff\xfe")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/data.bin")
    assert issue.message == "File must be valid UTF-8 text."
    assert issue.hint is not None


@pytest.mark.parametrize(
    ("directory", "relative_file", "content"),
    [
        ("scripts", "scripts/run.py", "print('x')\n"),
        ("assets", "assets/data.json", "{}\n"),
    ],
)
def test_bundled_layout_rejects_scripts_and_assets(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    directory: str,
    relative_file: str,
    content: str,
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill") + "# Demo\n",
        files={relative_file: content},
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path=directory)
    assert f"unsupported directory '{directory}'" in issue.message
    assert issue.hint is not None


def test_bundled_layout_rejects_non_markdown_references(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill") + "# Demo\n",
        files={"references/notes.txt": "not markdown\n"},
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path="references/notes.txt")
    assert "must be a Markdown (.md) file" in issue.message


def test_external_layout_allows_scripts_and_assets(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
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


def test_external_inline_support_directory_mentions_are_allowed(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body=(
            "Read [notes](references/notes.md) and use `scripts/`, `references/`, "
            "and `assets/` for support files.\n"
        ),
        files={
            "references/notes.md": "# Notes\n",
            "scripts/run.py": "print('ok')\n",
            "assets/data.json": "{}\n",
        },
    )

    assert validate_skill_directory(root) == ()


def test_external_inline_dangling_file_mention_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="Check `references/missing.md` before applying.\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert issue.message.startswith("Reference 'references/missing.md'")
    assert issue.hint is not None


def test_bundled_metadata_matching_package_version_passes(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill") + "# Demo\n",
    )

    assert validate_skill_directory(root, scope=_bundled_scope()) == ()


def test_bundled_metadata_ignores_version_match_when_metadata_is_unavailable(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill") + "# Demo\n",
    )

    scope = bundled_skill_scope(pbikit.FALLBACK_VERSION)

    assert validate_skill_directory(root, scope=scope) == ()


def test_bundled_metadata_mismatched_package_version_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill") + "# Demo\n",
    )

    issues = validate_skill_directory(root, scope=_bundled_scope("9.9.9"))

    issue = _find_issue(issues, path="SKILL.md", field="metadata.pbikit.skill-version")
    assert "package version is '9.9.9'" in issue.message
    assert issue.hint is not None


def test_bundled_description_over_authoring_target_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill", description="x" * 501) + "# Demo\n",
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path="SKILL.md", field="description")
    assert "description must be at most 500 characters" in issue.message
    assert issue.hint is not None


def test_bundled_license_must_be_mit(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill", license_value="Apache-2.0") + "# Demo\n",
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path="SKILL.md", field="license")
    assert issue.message == "Bundled skill license must be 'MIT'."
    assert issue.hint == "Set license to MIT."


def test_bundled_compatibility_must_match_locked_value(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill", compatibility="Wrong compatibility.")
        + "# Demo\n",
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path="SKILL.md", field="compatibility")
    assert "compatibility does not match" in issue.message
    assert issue.hint is not None


def test_bundled_allowed_tools_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=_bundled_frontmatter("demo-skill", extra="allowed-tools: Bash\n") + "# Demo\n",
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path="SKILL.md", field="allowed-tools")
    assert issue.message == "Bundled skills must not set allowed-tools."


def test_external_description_above_authoring_target_is_allowed(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        frontmatter=_frontmatter("demo-skill", description="x" * 600),
    )

    assert validate_skill_directory(root) == ()


def test_validate_external_skills_accepts_valid_and_reports_invalid(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    valid = write_skill(tmp_path / "valid-skill")
    invalid = write_skill(
        tmp_path / "invalid-skill",
        frontmatter=_frontmatter("wrong-name"),
    )

    report = validate_external_skills([valid, invalid])

    assert report.validated == ("valid-skill",)
    assert len(report.issues) == 1
    assert report.issues[0].skill == "invalid-skill"
    assert report.issues[0].path == "SKILL.md"


def test_validate_external_skills_rejects_missing_path(tmp_path: Path) -> None:
    report = validate_external_skills([tmp_path / "missing"])

    assert report.validated == ()
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.skill == "missing"
    assert issue.path == "."
    assert issue.message == "Skill path 'missing' is not a directory."
    assert issue.hint is not None


def test_validate_external_skills_rejects_non_directory_path(tmp_path: Path) -> None:
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8", newline="\n")

    report = validate_external_skills([file_path])

    assert report.validated == ()
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.skill == "file.txt"
    assert issue.message == "Skill path 'file.txt' is not a directory."


def test_validate_external_dot_path_uses_resolved_directory_name(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = write_skill(tmp_path / "demo-skill")
    monkeypatch.chdir(root)

    assert validate_skill_directory(Path()) == ()
    report = validate_external_skills([Path()])
    assert report.validated == ("demo-skill",)


@pytest.mark.skipif(sys.platform == "win32", reason="chmod does not remove read access on Windows")
def test_validate_external_skills_reports_unreadable_directory_as_issue(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(tmp_path / "demo-skill")
    root.chmod(0)
    try:
        report = validate_external_skills([root])
    finally:
        root.chmod(0o755)

    assert report.validated == ()
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.skill == "demo-skill"
    assert "could not be read" in issue.message.lower()
    assert str(tmp_path) not in issue.message
    assert str(tmp_path) not in issue.path


def test_bundled_skills_report_has_no_issues() -> None:
    report = validate_bundled_skills()

    assert report.issues == ()
    assert report.validated == tuple(sorted(BUNDLED_SKILL_NAMES))


def test_validate_bundled_skills_rejects_extra_bundled_skill_directory(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    use_bundled_root: Callable[..., None],
) -> None:
    _write_bundled_catalogue(tmp_path, write_skill)
    write_skill(
        tmp_path / "extra-skill",
        skill_md=_bundled_frontmatter("extra-skill") + "# Extra\n",
    )
    use_bundled_root(validator_module, tmp_path)

    report = validate_bundled_skills()

    assert report.validated == tuple(sorted(BUNDLED_SKILL_NAMES))
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.skill == "extra-skill"
    assert "Unexpected bundled skill directory 'extra-skill'" in issue.message


def test_validate_bundled_skills_rejects_missing_locked_skill(
    tmp_path: Path,
    use_bundled_root: Callable[..., None],
) -> None:
    use_bundled_root(validator_module, tmp_path)

    report = validate_bundled_skills()

    assert report.validated == ()
    missing_skills = {issue.skill for issue in report.issues}
    assert missing_skills == set(BUNDLED_SKILL_NAMES)
    assert all("Required bundled skill directory" in issue.message for issue in report.issues)


def test_list_bundled_skills_fails_closed_when_skill_file_is_missing(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    use_bundled_root: Callable[..., None],
) -> None:
    _write_bundled_catalogue(tmp_path, write_skill)
    (tmp_path / "pbikit" / "SKILL.md").unlink()
    use_bundled_root(validator_module, tmp_path)

    with pytest.raises(SkillValidationError) as exc_info:
        list_bundled_skills()

    report = exc_info.value.report
    issue = _find_issue(report.issues, path="SKILL.md")
    assert issue.skill == "pbikit"
    assert "is missing 'SKILL.md'" in issue.message


def test_list_bundled_skills_fails_closed_when_skill_file_is_unparsable(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    use_bundled_root: Callable[..., None],
) -> None:
    _write_bundled_catalogue(tmp_path, write_skill)
    (tmp_path / "pbikit" / "SKILL.md").write_text(
        "---\nname: [bad\n---\n", encoding="utf-8", newline="\n"
    )
    use_bundled_root(validator_module, tmp_path)

    with pytest.raises(SkillValidationError) as exc_info:
        list_bundled_skills()

    report = exc_info.value.report
    issue = _find_issue(report.issues, path="SKILL.md")
    assert issue.skill == "pbikit"
    assert "Invalid YAML frontmatter" in issue.message


def test_skill_file_with_invalid_utf8_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "demo-skill"
    root.mkdir()
    (root / "SKILL.md").write_bytes(b"\xff\xfe")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert issue.message == "File must be valid UTF-8 text."
    assert issue.hint == "Save SKILL.md as UTF-8 text."


def test_external_references_path_must_be_a_directory(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(tmp_path / "demo-skill", body="# Demo\n")
    (root / "references").write_text("not a directory\n", encoding="utf-8", newline="\n")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references")
    assert issue.message == "'references' must be a directory of Markdown files."
    assert issue.hint is not None


def test_reference_to_a_directory_without_trailing_slash_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(tmp_path / "demo-skill", body="Read [extras](extras).\n")
    (root / "extras").mkdir()
    (root / "extras" / "notes.md").write_text("# Notes\n", encoding="utf-8", newline="\n")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "must point to a file, not a directory" in issue.message
    assert issue.hint is not None


def test_backslash_reference_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="See [notes](references\\notes.md) when needed.\n",
    )

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert "must be a relative POSIX path" in issue.message
    assert issue.hint is not None


def test_bundled_skill_missing_version_metadata_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        skill_md=(
            "---\n"
            "name: demo-skill\n"
            'description: "Valid bundled skill description."\n'
            "license: MIT\n"
            f"compatibility: {COMPATIBILITY}\n"
            "---\n"
        ),
    )

    issues = validate_skill_directory(root, scope=_bundled_scope())

    issue = _find_issue(issues, path="SKILL.md", field="metadata.pbikit.skill-version")
    assert "must include" in issue.message
    assert issue.hint is not None


def test_unreadable_skill_file_is_reported_as_issue(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = write_skill(tmp_path / "demo-skill")
    skill_file = root / "SKILL.md"
    original_read_text = Path.read_text

    def deny_read(self: Path, encoding: str | None = None) -> str:
        if self == skill_file:
            msg = "permission denied"
            raise PermissionError(msg)
        return original_read_text(self, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", deny_read)

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="SKILL.md")
    assert issue.message == "File could not be read."
    assert issue.hint == "Check that SKILL.md is readable and try again."


def test_external_reference_symlink_escaping_root_is_rejected(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="Read [escape](references/escape.md) when needed.\n",
    )
    references = root / "references"
    references.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8", newline="\n")
    try:
        (references / "escape.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not available on this platform")

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/escape.md")
    assert issue.message == "Reference file 'references/escape.md' escapes the skill root."
    assert issue.hint is not None


def test_validate_bundled_skills_reports_unreadable_bundled_root(
    tmp_path: Path,
    use_bundled_root: Callable[..., None],
) -> None:
    root = tmp_path / "not-a-directory"
    root.write_text("not a directory\n", encoding="utf-8", newline="\n")
    use_bundled_root(validator_module, root)

    report = validate_bundled_skills()

    assert report.validated == ()
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.skill == "bundled"
    assert issue.path == "."
    assert issue.message == "Bundled skills directory could not be read."
    assert issue.hint == "Reinstall pbikit or check package files."


def test_list_bundled_skills_fails_closed_when_bundled_root_unreadable(
    tmp_path: Path,
    use_bundled_root: Callable[..., None],
) -> None:
    root = tmp_path / "not-a-directory"
    root.write_text("not a directory\n", encoding="utf-8", newline="\n")
    use_bundled_root(validator_module, root)

    with pytest.raises(SkillValidationError) as exc_info:
        list_bundled_skills()

    issue = exc_info.value.report.issues[0]
    assert issue.skill == "bundled"
    assert issue.message == "Bundled skills directory could not be read."


def test_unreadable_reference_file_is_reported_as_issue(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = write_skill(
        tmp_path / "demo-skill",
        body="Read [notes](references/notes.md) when needed.\n",
        files={"references/notes.md": "# Notes\n"},
    )
    reference_file = root / "references" / "notes.md"
    original_read_text = Path.read_text

    def deny_read(self: Path, encoding: str | None = None) -> str:
        if self == reference_file:
            msg = "permission denied"
            raise PermissionError(msg)
        return original_read_text(self, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", deny_read)

    issues = validate_skill_directory(root)

    issue = _find_issue(issues, path="references/notes.md")
    assert issue.message == "File could not be read."
    assert issue.hint == "Check that the reference file is readable and try again."


def test_validate_external_skills_reports_uninspectable_path_as_not_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "uninspectable"
    original_is_dir = Path.is_dir

    def deny_is_dir(self: Path) -> bool:
        if self == path:
            msg = "permission denied"
            raise PermissionError(msg)
        return original_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", deny_is_dir)

    report = validate_external_skills([path])

    assert report.validated == ()
    assert len(report.issues) == 1
    issue = report.issues[0]
    assert issue.skill == "uninspectable"
    assert issue.message == "Skill path 'uninspectable' is not a directory."
