# Security Policy

## Supported versions

Security fixes are provided for the latest released minor line of `pbikit`. The
published supported line starts at `1.0.0` (the `1.x` line).

| Version | Supported |
| --- | --- |
| 1.x (latest) | Yes |
| < 1.0 | No |

## Reporting a vulnerability

Report vulnerabilities privately through GitHub private vulnerability reporting on
the [`mudassir09/pbikit`](https://github.com/mudassir09/pbikit/security/advisories/new)
repository. Do not open a public issue for security reports.

## File commit safety

A multi-file change is staged, fsynced, and backed up before replacement. If a
filesystem operation fails during commit, pbikit rolls back the files already replaced
and reports `io.commit-failed`; when rollback succeeds, the model is byte-identical to
its state before the command.

This guarantee covers handled I/O failures, not process death. If the process is killed
or crashes between per-file renames (for example power loss, `SIGKILL`, or an OOM kill),
there is no crash-recovery journal, so the model can be left partially applied and
temporary or backup files can remain. Restore from version control if a commit is
interrupted this way. Crash-atomic multi-file recovery is future hardening.

## Audit posture

The pinned `pip-audit` development dependency audits the locked environment in the
CI `quality` job and the release `verify-quality` job, so pull requests and releases
fail on known vulnerable dependencies before publish. A scheduled weekly CI job
(`ci.yml` `audit` job, Mondays 06:00 UTC) runs the same pinned tool against the
locked environment. Dependabot alerts and GitHub secret scanning are enabled on the
repository; Dependabot opens weekly grouped PRs for `uv` dependencies and GitHub
Actions.
