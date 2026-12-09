# Design

## User Stories

RepoRemedy supports the following use cases:

1. As a repository auditor with a compliance report, I want to create issues for compliance failures, so that maintainers address only the failures that are still active.
2. As a repository maintainer, I want issues closed once their requirement passes, even when it was resolved by other means, so that I don't spend time on issues that no longer apply.

## Assumptions

1. Users do not remove the `reporemedy` label or the hidden metadata from RepoRemedy's issues; titles, descriptions, and other labels may be edited freely (see [Issue Ownership](#issue-ownership)).
2. Runs for the same repository do not overlap (see [Consistency](#consistency), b).
3. Each report describes a single GitHub repository (to be updated in later versions).

## Components

| Module | Responsibility |
| --- | --- |
| `report.py` | Load and validate the RepoAuditorWeb JSON report (schema v5). |
| `github/` | Read and write GitHub issues. |
| `compliance.py` | Pair each requirement in the report with its RepoRemedy issue. |
| `drafts.py` | Write the text of new issues and of comments on existing ones. |
| `state.py` | Select the action for each pair. |
| `remediation.py` | Plan the actions and apply the approved ones. |
| `__main__.py` | Command line: show the plan, ask for approval, and report the results. |

## GitHub Issue Interface (`github/`)

The GitHub issue interface is responsible for:

- Verifying that the PAT can manage issues (triage access or higher) and that issues are enabled.
- Creating the `reporemedy` label if it does not exist.
- Listing issues, filtered by state (open, closed, or all), label, and title prefix; and fetching a single issue and its comments.
- Creating, closing, or reopening an issue, and adding a comment, one write per call. Writes are spaced out to respect GitHub's secondary rate limits, and a failed write is returned as its result rather than raised.

### Issue Ownership

- RepoRemedy manages issues labelled `reporemedy` that carry hidden metadata, `<!-- reporemedy: {"failure_id": ..., "reported_at": ...} -->`. Issues are matched by the metadata's `failure_id` (`{module}/{requirement}`), never by title, as people edit titles. The `[RepoRemedy]` title prefix only helps people recognize the issues.
- An issue body is written only on creation. Afterwards, RepoRemedy only comments and opens or closes issues, so it never overwrites human edits. Each comment carries metadata for the report it came from.
- Generated text escapes `@mentions`, so that report content never notifies GitHub users.

## Report and Compliance (`report.py`, `compliance.py`, `drafts.py`)

- In the current version, the report is expected to contain exactly one repository, and that repository must have been evaluated without errors; otherwise RepoRemedy stops before contacting GitHub.
- Each requirement result is mapped to a requirement status:

  | Report result | Requirement status |
  | --- | --- |
  | `error` (and `warning` with `--include-warnings`) | Fail |
  | `success`, `does_not_apply` | Pass |
  | `skipped`, `warning`, or missing from the report | Unknown |

  Most warnings mean that a requirement could not be checked, so by default they must never close an issue.
- Each RepoRemedy issue is matched to its requirement by `failure_id`. When two issues share a `failure_id`, the less recently updated one is ignored; issues without valid metadata are ignored. Both are reported as warnings.
- For a failure without an issue, an issue is drafted (title, description, context, resolution, and rationale from the report) when remediation creates it, which happens only if the user approves.

## State Management (`state.py`)

### Compliance State

The compliance state is the minimum information needed to choose an idempotent action. In RepoRemedy, this state is defined by the following pair:

1. The requirement, as reported (a requirement missing from the report is Unknown, so this always exists):
   - Its status: Fail, Pass, or Unknown.
   - The report timestamp.
2. The RepoRemedy issue, if there is one:
   - Whether it is open or closed.
   - Its last updated timestamp.

### State Table

The state table selects the action from the requirement status, the issue state, and whether the issue was updated before or after the report:

| Requirement | Issue | Issue updated | Action |
| --- | --- | --- | --- |
| Fail | None | | Create |
| Fail | Open | after the report | No action |
| Fail | Open | before the report | Update with Comment |
| Fail | Closed | after the report | No action (a maintainer closed it) |
| Fail | Closed | before the report | Reopen and comment |
| Pass | Open | after the report | No action (a maintainer changed it) |
| Pass | Open | before the report | Close and comment |
| Pass | Closed | any | No action |
| Unknown | any | any | No action |

Identical timestamps are practically unreachable, as they come from different clocks; see `state.py` for how they are handled. Applying any action advances the issue's timestamp past the report's, so the next run with the same report selects no action.

## Remediation (`remediation.py`)

- **Plan:** query the state table for each compliance item, and plan no action for issues that already carry metadata for this report or a later one (Consistency, c).
- **Apply:** perform only the actions the user approved, re-checking each issue before writing to it (Consistency, a and b), and report each result as applied, declined, skipped, or failed as soon as it is known. The `reporemedy` label is created only before the first approved create, so a triage PAT that cannot create it can still comment, close, and reopen.

## Consistency

GitHub offers no atomic or conditional writes for issues, and its issue list lags writes by about five seconds. RepoRemedy therefore cannot guarantee a consistent result, and instead guards each write and converges on re-runs. Re-running the same report after a successful run makes no changes.

|     | Problem                                                                                                                                            | Mitigation                                                                                                                                                                  |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| a   | **Stale plan.** An issue changes between planning and writing; confirming the plan can take minutes.                                               | Fetch the issue before each write; skip it if its state or `updated_at` changed. The next run plans it again.                                                               |
| b   | **Duplicate creation.** Overlapping runs both create an issue for the same failure.                                                                | List issues again just before creating. Runs on the same repository must not overlap; the list lag leaves a window of about five seconds.                                   |
| c   | **Clock skew.** The auditor's clock runs ahead of GitHub's, so RepoRemedy's own writes look older than the report, and each re-run comments again. | Plan no action for an issue whose body, or comments by users with repository access, already carry metadata for this report or a later one.                                 |
| d   | **Two-step changes.** Reopening or closing is followed by a comment; either may fail.                                                              | Change the state first. A comment advances `updated_at`, so commenting first would hide a failed state change from the next run. A failed comment is reported, not retried. |
| e   | **Partial runs.** Rate limits or network errors stop some writes.                                                                                  | Writes are not retried; each result is reported, and a re-run applies only what is still missing.                                                                           |
| f   | **Lost responses.** A create times out but succeeds.                                                                                               | Reported as a failure and never retried; the next run matches the issue by its metadata.                                                                                    |
| g   | **Disagreement with people.** A maintainer closes an issue whose failure is still reported.                                                        | That run respects the close; a later report reopens the issue. Every write requires the user's confirmation.                                                                |
| h   | **Lost issues.** Someone removes the label or the metadata.                                                                                        | RepoRemedy no longer sees the issue and creates a new one; issues without valid metadata are reported as warnings.                                                          |
