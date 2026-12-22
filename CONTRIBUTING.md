# Contributing

## Development setup

`pdikit` targets Python 3.14+ and uses `uv` for environment and dependency management.

```bash
uv sync --locked --group dev
uv run pytest -q
uv run ruff format --check
uv run ruff check
uv run ty check
```

Install the git hooks with `uv run prek install`. Hooks are configured in `prek.toml` and run with `uv run prek run --all-files`.

## Pull requests and commits

- PR titles must follow Conventional Commits: `feat`, `fix`, `perf`, `chore`, `docs`,
  `refactor`, `test`, `ci`, `build`, or `style`, optionally with `!` or a
  `BREAKING CHANGE:` footer.
- The repository uses squash-only merges; the PR title becomes the squash commit
  subject. There is no commit-msg hook or per-branch commit linter.
- `ci.yml` runs a `pr-title` check for the PR title.

## Coding standards

Reviewers check changes against `CODING_STANDARDS.md` alongside this file, `GLOSSARY.md`, and the ADRs in `docs/adr/`.

## Test policy

- Tests live in `tests/{unit,contract,e2e}` and exercise public interfaces.
- E2E tests use the real CLI, real filesystem, and real adapters; `tmp_path` copies
  isolate every test and never write into `tests/fixtures/`.
- Fixtures are plain data under `tests/fixtures/`; expectations live in Python tables.
- No snapshot update-on-failure tooling, no coverage threshold gate.
- Keep the default suite within roughly 90 seconds on CI.

## Releases

Releases are managed by python-semantic-release from Conventional Commits on `main`.
Nothing is published to PyPI until the 1.0.0 readiness gate passes. Publication is gated
by the repository variable `PDIKIT_RELEASES_ENABLED`; keep it unset until the gate is
complete. The release workflow uses OIDC Trusted Publishing (no tokens).

## Bootstrapping

To bootstrap a local checkout, run `uv sync --locked --group dev` and use `uv run pdikit`
from the project directory, or `uv tool install .` to install the console script.
