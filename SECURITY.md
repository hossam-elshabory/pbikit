# Security Policy

## Supported versions

Security fixes are provided for the latest released minor line of `pbikit`.

| Version | Supported |
| --- | --- |
| 1.x (latest) | Yes |
| < 1.0 (including unreleased 0.1.0) | No |

## Reporting a vulnerability

Report vulnerabilities privately through GitHub private vulnerability reporting on
the [`mudassir09/pbikit`](https://github.com/mudassir09/pbikit/security/advisories/new)
repository. Do not open a public issue for security reports.

## Audit posture

A scheduled weekly CI job (`ci.yml` `audit` job, Mondays 06:00 UTC) runs
`uvx pip-audit` against the locked environment and fails visibly without blocking
pull requests. Dependabot alerts and GitHub secret scanning are enabled on the
repository; Dependabot opens weekly grouped PRs for `uv` dependencies and GitHub
Actions.
