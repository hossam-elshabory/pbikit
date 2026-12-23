# 1.0.0 release gate checklist

Status: repository work complete. `PDIKIT_RELEASES_ENABLED` remains **unset** and
is the only remaining gate before 1.0.0 publication.

Verified on 2026-12-23 against the v1 build contract and locked specification.

## Contracts and commands

- [x] Every v1 command and contract from the locked specification is implemented:
      `model inspect|validate`, `measure add|update|delete|list`,
      `table add|update|delete`, `column add|update|delete`,
      `relationship add|update|delete`, and `skills list|install|validate`.
- [x] JSON envelope, error taxonomy, exit codes, human rendering, logging, TMDL
      lossless read/edit/commit, validation rules, DAX v1 analyzer, and bundled
      skills match the locked contract.
- [x] Golden envelope fixtures, code-registry checks, skill/command/field sync
      checks, and documented-example execution pass.
- [x] `pdikit skills validate` passes for all four bundled skills and skill metadata
      versions match the package version.
- [x] Scripted agent evaluation scenarios (add measure, fix broken reference, add
      relationship) were executed once and recorded in
      [agent-evaluation.md](agent-evaluation.md); all three passed.

## Quality and matrix

- [x] `uv run ruff format --check`, `uv run ruff check`, `uv run ty check`, and
      `uv lock --check` pass.
- [x] Full test suite passes locally on Linux with Python 3.14: `627 passed`.
- [x] Four-cell CI matrix is wired in `.github/workflows/ci.yml` for
      Ubuntu/Windows × Python 3.14/3.15 and enforced by contract tests; the same
      job runs `pytest -q` on pull requests.
- [x] Built wheel and sdist were produced locally with `uv build`, and the wheel
      passed clean-venv smoke on Linux: `pdikit --version`, `pdikit skills validate`,
      and one `model inspect --json` command.
- [x] The CI `package` job enforces the same built-wheel clean-install smoke on
      Ubuntu and Windows before merge.

## Release automation and documentation

- [x] python-semantic-release configuration matches the locked contract:
      conventional parser, squash-commit parsing, ignore merge commits, tag format
      `v{version}`, `allow_zero_version = false`, project version update, both
      version fields in all four skill files, lockfile/build command, update-mode
      changelog, and GitHub Actions committer identity.
- [x] Release workflow validates with `PDIKIT_RELEASES_ENABLED` unset: the
      `release` job is gated by `vars.PDIKIT_RELEASES_ENABLED == 'true'`, and
      `smoke`/`publish` depend on a release being produced, so every push to `main`
      is a no-op while the variable is unset. Contract tests assert the gating and
      OIDC Trusted Publishing wiring.
- [x] `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md` placeholder,
      `GLOSSARY.md`, `LICENSE`, and ADRs 0001–0002 are complete and accurate against
      the specification.
- [x] Package metadata is release-ready: MIT license, author/maintainer, project
      URLs, keywords, `py.typed`, typed/console/Python 3.14–3.15 classifiers, and
      `Development Status :: 5 - Production/Stable`.

## Remaining gate

No repository checklist items remain open. The repository variable
`PDIKIT_RELEASES_ENABLED` stays unset until the pull-request CI four-cell matrix
and the Ubuntu/Windows built-wheel smoke job are green; after they pass, a
maintainer sets the variable to `true` to allow python-semantic-release to publish
the first release, `1.0.0`.
