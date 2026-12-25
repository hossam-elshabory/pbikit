# Python 3.12 support floor

pbikit supports Python 3.12 and newer on Linux and Windows. The package declares
`requires-python = ">=3.12"`, publishes Python 3.12, 3.13, and 3.14 classifiers, and
tests that exact range on both operating systems in CI. Local development tools
(`.python-version`, Ruff, and ty) target Python 3.12 so local checks catch syntax and
type problems at the minimum supported interpreter.

The codebase already uses Python 3.12 features such as `type` alias statements and
`typing.override`, and Python 3.12 is the oldest stable interpreter that supports both.
Supporting Python 3.12 broadens the install base for existing Power BI and data
engineering environments without keeping compatibility shims for older interpreters.
Python 3.15 is intentionally not in the required CI matrix until a final release is
available; the matrix adds a version only after it ships as a stable interpreter.

**Considered Options**: keeping the Python 3.14 floor (excludes stable 3.12 and 3.13
users and their environments); supporting Python 3.10 or 3.11 (requires rewriting
modern typing syntax and adding compatibility code for little benefit); testing a
pre-release Python 3.15 in the required matrix (unstable interpreter increases CI
churn before the first public release).

**Consequences**: contributors must run Python 3.12 or newer, and all source must remain
valid on Python 3.12. The supported range and tested operating systems are enforced by
contract tests against `pyproject.toml`, the CI matrices, and the documentation. Raising
the floor later is a deliberate product decision that requires a new ADR and coordinated
updates to package metadata, CI, and user documentation.
