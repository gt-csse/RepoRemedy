---
type: change
title: Remediate RepoAuditorWeb reports through GitHub issues
description: Adds a CLI that reads a RepoAuditorWeb v5 report and creates, comments on, closes, or reopens RepoRemedy-owned GitHub issues for each requirement.
tags: [feature, github, issues, remediation, cli]
status: stable
generated:
  by: claude-opus-5-5
  at: 2026-12-09T21:09:14Z
---

# Summary
`RepoRemedy` now turns a RepoAuditorWeb report into GitHub issues. It plans one action per requirement, shows the plan as a dry run, and applies only the actions the user approves.

# Changes

## Added
- `src/RepoRemedy/report.py`: strict pydantic models for the RepoAuditorWeb v5 report; `created` must carry a timezone.
- `src/RepoRemedy/github/issues.py`: `GitHubIssues` verifies triage access, ensures the `reporemedy` label, lists issues and comments, and creates, closes, reopens, or comments one issue per call. Writes are spaced for GitHub's secondary rate limits, not retried, and return failures as results. `RRMetadata` hides `failure_id` and `reported_at` in an HTML comment, escaped and kept within GitHub's body limit.
- `src/RepoRemedy/compliance.py`: pairs report results with RepoRemedy issues by `failure_id` (`module/requirement`); missing or skipped requirements are Unknown.
- `src/RepoRemedy/drafts.py`: issue and comment text, with @mentions neutralized.
- `src/RepoRemedy/state.py`: state table mapping requirement status, issue state, and timestamp ordering to an action (Create, Reopen, Close, Update with Comment, Invalid, NoAction).
- `src/RepoRemedy/remediation.py`: `Remediation.Plan` and `Remediation.Apply`, with the consistency guards from `docs/design.md`.
- `docs/design.md`: components, GitHub interface, state table, and consistency guards.
- Unit tests for every module, shared helpers in `tests/github_json.py`, and live tests (`tests/github/live_test.py`, `tests/app_live_test.py`) that run against a sandbox repository when `RR_LIVE_TEST_GITHUB_URL` and `RR_LIVE_TEST_GITHUB_PAT` are set.

## Changed
- `src/RepoRemedy/__main__.py`: the placeholder command became `RepoRemedy REPORT_PATH [--repo] [--pat] [--include-warnings] [--apply] [--yes]`. It prints the plan, prompts per action type, and reports each result as it happens.
- `src/RepoRemedy/github/session.py`: `PUBLIC_GITHUB_HOSTS` identifies github.com.
- README.md: Overview and usage. DEVELOPMENT.md: live test setup.
- Dependencies: `pydantic`, `requests`, `urllib3`; dev `responses`.
- `pyproject.toml`: coverage ignores `TYPE_CHECKING` blocks, pytest adds `tests` to `pythonpath`, and ruff treats pydantic and typer annotations as runtime-evaluated. Line endings normalized to CRLF.
- `.gitignore`: `.zed` and `scratch/`.

## Security
- The PAT is sent only to a host the user confirms: a report naming a host other than github.com, or a local clone, requires `--repo`.
- The PAT is stripped and rejected if it contains whitespace, so requests never echoes it in an error.
- Comment metadata is trusted only from owners, members, and collaborators, so outsiders cannot suppress actions on an issue.

# Rationale
Maintainers act on findings where they already work. Issues are written only on creation and changed afterwards only by comments and state changes, so RepoRemedy never overwrites human edits. Hidden metadata and the state table make re-runs idempotent, and the dry-run default with per-action confirmation keeps every write under the user's control.
