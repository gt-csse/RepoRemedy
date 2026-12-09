# noqa: CPY001

import datetime

import pytest

from RepoRemedy.compliance import ComplianceItem, ReportError, RRCompliance
from RepoRemedy.github.issues import GitHubIssue, IssueState
from RepoRemedy.report import Report
from RepoRemedy.state import GHIssue, GHIssueState, RARequirement, RARequirementState
from github_json import EARLY, IssueJson, ReportJson


CREATED = datetime.datetime(2026, 1, 2, 10, 0, 0, tzinfo=datetime.UTC)
LATE = "2026-01-03T10:00:00Z"


# ----------------------------------------------------------------------
def _Compliance(issues: list[GitHubIssue] | None = None) -> RRCompliance:
    return RRCompliance(Report.model_validate(ReportJson()), issues or [])


# ----------------------------------------------------------------------
def _Issue(
    number: int,
    failure_id: str,
    *,
    state: str = "open",
    updated_at: str = EARLY,
    body: str | None = None,
) -> GitHubIssue:
    issue_json = IssueJson(number, failure_id, state=state, updated_at=updated_at)

    if body is not None:
        issue_json["body"] = body

    return GitHubIssue.model_validate(issue_json)


# ----------------------------------------------------------------------
def _RARequirement(item: ComplianceItem) -> RARequirementState:
    assert item.state.ra_requirement is not None
    return item.state.ra_requirement


# ----------------------------------------------------------------------
def _RRIssue(item: ComplianceItem) -> GHIssueState:
    assert item.state.rr_issue is not None
    return item.state.rr_issue


# ----------------------------------------------------------------------
def _Summary(compliance: RRCompliance) -> list[tuple[str, int | None, RARequirement, GHIssue | None]]:
    return [
        (
            item.failure_id,
            None if item.issue is None else item.issue.number,
            _RARequirement(item).status,
            None if item.state.rr_issue is None else item.state.rr_issue.status,
        )
        for item in compliance.GetItems()
    ]


# ----------------------------------------------------------------------
def test_WithoutIssues():
    compliance = _Compliance()

    assert _Summary(compliance) == [
        ("GitHub/License", None, RARequirement.Fail, None),
        ("JOSS/License", None, RARequirement.Fail, None),
    ]
    assert all(_RARequirement(item).reported_at == CREATED for item in compliance.GetItems())
    assert compliance.warnings == []


# ----------------------------------------------------------------------
def test_IncludeWarnings():
    compliance = RRCompliance(Report.model_validate(ReportJson()), [], include_warnings=True)

    assert [item.failure_id for item in compliance.GetItems()] == [
        "GitHub/License",
        "JOSS/License",
        "GitHub/Topics",
    ]


# ----------------------------------------------------------------------
def test_MatchesIssues():
    compliance = _Compliance(
        [
            _Issue(1, "GitHub/License"),
            _Issue(2, "GitHub/Description", updated_at=LATE),
            _Issue(3, "GitHub/Wiki", state=IssueState.Closed),
            _Issue(4, "GitHub/Removed"),
            _Issue(5, "JOSS/License", state=IssueState.Closed),
        ],
    )

    assert _Summary(compliance) == [
        ("GitHub/License", 1, RARequirement.Fail, GHIssue.Open),
        ("JOSS/License", 5, RARequirement.Fail, GHIssue.Closed),
        ("GitHub/Description", 2, RARequirement.Pass, GHIssue.Open),
        ("GitHub/Wiki", 3, RARequirement.Unknown, GHIssue.Closed),
        ("GitHub/Removed", 4, RARequirement.Unknown, GHIssue.Open),
    ]

    items = compliance.GetItems()
    assert _RRIssue(items[2]).last_updated == datetime.datetime(2026, 1, 3, 10, tzinfo=datetime.UTC)
    assert items[4].result is None


# ----------------------------------------------------------------------
def test_DuplicateIssuesUseMostRecentlyUpdated():
    compliance = _Compliance([_Issue(7, "GitHub/License", updated_at=LATE), _Issue(6, "GitHub/License")])

    assert _Summary(compliance)[0] == ("GitHub/License", 7, RARequirement.Fail, GHIssue.Open)
    assert compliance.warnings == [
        "Issues #6 and #7 are both for 'GitHub/License'; #6, the less recently updated, is ignored.",
    ]


# ----------------------------------------------------------------------
def test_IssueWithoutMetadataIsIgnored():
    compliance = _Compliance([_Issue(8, "GitHub/License", body="Metadata removed by an edit.")])

    assert _Summary(compliance)[0] == ("GitHub/License", None, RARequirement.Fail, None)
    assert compliance.warnings == ["Issue #8 has no valid RepoRemedy metadata and is ignored."]


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"error": "Interrupted."}, "The report is incomplete: Interrupted."),
        ({"repositories": []}, "The report must contain exactly one repository; it contains 0."),
        (
            {
                "repositories": [
                    {
                        "common_arguments": {
                            "url": "https://github.com/example-org/example-repo",
                            "branch": None,
                        },
                        "error": "Not found.",
                        "results": None,
                    },
                ],
            },
            "The report could not evaluate 'https://github.com/example-org/example-repo': Not found.",
        ),
    ],
)
def test_RejectsUnusableReport(overrides, message):
    report = Report.model_validate(ReportJson(**overrides))

    with pytest.raises(ReportError) as ex:
        RRCompliance(report, [])

    assert str(ex.value) == message
