# Contributing

> [!WARNING]
> This project does not accept pull requests from anyone except the assigned
> maintainers. If you want to make changes, please fork the project.

## Development setup

`pbikit` targets Python 3.12+ and uses `uv` for environment and dependency management.

```bash
uv sync --locked --group dev
uv run pytest -q --cov=pbikit --cov-report=term-missing --cov-fail-under=90
uv run ruff format --check
uv run ruff check
uv run ty check
uv run pip-audit
uv lock --check
```

Install the git hooks with `uv run prek install`. Hooks are configured in
`prek.toml`: commit hooks run `ruff format --check`, `ruff check`, `ty check`,
`uv lock --check`, and the standard whitespace/EOF/syntax/merge/private-key checks;
`pytest -q` runs at pre-push. Run all hooks with `uv run prek run --all-files`.

## Pull requests and commits

- PR titles must follow Conventional Commits: `feat`, `fix`, `perf`, `chore`, `docs`,
  `refactor`, `test`, `ci`, `build`, or `style`, optionally with `!` or a
  `BREAKING CHANGE:` footer.
- The repository uses squash-only merges; the PR title becomes the squash commit
  subject. There is no commit-msg hook or per-branch commit linter.
- `ci.yml` runs a `pr-title` check for the PR title.
- Reviewers check changes against `CODING_STANDARDS.md` alongside this file,
  `GLOSSARY.md`, and the ADRs in `docs/adr/`.

## Test policy

- Tests live in `tests/{unit,contract,e2e}` and exercise public interfaces.
- E2E tests use the real CLI, real filesystem, and real adapters; `tmp_path` copies
  isolate every test and never write into `tests/fixtures/`.
- Fixtures are plain data under `tests/fixtures/`; expectations live in Python tables.
- Use real adapters and `tmp_path` copies rather than mocks; no `pytest-mock`,
  Hypothesis, or snapshot plugins.
- CI enforces a 90% line-coverage threshold for the `pbikit` package with
  `--cov=pbikit --cov-fail-under=90`. The threshold keeps the critical write and
  validation paths covered without blocking maintenance; a lower result fails the
  test job and blocks the release.
- Goldens are hand-authored and reviewed with no update-on-failure tooling.
- Keep the default suite within roughly 90 seconds on CI.

## Releases

Releases are managed by python-semantic-release (PSR) from Conventional Commits on
`main`; `allow_zero_version = false` refuses a 0.x publication. Never hand-edit
`CHANGELOG.md` or the skill version stamps — PSR updates `pyproject.toml` and
`CHANGELOG.md`, and its release `build_command`
runs `tools/stamp_skill_versions.py` to rewrite both `metadata.pbikit.*` versions
in all four `SKILL.md` files before staging `uv.lock` and the skill files. PSR's
`version_variables` cannot stamp that YAML frontmatter reliably, so the script owns
those stamps and its contract tests cover it.

Every push to `main` runs the release workflow automatically: `verify-quality` runs
the locked sync, lint, format, type, dependency audit, and build checks, and `verify-tests` runs the
Ubuntu/Windows Python 3.12, 3.13, and 3.14 test matrix. The pre-release `smoke` job
installs the built wheel in clean environments on Ubuntu and Windows before the
`release` job runs PSR to create the version commit, `vX.Y.Z` tag, changelog entry,
and GitHub Release, then checks the release distributions with `twine check` and the
distribution-contents validator. `testpypi` publishes the same distributions to TestPyPI through
OIDC Trusted Publishing in the `testpypi` environment, then installs and verifies
the console script in a clean environment. Only after that gate passes does
`publish` upload to PyPI through OIDC Trusted Publishing in the `pypi` environment
(no tokens) and to the GitHub Release. No repository variable is required — the
release runs on every push to `main`, so keep commits and PR titles on the
Conventional Commits format and never merge a non-conventional change to `main`
just to silence a release.

To re-check release readiness later, rerun the coverage-gated test command and the
quality gates from the development setup commands above.

## Bootstrapping

To bootstrap a local checkout, run `uv sync --locked --group dev` and use `uv run pbikit`
from the project directory, or `uv tool install .` to install the console script.
