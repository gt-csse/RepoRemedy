# noqa: CPY001

import datetime
import itertools

import pytest

from RepoRemedy.state import (
    ComplianceState,
    GHIssue,
    GHIssueState,
    Ordering,
    RARequirement,
    RARequirementState,
    RRAction,
    StateManager,
)
from RepoRemedy.remediation import WRITE_ACTIONS


EARLY = "2026-01-01T10:00:00Z"
LATE = "2026-01-02T10:00:00Z"
LATER = "2026-01-03T10:00:00Z"

STATE_MANAGER = StateManager()


# ----------------------------------------------------------------------
def _ComplianceState(
    reported_at: str,
    status: GHIssue | None = None,
    last_updated: str | None = None,
    ra_status: RARequirement = RARequirement.Fail,
) -> ComplianceState:
    return ComplianceState.model_validate(
        {
            "ra_requirement": {"reported_at": reported_at, "status": ra_status},
            "rr_issue": None if status is None else {"status": status, "last_updated": last_updated},
        }
    )


# ----------------------------------------------------------------------
def _Run(state: ComplianceState) -> tuple[RRAction, ComplianceState]:
    # Simulates a successful run: every write leaves the issue updated after the report. A two-step
    # reopen whose comment fails ends in the same state, as the reopen alone advances updated_at.
    action = STATE_MANAGER.QueryComplianceAction(state)
    status = {
        RRAction.Create: GHIssue.Open,
        RRAction.UpdateWithComment: GHIssue.Open,
        RRAction.Reopen: GHIssue.Open,
        RRAction.Close: GHIssue.Closed,
    }.get(action)

    if status is None:
        return action, state

    return action, state.model_copy(update={"rr_issue": GHIssueState(status=status, last_updated=LATER)})


# ----------------------------------------------------------------------
# Written out independently of StateManager.state_table, so that a change to the table fails here.
@pytest.mark.parametrize(
    ("ra_requirement", "gh_issue", "ordering", "action"),
    [
        (RARequirement.Fail, GHIssue.NA, Ordering.NA, RRAction.Create),
        (RARequirement.Fail, GHIssue.Open, Ordering.IssueLater, RRAction.NoAction),
        (RARequirement.Fail, GHIssue.Open, Ordering.IssueEqual, RRAction.NoAction),
        (RARequirement.Fail, GHIssue.Open, Ordering.IssueEarlier, RRAction.UpdateWithComment),
        (RARequirement.Fail, GHIssue.Closed, Ordering.IssueLater, RRAction.NoAction),
        (RARequirement.Fail, GHIssue.Closed, Ordering.IssueEqual, RRAction.Invalid),
        (RARequirement.Fail, GHIssue.Closed, Ordering.IssueEarlier, RRAction.Reopen),
        (RARequirement.Pass, GHIssue.NA, Ordering.NA, RRAction.Invalid),
        (RARequirement.Pass, GHIssue.Open, Ordering.IssueLater, RRAction.NoAction),
        (RARequirement.Pass, GHIssue.Open, Ordering.IssueEqual, RRAction.Close),
        (RARequirement.Pass, GHIssue.Open, Ordering.IssueEarlier, RRAction.Close),
        (RARequirement.Pass, GHIssue.Closed, Ordering.IssueLater, RRAction.NoAction),
        (RARequirement.Pass, GHIssue.Closed, Ordering.IssueEqual, RRAction.NoAction),
        (RARequirement.Pass, GHIssue.Closed, Ordering.IssueEarlier, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.NA, Ordering.NA, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.Open, Ordering.IssueLater, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.Open, Ordering.IssueEqual, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.Open, Ordering.IssueEarlier, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.Closed, Ordering.IssueLater, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.Closed, Ordering.IssueEqual, RRAction.NoAction),
        (RARequirement.Unknown, GHIssue.Closed, Ordering.IssueEarlier, RRAction.NoAction),
    ],
)
def test_QueryAction(ra_requirement, gh_issue, ordering, action):
    assert STATE_MANAGER.QueryAction(ra_requirement, gh_issue, ordering) == action


# ----------------------------------------------------------------------
def test_QueryActionUnknownState():
    # Combinations missing from the table, such as an issue without an ordering, need no action.
    assert STATE_MANAGER.QueryAction(RARequirement.Pass, GHIssue.Open, Ordering.NA) == RRAction.NoAction


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("issue_ts", "report_ts", "expected"),
    [
        (EARLY, LATE, Ordering.IssueEarlier),
        (LATE, EARLY, Ordering.IssueLater),
        (EARLY, EARLY, Ordering.IssueEqual),
    ],
)
def test_OrderingFromTimeStamp(issue_ts, report_ts, expected):
    assert (
        Ordering.FromTimeStamp(
            issue_ts=datetime.datetime.fromisoformat(issue_ts),
            report_ts=datetime.datetime.fromisoformat(report_ts),
        )
        == expected
    )


# ----------------------------------------------------------------------
def test_RARequirementStateFromString():
    state = RARequirementState(reported_at=EARLY)

    assert state.reported_at == datetime.datetime(2026, 1, 1, 10, 0, 0, tzinfo=datetime.UTC)
    assert state.status == RARequirement.Fail


# ----------------------------------------------------------------------
def test_GHIssueStateFromString():
    state = GHIssueState(status="Closed", last_updated=LATE)

    assert state.status == GHIssue.Closed
    assert state.last_updated == datetime.datetime(2026, 1, 2, 10, 0, 0, tzinfo=datetime.UTC)


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reported_at", "status", "last_updated", "ra_status", "expected"),
    [
        (EARLY, None, None, RARequirement.Fail, RRAction.Create),
        (EARLY, GHIssue.Open, LATE, RARequirement.Fail, RRAction.NoAction),
        (EARLY, GHIssue.Open, EARLY, RARequirement.Fail, RRAction.NoAction),
        (LATE, GHIssue.Open, EARLY, RARequirement.Fail, RRAction.UpdateWithComment),
        (EARLY, GHIssue.Closed, LATE, RARequirement.Fail, RRAction.NoAction),
        (EARLY, GHIssue.Closed, EARLY, RARequirement.Fail, RRAction.Invalid),
        (LATE, GHIssue.Closed, EARLY, RARequirement.Fail, RRAction.Reopen),
        (EARLY, GHIssue.Open, LATE, RARequirement.Pass, RRAction.NoAction),
        (LATE, GHIssue.Open, EARLY, RARequirement.Pass, RRAction.Close),
        (EARLY, None, None, RARequirement.Unknown, RRAction.NoAction),
        (LATE, GHIssue.Open, EARLY, RARequirement.Unknown, RRAction.NoAction),
        (LATE, GHIssue.Closed, EARLY, RARequirement.Unknown, RRAction.NoAction),
    ],
)
def test_QueryComplianceAction(reported_at, status, last_updated, ra_status, expected):
    assert (
        STATE_MANAGER.QueryComplianceAction(
            _ComplianceState(reported_at, status, last_updated, ra_status),
        )
        == expected
    )


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reported_at", "ra_status", "status", "last_updated"),
    [
        (reported_at, ra_status, status, last_updated)
        for (reported_at, ra_status), (status, last_updated) in itertools.product(
            [(LATE, ra_status) for ra_status in RARequirement],
            [(None, None), *itertools.product([GHIssue.Open, GHIssue.Closed], [EARLY, LATE, LATER])],
        )
    ],
)
def test_QueryComplianceActionIsIdempotent(reported_at, ra_status, status, last_updated):
    # Re-running the same report after a successful run must not write again.
    _, state = _Run(_ComplianceState(reported_at, status, last_updated, ra_status))

    assert _Run(state)[0] not in WRITE_ACTIONS
