"""Select RepoRemedy's action from a requirement's status and the state of its issue."""

import datetime
import enum
import typing as t

import pydantic as pyd


# ----------------------------------------------------------------------
class RRAction(enum.StrEnum):
    """Possible actions done by RepoRemedy to satisfy compliance."""

    Create = "Create"
    Reopen = "Reopen"
    Close = "Close"
    UpdateWithComment = "Update with Comment"
    Invalid = "Invalid"
    NoAction = "NoAction"


# ----------------------------------------------------------------------
class Ordering(enum.StrEnum):
    """Indicate the recency of a GH Issue, whether it is earlier or later than the reported Failure."""

    IssueEarlier = "Issue<Report"
    IssueLater = "Issue>Report"
    IssueEqual = "Issue=Report"
    NA = "NA"

    # ----------------------------------------------------------------------
    @classmethod
    def FromTimeStamp(cls, issue_ts: datetime.datetime, report_ts: datetime.datetime) -> Ordering:
        """Generate an Order based on issue and report timestamps."""
        if issue_ts < report_ts:
            return cls.IssueEarlier
        if issue_ts > report_ts:
            return cls.IssueLater
        return cls.IssueEqual


# ----------------------------------------------------------------------
class GHIssue(enum.StrEnum):
    """Status of a RR-generated Issue in Github."""

    Open = "Open"
    Closed = "Closed"
    NA = "NA"


# ----------------------------------------------------------------------
class RARequirement(enum.StrEnum):
    """Status of a requirement as evaluated by the compliance report."""

    # Compliance requirement was checked and it failed
    #  (error, or warning with --include-warnings).
    Fail = enum.auto()
    #
    # Compliance requirement was checked and it passed (success or does_not_apply).
    Pass = enum.auto()
    #
    # Compliance requirement was not evaluated (skipped, an excluded warning, or
    # missing from the report), so nothing is known about it and its issue must
    # be left alone.
    Unknown = enum.auto()


# ----------------------------------------------------------------------
class RARequirementState(pyd.BaseModel):
    """Represents a requirement's evaluation in the RepoAuditorWeb report."""

    reported_at: datetime.datetime
    status: RARequirement = RARequirement.Fail


# ----------------------------------------------------------------------
class GHIssueState(pyd.BaseModel):
    """Represents a RR-created GitHub issue."""

    status: GHIssue
    last_updated: datetime.datetime


# ----------------------------------------------------------------------
class ComplianceState(pyd.BaseModel):
    """Minimum information needed to choose an idempotent action (see docs/design.md, Compliance State)."""

    # A requirement missing from the report is Unknown, so a requirement state always exists.
    ra_requirement: RARequirementState
    rr_issue: GHIssueState | None


# ----------------------------------------------------------------------
class StateManager:
    """Selects the action for a compliance state from the state table in docs/design.md."""

    # Combinations missing from the table, such as an issue without an ordering, need no action.
    state_table: t.ClassVar[dict[tuple[RARequirement, GHIssue, Ordering], RRAction]] = {
        # Cases when a requirement fails
        (RARequirement.Fail, GHIssue.NA, Ordering.NA): RRAction.Create,
        (RARequirement.Fail, GHIssue.Open, Ordering.IssueLater): RRAction.NoAction,
        (RARequirement.Fail, GHIssue.Open, Ordering.IssueEqual): RRAction.NoAction,
        (RARequirement.Fail, GHIssue.Open, Ordering.IssueEarlier): RRAction.UpdateWithComment,
        # A maintainer closing an issue whose requirement still fails bumps the issue's timestamp,
        # so that run respects the close (IssueLater). The next report is newer than the close
        # (IssueEarlier), so RR reopens the issue, overriding the maintainer.
        # IssueEqual is practically unreachable: report and issue timestamps come from different
        # clocks at one-second precision.
        (RARequirement.Fail, GHIssue.Closed, Ordering.IssueLater): RRAction.NoAction,
        (RARequirement.Fail, GHIssue.Closed, Ordering.IssueEqual): RRAction.Invalid,
        (RARequirement.Fail, GHIssue.Closed, Ordering.IssueEarlier): RRAction.Reopen,
        # Cases when a requirement passes
        (RARequirement.Pass, GHIssue.NA, Ordering.NA): RRAction.Invalid,
        (RARequirement.Pass, GHIssue.Open, Ordering.IssueLater): RRAction.NoAction,
        (RARequirement.Pass, GHIssue.Open, Ordering.IssueEqual): RRAction.Close,
        (RARequirement.Pass, GHIssue.Open, Ordering.IssueEarlier): RRAction.Close,
        (RARequirement.Pass, GHIssue.Closed, Ordering.IssueLater): RRAction.NoAction,
        (RARequirement.Pass, GHIssue.Closed, Ordering.IssueEqual): RRAction.NoAction,
        (RARequirement.Pass, GHIssue.Closed, Ordering.IssueEarlier): RRAction.NoAction,
        # Cases when a requirement was not evaluated (skipped, excluded warning, or missing)
        (RARequirement.Unknown, GHIssue.NA, Ordering.NA): RRAction.NoAction,
        (RARequirement.Unknown, GHIssue.Open, Ordering.IssueLater): RRAction.NoAction,
        (RARequirement.Unknown, GHIssue.Open, Ordering.IssueEqual): RRAction.NoAction,
        (RARequirement.Unknown, GHIssue.Open, Ordering.IssueEarlier): RRAction.NoAction,
        (RARequirement.Unknown, GHIssue.Closed, Ordering.IssueLater): RRAction.NoAction,
        (RARequirement.Unknown, GHIssue.Closed, Ordering.IssueEqual): RRAction.NoAction,
        (RARequirement.Unknown, GHIssue.Closed, Ordering.IssueEarlier): RRAction.NoAction,
    }

    # ----------------------------------------------------------------------
    def QueryAction(self, ra_requirement: RARequirement, gh_issue: GHIssue, ordering: Ordering) -> RRAction:
        """Return the action for a requirement status, issue status, and ordering."""

        return self.state_table.get((ra_requirement, gh_issue, ordering), RRAction.NoAction)

    # ----------------------------------------------------------------------
    def QueryComplianceAction(self, compliance_state: ComplianceState) -> RRAction:
        """Return the action for a compliance state."""

        requirement = compliance_state.ra_requirement
        issue = compliance_state.rr_issue

        if issue is None:
            return self.QueryAction(requirement.status, GHIssue.NA, Ordering.NA)

        return self.QueryAction(
            requirement.status,
            issue.status,
            Ordering.FromTimeStamp(issue_ts=issue.last_updated, report_ts=requirement.reported_at),
        )
