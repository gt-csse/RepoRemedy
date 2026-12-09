"""Convert a RepoAuditorWeb report and RepoRemedy-created GitHub issues into objects representing the current compliance state."""

import pydantic as pyd

from RepoRemedy.github.issues import GitHubIssue, IssueState
from RepoRemedy.report import Report, RepositoryReport, RequirementResult, ResultStatus
from RepoRemedy.state import ComplianceState, GHIssue, GHIssueState, RARequirement, RARequirementState


LABEL = "reporemedy"


# ----------------------------------------------------------------------
class ReportError(Exception):
    """Raised when a report cannot be remediated."""


# ----------------------------------------------------------------------
class ComplianceItem(pyd.BaseModel):
    """A requirement paired with its RepoRemedy issue."""

    failure_id: str
    # None when the issue's requirement is missing from the report.
    result: RequirementResult | None
    issue: GitHubIssue | None
    state: ComplianceState


# ----------------------------------------------------------------------
class RRCompliance:
    """Compliance state of each failed requirement, and of each requirement with a RepoRemedy issue."""

    # ----------------------------------------------------------------------
    def __init__(self, report: Report, issues: list[GitHubIssue], *, include_warnings: bool = False) -> None:
        repository = GetRepository(report)

        self.report = report
        self.repository = repository
        self.include_warnings = include_warnings
        self.warnings: list[str] = []

        matched = self._MatchIssues(issues)
        reported_items = [
            self._CreateItem(result.failure_id, result, matched.pop(result.failure_id, None))
            for result in repository.results or []
        ]

        # The pops above leave only issues whose requirement is not in the report,
        #  e.g. renamed or from a module that was not run.
        unreported_items = [
            self._CreateItem(failure_id, None, issue) for failure_id, issue in matched.items()
        ]

        self._items = [item for item in (*reported_items, *unreported_items) if item is not None]

    # ----------------------------------------------------------------------
    def GetItems(self) -> list[ComplianceItem]:
        """Return the items in report order, followed by issues whose requirement is not in the report."""

        return self._items

    # ----------------------------------------------------------------------
    def _MatchIssues(self, issues: list[GitHubIssue]) -> dict[str, GitHubIssue]:
        matched: dict[str, GitHubIssue] = {}

        for issue in sorted(issues, key=lambda issue: issue.updated_at):
            metadata = issue.rr_metadata

            if metadata is None:
                self.warnings.append(
                    f"Issue #{issue.number} has no valid RepoRemedy metadata and is ignored.",
                )
                continue

            previous = matched.get(metadata.failure_id)

            if previous is not None:
                self.warnings.append(
                    f"Issues #{previous.number} and #{issue.number} are both for '{metadata.failure_id}'; "
                    f"#{previous.number}, the less recently updated, is ignored.",
                )

            matched[metadata.failure_id] = issue

        return matched

    # ----------------------------------------------------------------------
    def _CreateItem(
        self,
        failure_id: str,
        result: RequirementResult | None,
        issue: GitHubIssue | None,
    ) -> ComplianceItem | None:
        status = self._ToRARequirement(result)

        # Without an issue, only a failure needs action.
        if issue is None and status != RARequirement.Fail:
            return None

        return ComplianceItem(
            failure_id=failure_id,
            result=result,
            issue=issue,
            state=ComplianceState(
                ra_requirement=RARequirementState(reported_at=self.report.created, status=status),
                rr_issue=None
                if issue is None
                else GHIssueState(
                    status=GHIssue.Open if issue.state == IssueState.Open else GHIssue.Closed,
                    last_updated=issue.updated_at,
                ),
            ),
        )

    # ----------------------------------------------------------------------
    def _ToRARequirement(self, result: RequirementResult | None) -> RARequirement:
        if result is None:
            return RARequirement.Unknown

        if result.result == ResultStatus.Error or (
            result.result == ResultStatus.Warning and self.include_warnings
        ):
            return RARequirement.Fail

        if result.result in (ResultStatus.Success, ResultStatus.DoesNotApply):
            return RARequirement.Pass

        # Most warnings mean the requirement could not be checked, so they must never close an issue.
        return RARequirement.Unknown


# ----------------------------------------------------------------------
def GetRepository(report: Report) -> RepositoryReport:
    """Return the report's repository; raise ReportError unless it can be remediated."""

    if report.error:
        msg = f"The report is incomplete: {report.error}"
        raise ReportError(msg)

    if len(report.repositories) != 1:
        msg = f"The report must contain exactly one repository; it contains {len(report.repositories)}."
        raise ReportError(msg)

    [repository] = report.repositories

    if repository.error or repository.results is None:
        msg = f"The report could not evaluate '{repository.common_arguments.url}': {repository.error}"
        raise ReportError(msg)

    return repository
