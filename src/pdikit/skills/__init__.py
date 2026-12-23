"""Bundled Agent Skills content and validation for pdikit."""

from pdikit.skills.frontmatter import (
    ALLOWED_FRONTMATTER_KEYS,
    FrontmatterIssue,
    ParsedFrontmatter,
    SkillFrontmatter,
    parse_frontmatter,
)
from pdikit.skills.validator import (
    BUNDLED_COMPATIBILITY,
    BUNDLED_LICENSE,
    MAX_FILE_CHARS,
    MAX_FILE_LINES,
    SkillIssue,
    SkillMetadata,
    SkillValidationReport,
    list_bundled_skills,
    validate_bundled_skills,
    validate_external_skills,
    validate_skill_directory,
)

__all__ = [
    "ALLOWED_FRONTMATTER_KEYS",
    "BUNDLED_COMPATIBILITY",
    "BUNDLED_LICENSE",
    "MAX_FILE_CHARS",
    "MAX_FILE_LINES",
    "FrontmatterIssue",
    "ParsedFrontmatter",
    "SkillFrontmatter",
    "SkillIssue",
    "SkillMetadata",
    "SkillValidationReport",
    "list_bundled_skills",
    "parse_frontmatter",
    "validate_bundled_skills",
    "validate_external_skills",
    "validate_skill_directory",
]
