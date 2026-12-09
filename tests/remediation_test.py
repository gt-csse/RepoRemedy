# noqa: CPY001

import json
import textwrap

import pytest

from RepoRemedy.compliance import LABEL, RRCompliance
from RepoRemedy.drafts import DraftIssue
from RepoRemedy.github.issues import GitHubIssue, GitHubIssues
from RepoRemedy.github.session import GitHubSession
from RepoRemedy.remediation import ActionResult, Outcome, PlannedAction, Remediation
from RepoRemedy.report import Report
from RepoRemedy.state import RRAction
from github_json import EARLY, REPORT_PATH, CommentJson, IssueJson


ISSUES_URL = "https://api.github.com/repos/owner/repo/issues"
LABEL_URL = f"https://api.github.com/repos/owner/repo/labels/{LABEL}"
CREATED = "2026-01-02T10:00:00Z"
LATE = "2026-01-03T10:00:00Z"
METADATA_COMMENT = '<!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-02T10:00:00Z"} -->'


# ----------------------------------------------------------------------
def _Remediation(*issues_json: dict[str, object]) -> Remediation:
    compliance = RRCompliance(
        Report.FromFile(REPORT_PATH),
        [GitHubIssue.model_validate(issue_json) for issue_json in issues_json],
    )

    return Remediation(compliance, GitHubIssues(GitHubSession("https://github.com/owner/repo", "token"), 0))


# ----------------------------------------------------------------------
def _Planned(remediation: Remediation, failure_id: str, action: RRAction) -> PlannedAction:
    [item] = [item for item in remediation.compliance.GetItems() if item.failure_id == failure_id]
    return PlannedAction(item=item, action=action)


# ----------------------------------------------------------------------
def _Calls(mocked_responses) -> list[tuple[str, str]]:
    return [(call.request.method, call.request.url.split("?")[0]) for call in mocked_responses.calls]


# ----------------------------------------------------------------------
def test_Plan(mocked_responses):
    mocked_responses.get(f"{ISSUES_URL}/2/comments", json=[])
    remediation = _Remediation(
        IssueJson(1, "JOSS/License", state="closed", updated_at=CREATED),
        IssueJson(2, "GitHub/Description"),
        IssueJson(3, "GitHub/Wiki"),
    )

    assert [(planned.item.failure_id, planned.action, planned.note) for planned in remediation.Plan()] == [
        ("GitHub/License", RRAction.Create, None),
        (
            "JOSS/License",
            RRAction.Invalid,
            "The issue and report timestamps are identical; review the issue manually.",
        ),
        ("GitHub/Description", RRAction.Close, None),
        ("GitHub/Wiki", RRAction.NoAction, None),
    ]
    # Only issues that would be written have their comments read.
    assert _Calls(mocked_responses) == [("GET", f"{ISSUES_URL}/2/comments")]


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reported_at", "comments", "expected"),
    [
        (CREATED, [], RRAction.NoAction),
        (EARLY, [CommentJson(METADATA_COMMENT)], RRAction.NoAction),
        (
            EARLY,
            [CommentJson(METADATA_COMMENT.replace("GitHub/License", "JOSS/License"))],
            RRAction.UpdateWithComment,
        ),
        (
            EARLY,
            [CommentJson(METADATA_COMMENT.replace("2026-01-02", "2026-01-01"))],
            RRAction.UpdateWithComment,
        ),
        (EARLY, [CommentJson(METADATA_COMMENT, author_association="NONE")], RRAction.UpdateWithComment),
    ],
    ids=["BodyMetadata", "CommentMetadata", "OtherFailure", "OlderReport", "UntrustedCommenter"],
)
def test_PlanSkipsHandledReport(mocked_responses, reported_at, comments, expected):
    mocked_responses.get(f"{ISSUES_URL}/1/comments", json=comments)
    remediation = _Remediation(IssueJson(1, "GitHub/License", reported_at=reported_at))

    [planned, _] = remediation.Plan()

    assert planned.action == expected
    assert planned.note == (
        "RepoRemedy already acted on this report." if expected == RRAction.NoAction else None
    )


# ----------------------------------------------------------------------
def test_ApplyCreate(mocked_responses):
    mocked_responses.get(LABEL_URL, json={"name": LABEL})
    mocked_responses.get(ISSUES_URL, json=[IssueJson(5, "Other/Requirement")])
    mocked_responses.post(ISSUES_URL, json=IssueJson(9, "GitHub/License"))
    remediation = _Remediation()
    planned = _Planned(remediation, "GitHub/License", RRAction.Create)

    assert list(remediation.Apply([planned], [RRAction.Create])) == [
        ActionResult(planned=planned, outcome=Outcome.Applied, number=9),
    ]
    assert planned.item.result is not None
    assert (
        json.loads(mocked_responses.calls[2].request.body)
        == DraftIssue(
            remediation.compliance.report, remediation.compliance.repository, planned.item.result
        ).model_dump()
    )
    assert mocked_responses.calls[1].request.params == {
        "state": "all",
        "sort": "created",
        "direction": "asc",
        "labels": LABEL,
        "per_page": "100",
        "page": "1",
    }


# ----------------------------------------------------------------------
def test_ApplyCreateSkipsIssueCreatedSincePlanning(mocked_responses):
    mocked_responses.get(LABEL_URL, json={"name": LABEL})
    mocked_responses.get(ISSUES_URL, json=[IssueJson(5, "GitHub/License")])
    remediation = _Remediation()
    plan = [
        _Planned(remediation, "GitHub/License", RRAction.Create),
        _Planned(remediation, "JOSS/License", RRAction.Create),
    ]
    mocked_responses.post(ISSUES_URL, json=IssueJson(9, "JOSS/License"))

    assert [(result.outcome, result.message) for result in remediation.Apply(plan, [RRAction.Create])] == [
        (Outcome.Skipped, "An issue for this requirement was created since planning."),
        (Outcome.Applied, None),
    ]
    # The label is ensured and the issues are listed once, not before every create.
    assert _Calls(mocked_responses) == [("GET", LABEL_URL), ("GET", ISSUES_URL), ("POST", ISSUES_URL)]


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("failure_id", "state", "action", "expected_calls", "expected_comment"),
    [
        (
            "GitHub/License",
            "open",
            RRAction.UpdateWithComment,
            [("GET", f"{ISSUES_URL}/1"), ("POST", f"{ISSUES_URL}/1/comments")],
            textwrap.dedent(
                """\
                Still failing in the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC.

                ## Context

                No license value was set.

                <!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-02T10:00:00Z"} -->""",
            ),
        ),
        (
            "GitHub/License",
            "closed",
            RRAction.Reopen,
            [("GET", f"{ISSUES_URL}/1"), ("PATCH", f"{ISSUES_URL}/1"), ("POST", f"{ISSUES_URL}/1/comments")],
            textwrap.dedent(
                """\
                Reopened by RepoRemedy: failing again in the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC.

                ## Context

                No license value was set.

                <!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-02T10:00:00Z"} -->""",
            ),
        ),
        (
            "GitHub/Description",
            "open",
            RRAction.Close,
            [("GET", f"{ISSUES_URL}/1"), ("PATCH", f"{ISSUES_URL}/1"), ("POST", f"{ISSUES_URL}/1/comments")],
            textwrap.dedent(
                """\
                Closed by RepoRemedy: passing in the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC.

                <!-- reporemedy: {"failure_id":"GitHub/Description","reported_at":"2026-01-02T10:00:00Z"} -->""",
            ),
        ),
    ],
    ids=["Update", "Open", "Close"],
)
def test_ApplyChange(mocked_responses, failure_id, state, action, expected_calls, expected_comment):
    issue_json = IssueJson(1, failure_id, state=state)
    mocked_responses.get(f"{ISSUES_URL}/1", json=issue_json)
    mocked_responses.post(f"{ISSUES_URL}/1/comments", json=CommentJson("Comment"))

    if action != RRAction.UpdateWithComment:
        mocked_responses.patch(f"{ISSUES_URL}/1", json=issue_json)

    remediation = _Remediation(issue_json)
    planned = _Planned(remediation, failure_id, action)

    assert list(remediation.Apply([planned], [action])) == [
        ActionResult(planned=planned, outcome=Outcome.Applied, number=1),
    ]
    # The state changes before the comment.
    assert _Calls(mocked_responses) == expected_calls
    assert json.loads(mocked_responses.calls[-1].request.body) == {"body": expected_comment}


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "current",
    [
        {"status": 404},
        {"json": IssueJson(1, "GitHub/License", state="closed")},
        {"json": IssueJson(1, "GitHub/License", updated_at=LATE)},
    ],
    ids=["Deleted", "StateChanged", "Updated"],
)
def test_ApplySkipsChangedIssue(mocked_responses, current):
    mocked_responses.get(f"{ISSUES_URL}/1", **current)
    remediation = _Remediation(IssueJson(1, "GitHub/License"))
    planned = _Planned(remediation, "GitHub/License", RRAction.UpdateWithComment)

    assert list(remediation.Apply([planned], [RRAction.UpdateWithComment])) == [
        ActionResult(
            planned=planned,
            outcome=Outcome.Skipped,
            number=1,
            message="The issue was deleted or changed since planning; re-run to plan it again.",
        ),
    ]


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("action", "patch_status", "comment_status", "expected_message"),
    [
        (RRAction.Reopen, 500, None, f"500 Server Error: Internal Server Error for url: {ISSUES_URL}/1"),
        (
            RRAction.Reopen,
            200,
            500,
            "The state changed, but commenting failed: "
            f"500 Server Error: Internal Server Error for url: {ISSUES_URL}/1/comments",
        ),
        (
            RRAction.UpdateWithComment,
            None,
            500,
            f"500 Server Error: Internal Server Error for url: {ISSUES_URL}/1/comments",
        ),
    ],
    ids=["StateChange", "CommentAfterStateChange", "Comment"],
)
def test_ApplyChangeFailure(mocked_responses, action, patch_status, comment_status, expected_message):
    state = "closed" if action == RRAction.Reopen else "open"
    issue_json = IssueJson(1, "GitHub/License", state=state)
    mocked_responses.get(f"{ISSUES_URL}/1", json=issue_json)

    if patch_status is not None:
        mocked_responses.patch(f"{ISSUES_URL}/1", status=patch_status, json=issue_json)

    if comment_status is not None:
        mocked_responses.post(f"{ISSUES_URL}/1/comments", status=comment_status)

    remediation = _Remediation(issue_json)
    planned = _Planned(remediation, "GitHub/License", action)

    assert list(remediation.Apply([planned], [action])) == [
        ActionResult(planned=planned, outcome=Outcome.Failed, number=1, message=expected_message),
    ]


# ----------------------------------------------------------------------
def test_ApplyCreateFailure(mocked_responses):
    mocked_responses.get(LABEL_URL, json={"name": LABEL})
    mocked_responses.get(ISSUES_URL, json=[])
    mocked_responses.post(ISSUES_URL, status=500)
    remediation = _Remediation()
    planned = _Planned(remediation, "GitHub/License", RRAction.Create)

    assert list(remediation.Apply([planned], [RRAction.Create])) == [
        ActionResult(
            planned=planned,
            outcome=Outcome.Failed,
            message=f"500 Server Error: Internal Server Error for url: {ISSUES_URL}",
        ),
    ]


# ----------------------------------------------------------------------
def test_ApplyOnlyApprovedWrites(mocked_responses):
    remediation = _Remediation(IssueJson(1, "GitHub/Description"))
    create = _Planned(remediation, "GitHub/License", RRAction.Create)
    close = _Planned(remediation, "GitHub/Description", RRAction.Close)
    no_action = _Planned(remediation, "JOSS/License", RRAction.NoAction)

    assert list(remediation.Apply([create, close, no_action], [RRAction.UpdateWithComment])) == [
        ActionResult(planned=create, outcome=Outcome.Declined),
        ActionResult(planned=close, outcome=Outcome.Declined, number=1),
    ]
    # Without an approved create, not even the label is requested, which a triage PAT could not add.
    assert len(mocked_responses.calls) == 0
