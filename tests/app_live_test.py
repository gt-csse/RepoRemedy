# noqa: CPY001

# Runs the RepoRemedy command line against a real GitHub repository (see the live_repository fixture),
# with generated reports that make it create, update with a comment, close, and reopen issues. Each run
# leaves two closed issues behind, as the REST API cannot delete issues.

import datetime
import json
import time
import uuid

from pathlib import Path

from typer.testing import CliRunner

from RepoRemedy import compliance
from RepoRemedy.__main__ import PAT_ENVIRONMENT_VARIABLE, app
from RepoRemedy.drafts import TITLE_PREFIX
from RepoRemedy.github.issues import GitHubIssue, GitHubIssues, IssueState
from github_json import ReportJson


LISTING_TIMEOUT_SECONDS = 60
# Their results change between reports to produce every write.
REQUIREMENTS = ("A", "B")


# ----------------------------------------------------------------------
def _RunReport(
    tmp_path: Path,
    github_url: str,
    module: str,
    created: datetime.datetime,
    results: dict[str, str],
) -> None:
    report_json = ReportJson(created=created.isoformat())
    [repository] = report_json["repositories"]
    repository["common_arguments"]["url"] = github_url
    repository["results"] = [
        {
            "module": module,
            "requirement": requirement,
            "description": f"Live test requirement {requirement}.",
            "result": result,
            "context": f"Reported as {result}.",
            "resolution": None,
            "rationale": None,
        }
        for requirement, result in results.items()
    ]

    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report_json), encoding="utf-8")

    result = CliRunner().invoke(app, [str(report_path), "--apply", "--yes"])
    assert result.exit_code == 0, result.output


# ----------------------------------------------------------------------
def _WaitForListing(issues: GitHubIssues, title_prefix: str) -> dict[str, GitHubIssue]:
    # RepoRemedy plans from the issue list, which lags behind writes, so each run must wait until the
    # list shows the previous run's writes; otherwise it would plan from stale issues.
    start = time.monotonic()

    while True:
        listed = issues.ListIssues(IssueState.All, compliance.LABEL, title_prefix)
        current = [issues.GetIssue(issue.number) for issue in listed]

        caught_up = all(
            fetched is not None and (fetched.state, fetched.updated_at) == (issue.state, issue.updated_at)
            for issue, fetched in zip(listed, current, strict=True)
        )

        if caught_up and len(listed) == len(REQUIREMENTS):
            return {issue.title.removeprefix(title_prefix).strip(): issue for issue in listed}

        assert time.monotonic() - start < LISTING_TIMEOUT_SECONDS, "The issue list did not catch up."
        time.sleep(2)


# ----------------------------------------------------------------------
def _Summary(
    issues: GitHubIssues, listed: dict[str, GitHubIssue]
) -> dict[str, tuple[IssueState, list[datetime.datetime]]]:
    # Each RepoRemedy comment records the report it came from.
    return {
        requirement: (
            issue.state,
            [
                comment.rr_metadata.reported_at
                for comment in issues.ListComments(issue.number)
                if comment.rr_metadata is not None
            ],
        )
        for requirement, issue in listed.items()
    }


# ----------------------------------------------------------------------
def _NextReportTime(listed: dict[str, GitHubIssue]) -> datetime.datetime:
    # Taken from GitHub's clock, so that local clock skew cannot make the issues look newer than the report.
    return max(issue.updated_at for issue in listed.values()) + datetime.timedelta(seconds=1)


# ----------------------------------------------------------------------
def test_RemediationLifecycle(live_repository, live_issues, monkeypatch, tmp_path):
    github_url, github_pat = live_repository
    monkeypatch.setenv(PAT_ENVIRONMENT_VARIABLE, github_pat)

    # A module unique to this run keeps other runs' issues out of its requirements.
    module = f"LiveTest{uuid.uuid4().hex[:8]}"
    title_prefix = f"{TITLE_PREFIX} {module}:"

    try:
        # An hour back keeps the first report older than RepoRemedy's writes despite local clock skew.
        created_1 = datetime.datetime.now(datetime.UTC).replace(microsecond=0) - datetime.timedelta(hours=1)
        _RunReport(tmp_path, github_url, module, created_1, {"A": "error", "B": "error"})
        listed = _WaitForListing(live_issues, title_prefix)

        assert _Summary(live_issues, listed) == {"A": (IssueState.Open, []), "B": (IssueState.Open, [])}
        assert {issue.rr_metadata.reported_at for issue in listed.values() if issue.rr_metadata} == {
            created_1
        }

        created_2 = _NextReportTime(listed)
        _RunReport(tmp_path, github_url, module, created_2, {"A": "error", "B": "success"})
        listed = _WaitForListing(live_issues, title_prefix)

        # Update with Comment, and Close
        assert _Summary(live_issues, listed) == {
            "A": (IssueState.Open, [created_2]),
            "B": (IssueState.Closed, [created_2]),
        }

        created_3 = _NextReportTime(listed)
        _RunReport(tmp_path, github_url, module, created_3, {"A": "success", "B": "error"})
        listed = _WaitForListing(live_issues, title_prefix)

        # Close, and Reopen
        assert _Summary(live_issues, listed) == {
            "A": (IssueState.Closed, [created_2, created_3]),
            "B": (IssueState.Open, [created_2, created_3]),
        }

        # Re-running the same report must not write again.
        _RunReport(tmp_path, github_url, module, created_3, {"A": "success", "B": "error"})
        assert _WaitForListing(live_issues, title_prefix) == listed
    finally:
        # The list may lag behind the last write; an issue missed here is closed by hand.
        for issue in live_issues.ListIssues(IssueState.Open, compliance.LABEL, title_prefix):
            live_issues.CloseIssue(issue.number)
