## Summary

Describe the user-visible change and why it is needed.

## Checklist

- [ ] The PR title follows Conventional Commits.
- [ ] Tests cover the new or changed behavior.
- [ ] `uv run ruff format --check`, `uv run ruff check`, and `uv run ty check` pass.
- [ ] `uv run pytest -q --cov=pbikit --cov-report=term-missing --cov-fail-under=90` passes.
- [ ] User-facing docs, release notes, or bundled skill guidance are updated when needed.
- [ ] The change preserves the JSON envelope, exit-code contract, and single-writer rule.
