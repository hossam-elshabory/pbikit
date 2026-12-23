# Contributing

## Development setup

`pdikit` targets Python 3.14+ and uses `uv` for environment and dependency management.

```bash
uv sync --locked --group dev
uv run pytest -q
uv run ruff format --check
uv run ruff check
uv run ty check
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
  Hypothesis, snapshot plugins, or coverage threshold gate.
- Goldens are hand-authored and reviewed with no update-on-failure tooling.
- Keep the default suite within roughly 90 seconds on CI.

## Releases

Releases are managed by python-semantic-release (PSR) from Conventional Commits on
`main`. The project starts at `0.1.0`; `allow_zero_version = false` makes the first
publication `1.0.0`. Never hand-edit `CHANGELOG.md` or the skill version stamps —
PSR updates `pyproject.toml`, `CHANGELOG.md`, and both `metadata.pdikit.*` versions
in all four `SKILL.md` files during a release.

Release publication is gated by the repository variable
`PDIKIT_RELEASES_ENABLED`:

1. Keep `PDIKIT_RELEASES_ENABLED` **unset** until every item in
   [docs/release-gate.md](docs/release-gate.md) is verified.
2. With the variable unset, every push to `main` is a release no-op: the `release`,
   `smoke`, and `publish` jobs are skipped.
3. After the 1.0.0 gate passes and the PR CI matrix and built-wheel smoke are green,
   a maintainer sets `PDIKIT_RELEASES_ENABLED=true` in repository settings.
4. The next push to `main` runs PSR to create the version commit, `vX.Y.Z` tag,
   changelog entry, and GitHub Release; `smoke` installs the built wheel in clean
   environments on Ubuntu and Windows; `publish` uploads to PyPI through OIDC
   Trusted Publishing in the `pypi` environment (no tokens) and to the GitHub
   Release.

To re-check the gate later, rerun `uv run pytest -q` plus the contract tests and
record any new scripted agent evaluation runs in `docs/agent-evaluation.md`.

## Bootstrapping

To bootstrap a local checkout, run `uv sync --locked --group dev` and use `uv run pdikit`
from the project directory, or `uv tool install .` to install the console script.
