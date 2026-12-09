"""Create and maintain GitHub issues for the failures in a RepoAuditorWeb report."""

import contextlib
import os

from collections import Counter
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import pydantic as pyd
import typer

from dbrownell_Common.Streams.DoneManager import DoneManager, Flags as DoneManagerFlags
from typer.core import TyperGroup

from RepoRemedy import __version__
from RepoRemedy.compliance import LABEL, GetRepository, ReportError, RRCompliance
from RepoRemedy.drafts import ReportReference
from RepoRemedy.github.issues import GitHubIssues, GitHubPermissionError, IssueState
from RepoRemedy.github.session import PUBLIC_GITHUB_HOSTS, GitHubSession
from RepoRemedy.remediation import CONSISTENCY_WARNING, WRITE_ACTIONS, Outcome, PlannedAction, Remediation
from RepoRemedy.report import Report
from RepoRemedy.state import RARequirement, RRAction


PAT_ENVIRONMENT_VARIABLE = "REPO_REMEDY_GITHUB_PAT"


# ----------------------------------------------------------------------
class NaturalOrderGrouper(TyperGroup):  # noqa: D101
    # ----------------------------------------------------------------------
    def list_commands(self, *args, **kwargs) -> list[str]:  # noqa: ARG002, D102
        return list(self.commands.keys())  # pragma: no cover


# ----------------------------------------------------------------------
app = typer.Typer(
    cls=NaturalOrderGrouper,
    help=__doc__,
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
    pretty_exceptions_enable=False,
)


# ----------------------------------------------------------------------
def _OnVersion(value: bool) -> None:  # noqa: FBT001
    if value:
        typer.echo(f"RepoRemedy v{__version__}")
        raise typer.Exit()


# ----------------------------------------------------------------------
@app.command("EntryPoint", no_args_is_help=True)
def EntryPoint(
    report_path: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, help="RepoAuditorWeb JSON report (schema v5)."),
    ],
    repo: Annotated[
        str | None,
        typer.Option(
            "--repo",
            help="GitHub repository to manage; required when the report audited a local clone.",
        ),
    ] = None,
    pat_file: Annotated[
        Path | None,
        typer.Option(
            "--pat",
            exists=True,
            dir_okay=False,
            help=f"File containing the GitHub PAT; defaults to the {PAT_ENVIRONMENT_VARIABLE} environment variable.",
        ),
    ] = None,
    include_warnings: Annotated[  # noqa: FBT002
        bool,
        typer.Option("--include-warnings", help="Treat warnings as failures."),
    ] = False,
    apply: Annotated[  # noqa: FBT002
        bool,
        typer.Option("--apply", help="Make the planned changes; without it, only the plan is shown."),
    ] = False,
    yes: Annotated[  # noqa: FBT002
        bool,
        typer.Option("--yes", help="Approve every change without prompting, e.g. in CI."),
    ] = False,
    version: Annotated[  # noqa: ARG001, FBT002
        bool,
        typer.Option(
            "--version",
            callback=_OnVersion,
            is_eager=True,
        ),
    ] = False,
    verbose: Annotated[  # noqa: FBT002
        bool,
        typer.Option("--verbose", help="Write verbose information to the terminal."),
    ] = False,
    debug: Annotated[  # noqa: FBT002
        bool,
        typer.Option("--debug", help="Write debug information to the terminal."),
    ] = False,
) -> None:
    """Create and maintain GitHub issues for the failures in a RepoAuditorWeb report."""

    with (
        DoneManager.CreateCommandLine(
            flags=DoneManagerFlags.Create(verbose=verbose, debug=debug),
        ) as dm,
        contextlib.ExitStack() as exit_stack,
    ):
        try:
            remediation = _CreateRemediation(
                exit_stack, report_path, repo, pat_file, include_warnings=include_warnings
            )

            for warning in remediation.compliance.warnings:
                dm.WriteWarning(warning, update_result=False)

            plan = remediation.Plan()
            _WritePlan(dm, remediation, plan)

            counts = Counter(planned.action for planned in plan if planned.action in WRITE_ACTIONS)

            if not counts:
                dm.WriteLine("No changes are needed.")
                return

            if not apply:
                dm.WriteLine("This was a dry run; use --apply to make these changes.")
                return

            dm.WriteWarning(CONSISTENCY_WARNING, update_result=False)

            approved = [
                action
                for action in WRITE_ACTIONS
                if counts[action]
                and (
                    yes
                    or typer.confirm(
                        f"{_ACTION_PROMPTS.get(action, action)} {counts[action]} issue(s)?", default=False
                    )
                )
            ]

            for result in remediation.Apply(plan, approved):
                text = f"{result.outcome}: {result.planned.action} {_Describe(result.planned, result.number)}"

                if result.message:
                    text += f" ({result.message})"

                if result.outcome == Outcome.Failed:
                    dm.WriteError(text)
                elif result.outcome == Outcome.Skipped:
                    dm.WriteWarning(text)
                else:
                    dm.WriteLine(text)

        # OSError includes requests' errors.
        except (ReportError, GitHubPermissionError, OSError) as ex:
            dm.WriteError(str(ex))


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# Other actions read as verbs in a prompt as they are.
_ACTION_PROMPTS = {RRAction.UpdateWithComment: "Comment on"}


# ----------------------------------------------------------------------
def _CreateRemediation(
    exit_stack: contextlib.ExitStack,
    report_path: Path,
    repo: str | None,
    pat_file: Path | None,
    *,
    include_warnings: bool,
) -> Remediation:
    # The report and PAT are checked before contacting GitHub.
    try:
        report = Report.FromFile(report_path)
    except pyd.ValidationError as ex:
        msg = f"'{report_path}' is not a valid RepoAuditorWeb v5 report:\n{ex}"
        raise ReportError(msg) from ex

    github_url = _GetGitHubUrl(GetRepository(report).common_arguments.url, repo)
    github_pat = (
        pat_file.read_text(encoding="utf-8") if pat_file else os.environ.get(PAT_ENVIRONMENT_VARIABLE, "")
    ).strip()

    if not github_pat:
        msg = f"A GitHub PAT is required; set {PAT_ENVIRONMENT_VARIABLE} or use --pat."
        raise GitHubPermissionError(msg)

    # requests would reject the Authorization header with an error that includes the PAT.
    if any(char.isspace() for char in github_pat):
        msg = "The GitHub PAT must not contain whitespace."
        raise GitHubPermissionError(msg)

    issues = GitHubIssues(exit_stack.enter_context(GitHubSession(github_url, github_pat)))
    issues.VerifyPermissions()

    compliance = RRCompliance(
        report,
        issues.ListIssues(IssueState.All, LABEL),
        include_warnings=include_warnings,
    )

    return Remediation(compliance, issues)


# ----------------------------------------------------------------------
def _GetGitHubUrl(report_url: str, repo: str | None) -> str:
    if report_url.startswith("file://"):
        if repo is None:
            msg = f"The report audited a local clone ('{report_url}'); specify its GitHub repository with --repo."
            raise ReportError(msg)

        return repo

    if repo is None:
        # The PAT is sent to this host, so a report must not be able to name one the user didn't.
        if urlparse(report_url).netloc.lower() not in PUBLIC_GITHUB_HOSTS:
            msg = f"The report's repository '{report_url}' is not on github.com; confirm it with --repo."
            raise ReportError(msg)
    elif _NormalizeUrl(report_url) != _NormalizeUrl(repo):
        msg = f"--repo '{repo}' does not match the report's repository '{report_url}'."
        raise ReportError(msg)

    return report_url


# ----------------------------------------------------------------------
def _NormalizeUrl(url: str) -> str:
    return url.lower().rstrip("/").removesuffix(".git")


# ----------------------------------------------------------------------
def _WritePlan(dm: DoneManager, remediation: Remediation, plan: list[PlannedAction]) -> None:
    dm.WriteLine(
        f"Plan for '{remediation.issues.session.github_url}' from {ReportReference(remediation.compliance.report)}:"
    )

    for action in RRAction:
        planned_items = [planned for planned in plan if planned.action == action]

        if not planned_items:
            continue

        # Unchanged issues are only of interest when investigating.
        write = dm.WriteVerbose if action == RRAction.NoAction else dm.WriteLine
        write(f"  {action} ({len(planned_items)}):")

        for planned in planned_items:
            text = _Describe(planned, planned.item.issue.number if planned.item.issue else None)

            if (
                planned.item.state.ra_requirement
                and planned.item.state.ra_requirement.status == RARequirement.Unknown
            ):
                text += " (not evaluated)"

            if planned.note:
                text += f": {planned.note}"

            write(f"    {text}")


# ----------------------------------------------------------------------
def _Describe(planned: PlannedAction, number: int | None) -> str:
    return planned.item.failure_id if number is None else f"#{number} {planned.item.failure_id}"


# ----------------------------------------------------------------------
if __name__ == "__main__":
    app()  # pragma: no cover
