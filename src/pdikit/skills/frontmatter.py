"""Pydantic model and parser for Agent Skills YAML frontmatter."""

from __future__ import annotations

from dataclasses import dataclass

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

__all__ = [
    "ALLOWED_FRONTMATTER_KEYS",
    "FrontmatterIssue",
    "ParsedFrontmatter",
    "SkillFrontmatter",
    "parse_frontmatter",
]

ALLOWED_FRONTMATTER_KEYS = frozenset(
    {
        "name",
        "description",
        "license",
        "compatibility",
        "metadata",
        "allowed-tools",
    }
)

_NAME_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
_MISSING_DELIMITER = "SKILL.md must start with a '---' YAML frontmatter delimiter."
_UNCLOSED_DELIMITER = "SKILL.md has an unclosed YAML frontmatter delimiter."
_START_HINT = "Add a '---' frontmatter block at the top of SKILL.md and close it with '---'."
_FIELD_HINTS = {
    "name": "Use 1-64 lowercase ASCII letters, digits, and single hyphens.",
    "description": "Describe what the skill does and when to use it in 1-1024 characters.",
    "license": "Set a non-empty license string such as MIT.",
    "compatibility": "Set a compatibility string of 1-500 characters.",
    "metadata": "Use a mapping of string keys to quoted string values.",
    "allowed-tools": "Set a space-separated string of tool names or omit the field.",
}


class SkillFrontmatter(BaseModel):
    """The Agent Skills specification frontmatter boundary for one skill."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        populate_by_name=True,
    )

    name: str = Field(min_length=1, max_length=64, pattern=_NAME_PATTERN)
    description: str = Field(min_length=1, max_length=1024)
    license: str | None = Field(default=None, min_length=1)
    compatibility: str | None = Field(default=None, min_length=1, max_length=500)
    metadata: dict[str, str] | None = None
    allowed_tools: str | None = Field(default=None, alias="allowed-tools")


@dataclass(frozen=True, slots=True)
class FrontmatterIssue:
    """One frontmatter parsing or schema failure."""

    field: str | None
    message: str
    hint: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedFrontmatter:
    """The parsed frontmatter model, Markdown body, and any parse issues."""

    model: SkillFrontmatter | None
    body: str
    issues: tuple[FrontmatterIssue, ...]


def _yaml_error_message(exc: yaml.YAMLError) -> str:
    if isinstance(exc, yaml.MarkedYAMLError):
        mark = exc.problem_mark
        problem = exc.problem or "invalid YAML"
        if mark is not None:
            line = mark.line + 1
            column = mark.column + 1
            return f"Invalid YAML frontmatter: {problem} at line {line}, column {column}."
        return f"Invalid YAML frontmatter: {problem}."
    return "Invalid YAML frontmatter."


def _node_value(node: yaml.Node) -> object:
    if isinstance(node, yaml.ScalarNode):
        return node.value
    return f"<{type(node).__name__}>"


def _duplicate_keys(node: yaml.Node, prefix: tuple[str, ...] = ()) -> tuple[str, ...]:
    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        duplicates: list[str] = []
        for key_node, value_node in node.value:
            key = str(_node_value(key_node))
            path = ".".join((*prefix, key))
            if key in seen:
                duplicates.append(path)
            seen.add(key)
            duplicates.extend(_duplicate_keys(value_node, (*prefix, key)))
        return tuple(duplicates)
    if isinstance(node, yaml.SequenceNode):
        duplicates: list[str] = []
        for item in node.value:
            duplicates.extend(_duplicate_keys(item, prefix))
        return tuple(duplicates)
    return ()


def _field_hint(field: str) -> str | None:
    root = field.split(".", maxsplit=1)[0]
    return _FIELD_HINTS.get(root)


def _issue_from_validation_error(exc: ValidationError) -> tuple[FrontmatterIssue, ...]:
    issues: list[FrontmatterIssue] = []
    for error in exc.errors():
        location = error["loc"]
        field = ".".join(str(part) for part in location) if location else None
        message = error["msg"]
        hint = _field_hint(field) if field is not None else None
        issues.append(FrontmatterIssue(field=field, message=message, hint=hint))
    return tuple(issues)


def _split_frontmatter(
    text: str,
) -> tuple[str, str, FrontmatterIssue | None]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        issue = FrontmatterIssue(field=None, message=_MISSING_DELIMITER, hint=_START_HINT)
        return "", text, issue
    closing_index = next(
        (index for index in range(1, len(lines)) if lines[index].rstrip("\r\n") == "---"),
        None,
    )
    if closing_index is None:
        issue = FrontmatterIssue(field=None, message=_UNCLOSED_DELIMITER, hint=_START_HINT)
        return "", "", issue
    yaml_text = "".join(lines[1:closing_index])
    body = "".join(lines[closing_index + 1 :])
    return yaml_text, body, None


def _parse_yaml_mapping(
    yaml_text: str,
) -> tuple[dict[object, object] | None, list[FrontmatterIssue]]:
    try:
        node = yaml.compose(yaml_text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        issue = FrontmatterIssue(
            field=None,
            message=_yaml_error_message(exc),
            hint="Fix the YAML syntax in the frontmatter block.",
        )
        return None, [issue]
    issues: list[FrontmatterIssue] = [
        FrontmatterIssue(
            field=duplicate,
            message=f"Duplicate frontmatter field '{duplicate}'.",
            hint="Keep one value per frontmatter field.",
        )
        for duplicate in (_duplicate_keys(node) if node is not None else ())
    ]
    try:
        loaded: object = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        issue = FrontmatterIssue(
            field=None,
            message=_yaml_error_message(exc),
            hint="Fix the YAML syntax in the frontmatter block.",
        )
        return None, [*issues, issue]
    if not isinstance(loaded, dict):
        issue = FrontmatterIssue(
            field=None,
            message="Frontmatter must be a YAML mapping.",
            hint="Define fields such as name and description in a YAML mapping.",
        )
        return None, [*issues, issue]
    mapping: dict[object, object] = dict(loaded.items())
    return mapping, issues


def _validate_mapping(
    raw: dict[object, object],
) -> tuple[SkillFrontmatter | None, list[FrontmatterIssue]]:
    issues: list[FrontmatterIssue] = []
    known: dict[str, object] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or key not in ALLOWED_FRONTMATTER_KEYS:
            key_name = str(key)
            issues.append(
                FrontmatterIssue(
                    field=key_name,
                    message=f"Unknown frontmatter field '{key_name}'.",
                    hint=(
                        "Use only Agent Skills spec fields: name, description, license, "
                        "compatibility, metadata, allowed-tools."
                    ),
                )
            )
            continue
        known[key] = value
    try:
        model = SkillFrontmatter.model_validate(known)
    except ValidationError as exc:
        issues.extend(_issue_from_validation_error(exc))
        model = None
    if issues:
        return None, issues
    return model, issues


def parse_frontmatter(text: str) -> ParsedFrontmatter:
    """Parse YAML frontmatter and body, collecting actionable issues."""
    yaml_text, body, split_issue = _split_frontmatter(text)
    if split_issue is not None:
        return ParsedFrontmatter(model=None, body=body, issues=(split_issue,))
    loaded, yaml_issues = _parse_yaml_mapping(yaml_text)
    if loaded is None:
        return ParsedFrontmatter(model=None, body=body, issues=tuple(yaml_issues))
    model, mapping_issues = _validate_mapping(loaded)
    issues = (*yaml_issues, *mapping_issues)
    return ParsedFrontmatter(
        model=model if not issues else None,
        body=body,
        issues=issues,
    )
