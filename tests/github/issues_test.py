# noqa: CPY001

import datetime
import json
import re

import pydantic as pyd
import pytest
import requests
import responses

from RepoRemedy.github.issues import (
    MAX_BODY_LENGTH,
    GitHubComment,
    GitHubIssue,
    GitHubIssues,
    GitHubPermissionError,
    IssueState,
    NewComment,
    NewIssue,
    RRMetadata,
    WriteResult,
)
from RepoRemedy.github.session import GitHubSession
from github_json import CommentJson, IssueJson


GITHUB_URL = "https://github.com/owner/repo"
API_URL = "https://api.github.com/repos/owner/repo"
ISSUES_URL = f"{API_URL}/issues"
LABELS_URL = f"{API_URL}/labels"

ROLES = ("admin", "maintain", "push", "triage", "pull")


# ----------------------------------------------------------------------
def _Issues(github_pat: str | None = "token", write_interval_seconds: float = 0) -> GitHubIssues:
    return GitHubIssues(GitHubSession(GITHUB_URL, github_pat), write_interval_seconds)


# ----------------------------------------------------------------------
def _Permissions(role: str) -> dict[str, bool]:
    # GitHub reports a role along with every role below it.
    return {name: index >= ROLES.index(role) for index, name in enumerate(ROLES)}


# ----------------------------------------------------------------------
def _Numbers(issues: list[GitHubIssue]) -> list[int]:
    return [issue.number for issue in issues]


# ----------------------------------------------------------------------
def _IssueResult(number: int) -> WriteResult[GitHubIssue]:
    return WriteResult[GitHubIssue](value=GitHubIssue.model_validate(IssueJson(number)))


# ----------------------------------------------------------------------
@pytest.mark.parametrize("role", ["admin", "maintain", "push", "triage"])
def test_VerifyPermissions(mocked_responses, role):
    mocked_responses.get(API_URL, json={"has_issues": True, "permissions": _Permissions(role)})

    _Issues().VerifyPermissions()

    assert mocked_responses.calls[0].request.headers["Authorization"] == "Bearer token"


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "repo",
    [
        {"has_issues": True, "permissions": _Permissions("pull")},
        {"has_issues": True},
    ],
)
def test_VerifyPermissionsInsufficientRole(mocked_responses, repo):
    mocked_responses.get(API_URL, json=repo)

    with pytest.raises(
        GitHubPermissionError,
        match=re.escape(
            f"The provided PAT requires triage access or higher to manage issues in '{GITHUB_URL}'."
        ),
    ):
        _Issues().VerifyPermissions()


# ----------------------------------------------------------------------
def test_VerifyPermissionsWithoutPat(mocked_responses):
    with pytest.raises(
        GitHubPermissionError,
        match=re.escape(f"A GitHub PAT is required to manage issues in '{GITHUB_URL}'."),
    ):
        _Issues(None).VerifyPermissions()

    assert len(mocked_responses.calls) == 0


# ----------------------------------------------------------------------
def test_VerifyPermissionsRepoNotFound(mocked_responses):
    mocked_responses.get(API_URL, status=404)

    with pytest.raises(
        GitHubPermissionError,
        match=re.escape(f"'{GITHUB_URL}' does not exist or is not accessible with the provided PAT."),
    ):
        _Issues().VerifyPermissions()


# ----------------------------------------------------------------------
def test_VerifyPermissionsIssuesDisabled(mocked_responses):
    mocked_responses.get(API_URL, json={"has_issues": False, "permissions": _Permissions("admin")})

    with pytest.raises(GitHubPermissionError, match=re.escape(f"Issues are disabled in '{GITHUB_URL}'.")):
        _Issues().VerifyPermissions()


# ----------------------------------------------------------------------
def test_VerifyPermissionsHttpError(mocked_responses):
    mocked_responses.get(API_URL, status=401)

    with pytest.raises(
        requests.HTTPError, match=re.escape(f"401 Client Error: Unauthorized for url: {API_URL}")
    ):
        _Issues().VerifyPermissions()


# ----------------------------------------------------------------------
@pytest.mark.parametrize("state", list(IssueState))
def test_ListIssuesState(mocked_responses, state):
    mocked_responses.get(ISSUES_URL, json=[])

    assert _Issues().ListIssues(state) == []
    assert mocked_responses.calls[0].request.params == {
        "state": str(state),
        "sort": "created",
        "direction": "asc",
        "per_page": "100",
        "page": "1",
    }


# ----------------------------------------------------------------------
def test_ListIssuesLabel(mocked_responses):
    mocked_responses.get(ISSUES_URL, json=[])

    _Issues().ListIssues(label="reporemedy")

    assert mocked_responses.calls[0].request.params["labels"] == "reporemedy"


# ----------------------------------------------------------------------
def test_ListIssuesParsesIssue(mocked_responses):
    mocked_responses.get(ISSUES_URL, json=[IssueJson(7, state="closed", body="Details")])

    assert _Issues().ListIssues() == [
        GitHubIssue(
            number=7,
            title="Issue 7",
            state=IssueState.Closed,
            labels=["reporemedy"],
            body="Details",
            updated_at=datetime.datetime(2026, 1, 1, 10, 0, 0, tzinfo=datetime.UTC),
        ),
    ]


# ----------------------------------------------------------------------
def test_ListIssuesExcludesPullRequests(mocked_responses):
    mocked_responses.get(ISSUES_URL, json=[IssueJson(1), IssueJson(2, pull_request={"url": "..."})])

    assert _Numbers(_Issues().ListIssues()) == [1]


# ----------------------------------------------------------------------
def test_ListIssuesTitlePrefix(mocked_responses):
    mocked_responses.get(ISSUES_URL, json=[IssueJson(1, title="[RR] One"), IssueJson(2, title="Other [RR]")])

    assert _Numbers(_Issues().ListIssues(title_prefix="[RR]")) == [1]


# ----------------------------------------------------------------------
def test_ListIssuesPagination(mocked_responses):
    mocked_responses.get(
        ISSUES_URL,
        json=[IssueJson(1)],
        headers={"Link": '<https://api.github.com/repositories/1/issues?page=2>; rel="next"'},
    )
    mocked_responses.get(ISSUES_URL, json=[IssueJson(2)])

    assert _Numbers(_Issues().ListIssues()) == [1, 2]
    assert [call.request.params["page"] for call in mocked_responses.calls] == ["1", "2"]


# ----------------------------------------------------------------------
def test_ListIssuesDeduplicates(mocked_responses):
    mocked_responses.get(
        ISSUES_URL,
        json=[IssueJson(1), IssueJson(2, title="Old title")],
        headers={"Link": '<https://api.github.com/repositories/1/issues?page=2>; rel="next"'},
    )
    mocked_responses.get(ISSUES_URL, json=[IssueJson(2, title="New title"), IssueJson(3)])

    assert [(issue.number, issue.title) for issue in _Issues().ListIssues()] == [
        (1, "Issue 1"),
        (2, "New title"),
        (3, "Issue 3"),
    ]


# ----------------------------------------------------------------------
def test_ListIssuesHttpError(mocked_responses):
    mocked_responses.get(ISSUES_URL, status=404)

    with pytest.raises(requests.HTTPError, match=re.escape("404 Client Error: Not Found for url: ")):
        _Issues().ListIssues()


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("write", "method", "url", "expected_payload"),
    [
        (
            lambda issues: issues.CreateIssue(NewIssue(title="[RR] Issue", body="Details", labels=["rr"])),
            "POST",
            ISSUES_URL,
            {"title": "[RR] Issue", "body": "Details", "labels": ["rr"]},
        ),
        (
            lambda issues: issues.CloseIssue(7),
            "PATCH",
            f"{ISSUES_URL}/7",
            {"state": "closed", "state_reason": "completed"},
        ),
        (
            lambda issues: issues.ReopenIssue(7),
            "PATCH",
            f"{ISSUES_URL}/7",
            {"state": "open"},
        ),
    ],
    ids=["Create", "Close", "Reopen"],
)
def test_WriteIssues(mocked_responses, write, method, url, expected_payload):
    mocked_responses.add(method, url, json=IssueJson(7))

    assert write(_Issues()) == _IssueResult(7)
    assert json.loads(mocked_responses.calls[0].request.body) == expected_payload


# ----------------------------------------------------------------------
def test_WriteIssueFailure(mocked_responses):
    mocked_responses.patch(f"{ISSUES_URL}/2", status=503)

    # Failures are returned rather than raised, so that remediation can go on to the next issue.
    assert _Issues().CloseIssue(2) == WriteResult[GitHubIssue](
        error=f"503 Server Error: Service Unavailable for url: {ISSUES_URL}/2",
    )

    # Writes are not retried, as a retried create could duplicate an issue.
    assert len(mocked_responses.calls) == 1


# ----------------------------------------------------------------------
def test_WriteIssueUnexpectedResponse(mocked_responses):
    mocked_responses.patch(f"{ISSUES_URL}/1", json={})

    with pytest.raises(pyd.ValidationError) as expected:
        GitHubIssue.model_validate({})

    # The write may have happened, so it is reported rather than abandoning the remaining writes.
    assert _Issues().CloseIssue(1) == WriteResult[GitHubIssue](error=str(expected.value))


# ----------------------------------------------------------------------
def test_WriteIssuesThrottled(mocked_responses, monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    mocked_responses.patch(f"{ISSUES_URL}/1", json=IssueJson(1))
    mocked_responses.patch(f"{ISSUES_URL}/2", json=IssueJson(2))
    mocked_responses.patch(f"{ISSUES_URL}/3", json=IssueJson(3))

    issues = _Issues(write_interval_seconds=0.5)
    issues.ReopenIssue(1)
    issues.ReopenIssue(2)
    issues.CloseIssue(3)

    # Writes of any kind are spaced, but the first is not delayed.
    assert sleeps == [0.5, 0.5]


# ----------------------------------------------------------------------
METADATA = RRMetadata(
    failure_id="GitHub/License", reported_at=datetime.datetime(2026, 1, 1, 10, tzinfo=datetime.UTC)
)
METADATA_COMMENT = '<!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-01T10:00:00Z"} -->'


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (None, METADATA_COMMENT),
        ("Details", f"Details\n\n{METADATA_COMMENT}"),
        (
            'Details\n\n<!-- reporemedy: {"failure_id":"old","reported_at":"2025-01-01T00:00:00Z"} -->\n',
            f"Details\n\n{METADATA_COMMENT}",
        ),
    ],
    ids=["Empty", "Append", "Replace"],
)
def test_RRMetadataApplyTo(body, expected):
    assert METADATA.ApplyTo(body) == expected


# ----------------------------------------------------------------------
def test_RRMetadataApplyToTruncatesLongBody():
    truncated = "\n\n_(Truncated to fit GitHub's length limit.)_"
    suffix = f"{truncated}\n\n{METADATA_COMMENT}"
    expected = "x" * (MAX_BODY_LENGTH - len(suffix)) + suffix

    # Issue bodies and comments share this limit, and the metadata must survive the cut.
    assert METADATA.ApplyTo("x" * MAX_BODY_LENGTH) == expected


# ----------------------------------------------------------------------
def test_RRMetadataEscapesCommentEnd():
    metadata = METADATA.model_copy(update={"failure_id": "a-->b"})
    body = metadata.ApplyTo("Details")

    assert body.count("-->") == 1
    assert RRMetadata.FromBody(body) == metadata


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "body",
    [
        None,
        "Details",
        "<!-- reporemedy: not json -->",
        '<!-- reporemedy: {"failure_id":"GitHub/License"} -->',
        '<!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-02T10:00:00"} -->',
    ],
    ids=["None", "NoMetadata", "InvalidJson", "MissingField", "NoTimezone"],
)
def test_RRMetadataFromBodyMissingOrMalformed(body):
    assert RRMetadata.FromBody(body) is None


# ----------------------------------------------------------------------
def test_GitHubIssueRRMetadata(mocked_responses):
    mocked_responses.get(ISSUES_URL, json=[IssueJson(1, body=f"Details\n\n{METADATA_COMMENT}")])

    assert _Issues().ListIssues()[0].rr_metadata == METADATA


# ----------------------------------------------------------------------
def test_EnsureLabelExists(mocked_responses):
    mocked_responses.get(f"{LABELS_URL}/good%20first%20issue", json={"name": "good first issue"})

    _Issues().EnsureLabel("good first issue")

    assert len(mocked_responses.calls) == 1


# ----------------------------------------------------------------------
@pytest.mark.parametrize("create_status", [201, 422], ids=["Created", "CreatedByAnotherRun"])
def test_EnsureLabelCreates(mocked_responses, create_status):
    mocked_responses.get(f"{LABELS_URL}/reporemedy", status=404)
    mocked_responses.post(LABELS_URL, status=create_status, json={})

    _Issues().EnsureLabel("reporemedy")

    assert json.loads(mocked_responses.calls[1].request.body) == {
        "name": "reporemedy",
        "color": "ededed",
        "description": "Managed by RepoRemedy",
    }


# ----------------------------------------------------------------------
@pytest.mark.parametrize("create_status", [403, 404])
def test_EnsureLabelCannotCreate(mocked_responses, create_status):
    mocked_responses.get(f"{LABELS_URL}/reporemedy", status=404)
    mocked_responses.post(LABELS_URL, status=create_status)

    with pytest.raises(
        GitHubPermissionError,
        match=re.escape(
            f"The label 'reporemedy' does not exist in '{GITHUB_URL}', and the provided PAT cannot create it "
            "(write access is required). Create it under Issues > Labels."
        ),
    ):
        _Issues().EnsureLabel("reporemedy")


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("get_status", "create_status", "failed_url"),
    [
        (401, None, f"{LABELS_URL}/reporemedy"),
        (404, 401, LABELS_URL),
    ],
    ids=["Get", "Create"],
)
def test_EnsureLabelHttpError(mocked_responses, get_status, create_status, failed_url):
    mocked_responses.get(f"{LABELS_URL}/reporemedy", status=get_status)

    if create_status:
        mocked_responses.post(LABELS_URL, status=create_status)

    with pytest.raises(
        requests.HTTPError, match=re.escape(f"401 Client Error: Unauthorized for url: {failed_url}")
    ):
        _Issues().EnsureLabel("reporemedy")


# ----------------------------------------------------------------------
def test_GetIssue(mocked_responses):
    mocked_responses.get(f"{ISSUES_URL}/7", json=IssueJson(7))

    assert _Issues().GetIssue(7) == GitHubIssue.model_validate(IssueJson(7))


# ----------------------------------------------------------------------
@pytest.mark.parametrize("status", [404, 410])
def test_GetIssueDeleted(mocked_responses, status):
    mocked_responses.get(f"{ISSUES_URL}/7", status=status)

    assert _Issues().GetIssue(7) is None


# ----------------------------------------------------------------------
def test_GetIssueHttpError(mocked_responses):
    mocked_responses.get(f"{ISSUES_URL}/7", status=401)

    with pytest.raises(
        requests.HTTPError, match=re.escape(f"401 Client Error: Unauthorized for url: {ISSUES_URL}/7")
    ):
        _Issues().GetIssue(7)


# ----------------------------------------------------------------------
def test_ListComments(mocked_responses):
    mocked_responses.get(
        f"{ISSUES_URL}/7/comments",
        json=[CommentJson("Human comment"), CommentJson(METADATA.ApplyTo("Update"), comment_id=2)],
    )

    comments = _Issues().ListComments(7)

    assert [(comment.id, comment.rr_metadata) for comment in comments] == [(1, None), (2, METADATA)]
    assert mocked_responses.calls[0].request.params == {"per_page": "100", "page": "1"}


# ----------------------------------------------------------------------
def test_AddComment(mocked_responses):
    mocked_responses.post(f"{ISSUES_URL}/7/comments", json=CommentJson("Update"))

    assert _Issues().AddComment(NewComment(number=7, body="Update")) == WriteResult[GitHubComment](
        value=GitHubComment.model_validate(CommentJson("Update")),
    )
    assert json.loads(mocked_responses.calls[0].request.body) == {"body": "Update"}
