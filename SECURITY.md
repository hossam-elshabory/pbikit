# Security Policy

## Supported versions

Security fixes are provided for the latest released minor line of `pdikit`.

| Version | Supported |
| --- | --- |
| 1.x (latest) | Yes |
| < 1.0 | No |

## Reporting a vulnerability

Report vulnerabilities privately through GitHub private vulnerability reporting on the
`mudassir09/pdikit` repository. Do not open a public issue for security reports.

## Audit posture

A scheduled weekly CI job runs `uvx pip-audit` against the locked environment and fails
visibly without blocking pull requests. Dependabot alerts and GitHub secret scanning are
enabled on the repository.
