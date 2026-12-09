"""Plan and apply the GitHub changes that bring RepoRemedy's issues in line with a report.

GitHub offers no atomic or conditional writes, so each change is guarded as described in
docs/design.md (Consistency).
"""

import enum
import typing as t

import pydantic as pyd

from RepoRemedy.compliance import LABEL, ComplianceItem, RRCompliance
from RepoRemedy.drafts import DraftComment, DraftIssue
from RepoRemedy.github.issues import GitHubIssue, IssueState, NewComment
from RepoRemedy.state import RRAction, StateManager

if t.TYPE_CHECKING:
    from collections.abc import Collection, Iterator

    from RepoRemedy.github.issues import GitHubIssues
    from RepoRemedy.report import RequirementResult


WRITE_ACTIONS = (RRAction.Create, RRAction.UpdateWithComment, RRAction.Reopen, RRAction.Close)

CONSISTENCY_WARNING = (
    "GitHub cannot apply these changes atomically. Issues edited while RepoRemedy runs are skipped, and "
    "runs on the same repository must not overlap, or they may create duplicate issues. Re-run with the "
    "same report to finish any skipped or failed changes."
)


# ----------------------------------------------------------------------
class Outcome(enum.StrEnum):
    """Result of applying a planned action."""

    Applied = "applied"
    Declined = "declined"
    Skipped = "skipped"
    Failed = "failed"


# ----------------------------------------------------------------------
class PlannedAction(pyd.BaseModel):
    """Action the state table selects for an item."""

    item: ComplianceItem
    action: RRAction
    note: str | None = None


# ----------------------------------------------------------------------
class ActionResult(pyd.BaseModel):
    """Outcome of a planned write; number is the issue written, including a created one."""

    planned: PlannedAction
    outcome: Outcome
    number: int | None = None
    message: str | None = None


# ----------------------------------------------------------------------
class Remediation:
    """Plans actions from the state table and applies those the user approves."""

    # ----------------------------------------------------------------------
    def __init__(self, compliance: RRCompliance, issues: GitHubIssues) -> None:
        self.compliance = compliance
        self.issues = issues

    # ----------------------------------------------------------------------
    def Plan(self) -> list[PlannedAction]:
        """Return the action for each item; reads the comments of issues that would be written."""

        plan: list[PlannedAction] = []

        for item in self.compliance.GetItems():
            action = _STATE_MANAGER.QueryComplianceAction(item.state)
            note = None

            if action in WRITE_ACTIONS and item.issue is not None and self._IsHandled(item, item.issue):
                action, note = RRAction.NoAction, "RepoRemedy already acted on this report."
            elif action == RRAction.Invalid:
                note = "The issue and report timestamps are identical; review the issue manually."

            plan.append(PlannedAction(item=item, action=action, note=note))

        return plan

    # ----------------------------------------------------------------------
    def Apply(self, plan: list[PlannedAction], approved: Collection[RRAction]) -> Iterator[ActionResult]:
        """Apply the plan's approved writes, yielding a result for each planned write."""

        # Yielding reports each write as it happens, so a later failure can't hide the earlier ones.
        existing_ids: set[str] | None = None

        for planned in plan:
            if planned.action not in WRITE_ACTIONS:
                continue

            issue = planned.item.issue

            if planned.action not in approved:
                yield ActionResult(
                    planned=planned,
                    outcome=Outcome.Declined,
                    number=None if issue is None else issue.number,
                )
                continue

            if issue is not None:
                yield self._Change(planned, issue)
            # Only a failure without an issue is created, and every failure has a result.
            elif planned.item.result is not None:
                if existing_ids is None:
                    # Only creating needs the label, which a triage PAT cannot add.
                    self.issues.EnsureLabel(LABEL)

                    # Consistency (b): listing again just before creating narrows the window for duplicates.
                    existing_ids = {
                        listed.rr_metadata.failure_id
                        for listed in self.issues.ListIssues(IssueState.All, LABEL)
                        if listed.rr_metadata is not None
                    }

                yield self._Create(planned, planned.item.result, existing_ids)

    # ----------------------------------------------------------------------
    def _IsHandled(self, item: ComplianceItem, issue: GitHubIssue) -> bool:
        # Consistency (c): the auditor's clock may run ahead of GitHub's, making RepoRemedy's own writes
        # look older than the report. Other users' comments are ignored, so they cannot suppress actions.
        all_metadata = [
            issue.rr_metadata,
            *(
                comment.rr_metadata
                for comment in self.issues.ListComments(issue.number)
                if comment.has_repository_access
            ),
        ]

        return any(
            metadata is not None
            and metadata.failure_id == item.failure_id
            and metadata.reported_at >= self.compliance.report.created
            for metadata in all_metadata
        )

    # ----------------------------------------------------------------------
    def _Create(
        self, planned: PlannedAction, result: RequirementResult, existing_ids: set[str]
    ) -> ActionResult:
        if planned.item.failure_id in existing_ids:
            return ActionResult(
                planned=planned,
                outcome=Outcome.Skipped,
                message="An issue for this requirement was created since planning.",
            )

        created = self.issues.CreateIssue(
            DraftIssue(self.compliance.report, self.compliance.repository, result),
        )

        if created.value is None:
            return ActionResult(planned=planned, outcome=Outcome.Failed, message=created.error)

        return ActionResult(planned=planned, outcome=Outcome.Applied, number=created.value.number)

    # ----------------------------------------------------------------------
    def _Change(self, planned: PlannedAction, issue: GitHubIssue) -> ActionResult:
        # Consistency (a): the user may have taken minutes to confirm, and the issue may have changed.
        current = self.issues.GetIssue(issue.number)

        if current is None or (current.state, current.updated_at) != (issue.state, issue.updated_at):
            return ActionResult(
                planned=planned,
                outcome=Outcome.Skipped,
                number=issue.number,
                message="The issue was deleted or changed since planning; re-run to plan it again.",
            )

        # Consistency (d): state first, as a comment advances updated_at and would hide a failed state
        # change from the next run.
        if planned.action == RRAction.Reopen:
            result = self.issues.ReopenIssue(issue.number)
        elif planned.action == RRAction.Close:
            result = self.issues.CloseIssue(issue.number)
        else:
            result = None

        if result is not None and result.error:
            return ActionResult(
                planned=planned, outcome=Outcome.Failed, number=issue.number, message=result.error
            )

        comment = self.issues.AddComment(
            NewComment(
                number=issue.number,
                body=DraftComment(self.compliance.report, planned.item, planned.action),
            ),
        )

        if comment.error:
            message = (
                comment.error
                if result is None
                else f"The state changed, but commenting failed: {comment.error}"
            )
            return ActionResult(planned=planned, outcome=Outcome.Failed, number=issue.number, message=message)

        return ActionResult(planned=planned, outcome=Outcome.Applied, number=issue.number)


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
_STATE_MANAGER = StateManager()
