"""Draft Github issues and comments that RepoRemedy uses to create the Audit report related failures."""

import re
import typing as t

from RepoRemedy.compliance import LABEL
from RepoRemedy.github.issues import NewIssue, RRMetadata
from RepoRemedy.state import RRAction

if t.TYPE_CHECKING:
    from RepoRemedy.compliance import ComplianceItem
    from RepoRemedy.report import Report, RepositoryReport, RequirementResult


TITLE_PREFIX = "[RepoRemedy]"


# ----------------------------------------------------------------------
def ReportReference(report: Report) -> str:
    """Return the name of the report used in generated text."""

    return f"the RepoAuditorWeb report of {report.created:%Y-%m-%d %H:%M:%S} UTC"


# ----------------------------------------------------------------------
def DraftIssue(report: Report, repository: RepositoryReport, result: RequirementResult) -> NewIssue:
    """Return the issue for a failed requirement."""

    details = [f"- Requirement: `{result.failure_id}`"]

    if repository.common_arguments.branch:
        details.append(f"- Branch: `{repository.common_arguments.branch}`")

    sections = [
        result.description,
        "\n".join(details),
        *_Section("Context", result.context),
        *_Section("Resolution", result.resolution),
        *_Section("Rationale", result.rationale),
        f"_Created by RepoRemedy from {ReportReference(report)}._",
    ]

    return NewIssue(
        title=f"{TITLE_PREFIX} {result.module}: {result.requirement}",
        body=_Body(report, result.failure_id, sections),
        labels=[LABEL],
    )


# ----------------------------------------------------------------------
def DraftComment(report: Report, item: ComplianceItem, action: RRAction) -> str:
    """Return the comment explaining an Update, Open, or Close of the item's issue."""

    reference = ReportReference(report)
    sections = [
        {
            RRAction.UpdateWithComment: f"Still failing in {reference}.",
            RRAction.Reopen: f"Reopened by RepoRemedy: failing again in {reference}.",
            RRAction.Close: f"Closed by RepoRemedy: passing in {reference}.",
        }[action],
    ]

    # A passing requirement's context describes the pass, which the issue's readers don't need.
    if action != RRAction.Close and item.result is not None:
        sections += _Section("Context", item.result.context)

    return _Body(report, item.failure_id, sections)


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# A zero-width space keeps '@name' readable but inert.
_MENTION_REGEX = re.compile(r"(?<!\w)@(?=\w)")


# ----------------------------------------------------------------------
def _Section(heading: str, content: str | None) -> list[str]:
    return [f"## {heading}\n\n{content.strip()}"] if content else []


# ----------------------------------------------------------------------
def _Body(report: Report, failure_id: str, sections: list[str]) -> str:
    # Report text must never notify GitHub users.
    text = _MENTION_REGEX.sub("@\u200b", "\n\n".join(sections))

    return RRMetadata(failure_id=failure_id, reported_at=report.created).ApplyTo(text)
