# noqa: CPY001

import functools
import io
import json
import re
import textwrap

from pathlib import Path

import pytest

from dbrownell_Common.Streams.DoneManager import DoneManager
from typer.testing import CliRunner

from RepoRemedy import __version__
from RepoRemedy.__main__ import PAT_ENVIRONMENT_VARIABLE, app
from RepoRemedy.github.issues import RRMetadata
from github_json import REPORT_PATH, CommentJson, IssueJson, ReportJson


REPO_URL = "https://github.com/example-org/example-repo"
API_URL = "https://api.github.com/repos/example-org/example-repo"
ISSUES_URL = f"{API_URL}/issues"
ENTERPRISE_REPO_URL = "https://ghe.example.com/example-org/example-repo"
PLAN = textwrap.dedent(
    """\
    Plan for 'https://github.com/example-org/example-repo' from the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC:
      Create (2):
        GitHub/License
        JOSS/License
      Close (1):
        #2 GitHub/Description
    """,
)
CONSISTENCY_WARNING = (
    "WARNING: GitHub cannot apply these changes atomically. Issues edited while RepoRemedy runs are skipped, "
    "and runs on the same repository must not overlap, or they may create duplicate issues. Re-run with the "
    "same report to finish any skipped or failed changes.\n"
)


# ----------------------------------------------------------------------
@pytest.fixture
def output(monkeypatch) -> io.StringIO:
    # DoneManager binds sys.stdout as a default argument at import time, bypassing CliRunner's capture.
    sink = io.StringIO()
    monkeypatch.setattr(
        DoneManager, "CreateCommandLine", functools.partial(DoneManager.CreateCommandLine, stream=sink)
    )
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setenv(PAT_ENVIRONMENT_VARIABLE, "token")

    return sink


# ----------------------------------------------------------------------
def _Invoke(*args: str, report_path: Path = REPORT_PATH, user_input: str | None = None):
    return CliRunner().invoke(app, [str(report_path), *args], input=user_input)


# ----------------------------------------------------------------------
def _Output(sink: io.StringIO) -> str:
    # Elapsed time varies per run.
    return re.sub(r"\((-?\d+), [\d:.]+\)", r"(\1, <time>)", sink.getvalue())


# ----------------------------------------------------------------------
def _MockRepository(mocked_responses, *issues_json: dict[str, object], role: str = "triage") -> None:
    mocked_responses.get(API_URL, json={"has_issues": True, "permissions": {role: True}})
    mocked_responses.get(ISSUES_URL, json=list(issues_json))


# ----------------------------------------------------------------------
def _MockPlan(mocked_responses) -> None:
    # Creates both failures in the report and closes the passing GitHub/Description.
    _MockRepository(mocked_responses, IssueJson(2, "GitHub/Description"))
    mocked_responses.get(f"{ISSUES_URL}/2/comments", json=[])


# ----------------------------------------------------------------------
def _WriteReport(tmp_path: Path, report_json: dict[str, object]) -> Path:
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report_json), encoding="utf-8")

    return report_path


# ----------------------------------------------------------------------
def _WriteReportUrl(tmp_path: Path, url: str) -> Path:
    report_json = ReportJson()
    report_json["repositories"][0]["common_arguments"]["url"] = url

    return _WriteReport(tmp_path, report_json)


# ----------------------------------------------------------------------
def test_Version():
    result = CliRunner().invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output == f"RepoRemedy v{__version__}\n"


# ----------------------------------------------------------------------
def test_DryRun(output, mocked_responses):
    _MockPlan(mocked_responses)
    mocked_responses.calls.reset()

    assert _Invoke().exit_code == 0
    assert _Output(output) == (
        PLAN
        + textwrap.dedent(
            """\
            This was a dry run; use --apply to make these changes.

            Results: DONE! (0, <time>)

            """,
        )
    )
    assert {call.request.method for call in mocked_responses.calls} == {"GET"}


# ----------------------------------------------------------------------
def test_DryRunVerboseWithWarnings(output, mocked_responses):
    without_metadata = {**IssueJson(4, "GitHub/Topics"), "body": "Metadata removed by an edit."}
    _MockRepository(
        mocked_responses,
        IssueJson(1, "GitHub/License"),
        IssueJson(3, "GitHub/Wiki"),
        without_metadata,
    )
    handled = RRMetadata.model_validate(
        {"failure_id": "GitHub/License", "reported_at": "2026-01-02T10:00:00Z"}
    )
    mocked_responses.get(
        f"{ISSUES_URL}/1/comments",
        json=[CommentJson(handled.ApplyTo("Comment"))],
    )

    assert _Invoke("--verbose").exit_code == 0
    assert _Output(output) == textwrap.dedent(
        """\
        WARNING: Issue #4 has no valid RepoRemedy metadata and is ignored.
        Plan for 'https://github.com/example-org/example-repo' from the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC:
          Create (1):
            JOSS/License
        VERBOSE:   NoAction (2):
        VERBOSE:     #1 GitHub/License: RepoRemedy already acted on this report.
        VERBOSE:     #3 GitHub/Wiki (not evaluated)
        This was a dry run; use --apply to make these changes.

        Results: DONE! (0, <time>)

        """,
    )


# ----------------------------------------------------------------------
def test_NoChanges(output, mocked_responses):
    updated_at = "2026-01-03T10:00:00Z"
    _MockRepository(
        mocked_responses,
        IssueJson(1, "GitHub/License", updated_at=updated_at),
        IssueJson(2, "JOSS/License", updated_at=updated_at),
    )

    assert _Invoke("--apply").exit_code == 0
    assert _Output(output) == textwrap.dedent(
        """\
        Plan for 'https://github.com/example-org/example-repo' from the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC:
        No changes are needed.

        Results: DONE! (0, <time>)

        """,
    )


# ----------------------------------------------------------------------
def test_ApplyWithPrompts(output, mocked_responses):
    _MockPlan(mocked_responses)
    mocked_responses.get(f"{API_URL}/labels/reporemedy", json={"name": "reporemedy"})
    mocked_responses.post(ISSUES_URL, json=IssueJson(9, "GitHub/License"))

    result = _Invoke("--apply", user_input="y\nn\n")

    assert result.exit_code == 0
    assert result.output == "Create 2 issue(s)? [y/N]: y\nClose 1 issue(s)? [y/N]: n\n"
    assert _Output(output) == (
        PLAN
        + CONSISTENCY_WARNING
        + textwrap.dedent(
            """\
            applied: Create #9 GitHub/License
            applied: Create #9 JOSS/License
            declined: Close #2 GitHub/Description

            Results: DONE! (0, <time>)

            """,
        )
    )


# ----------------------------------------------------------------------
def test_ApplyWithYes(output, mocked_responses):
    _MockRepository(mocked_responses, IssueJson(2, "GitHub/Description"), IssueJson(1, "GitHub/License"))
    mocked_responses.get(f"{ISSUES_URL}/1/comments", json=[])
    mocked_responses.get(f"{ISSUES_URL}/2/comments", json=[])
    mocked_responses.get(
        f"{ISSUES_URL}/1", json=IssueJson(1, "GitHub/License", updated_at="2026-01-03T10:00:00Z")
    )
    mocked_responses.get(f"{ISSUES_URL}/2", json=IssueJson(2, "GitHub/Description"))
    mocked_responses.patch(f"{ISSUES_URL}/2", json=IssueJson(2, "GitHub/Description"))
    mocked_responses.post(f"{ISSUES_URL}/2/comments", json=CommentJson(""))
    mocked_responses.post(ISSUES_URL, json=IssueJson(9, "JOSS/License"))
    mocked_responses.get(f"{API_URL}/labels/reporemedy", json={"name": "reporemedy"})

    result = _Invoke("--apply", "--yes")

    # A skipped change warns, so that automation can notice and re-run.
    assert result.exit_code == 1
    assert result.output == ""
    assert _Output(output).endswith(
        textwrap.dedent(
            """\
            WARNING: skipped: Update with Comment #1 GitHub/License (The issue was deleted or changed since planning; re-run to plan it again.)
            applied: Create #9 JOSS/License
            applied: Close #2 GitHub/Description

            Results: DONE! (1, <time>)

            """,
        ),
    )


# ----------------------------------------------------------------------
def test_ApplyFailure(output, mocked_responses):
    _MockPlan(mocked_responses)
    mocked_responses.get(f"{API_URL}/labels/reporemedy", json={"name": "reporemedy"})
    mocked_responses.post(ISSUES_URL, status=500)

    result = _Invoke("--apply", user_input="y\nn\n")

    assert result.exit_code == -1
    assert _Output(output).endswith(
        textwrap.dedent(
            f"""\
            ERROR: failed: Create GitHub/License (500 Server Error: Internal Server Error for url: {ISSUES_URL})
            ERROR: failed: Create JOSS/License (500 Server Error: Internal Server Error for url: {ISSUES_URL})
            declined: Close #2 GitHub/Description

            Results: DONE! (-1, <time>)

            """,
        ),
    )


# ----------------------------------------------------------------------
def test_ApplyCannotCreateLabel(output, mocked_responses):
    _MockPlan(mocked_responses)
    mocked_responses.get(f"{API_URL}/labels/reporemedy", status=404)
    mocked_responses.post(f"{API_URL}/labels", status=403)

    assert _Invoke("--apply", "--yes").exit_code == -1
    assert _Output(output).endswith(
        textwrap.dedent(
            f"""\
            ERROR: The label 'reporemedy' does not exist in '{REPO_URL}', and the provided PAT cannot create it (write access is required). Create it under Issues > Labels.

            Results: DONE! (-1, <time>)

            """,
        ),
    )


# ----------------------------------------------------------------------
@pytest.mark.parametrize("use_file", [True, False], ids=["File", "EnvironmentVariable"])
def test_PatIsStripped(output, mocked_responses, monkeypatch, tmp_path, use_file):
    args = []

    if use_file:
        monkeypatch.delenv(PAT_ENVIRONMENT_VARIABLE)
        pat_file = tmp_path / "pat.txt"
        pat_file.write_text(" stripped-token\n", encoding="utf-8")
        args = ["--pat", str(pat_file)]
    else:
        monkeypatch.setenv(PAT_ENVIRONMENT_VARIABLE, " stripped-token\n")

    _MockPlan(mocked_responses)

    assert _Invoke(*args).exit_code == 0
    assert {call.request.headers["Authorization"] for call in mocked_responses.calls} == {
        "Bearer stripped-token"
    }


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("setup", "args", "expected_error"),
    [
        (
            lambda monkeypatch, _: monkeypatch.delenv(PAT_ENVIRONMENT_VARIABLE),
            [],
            "A GitHub PAT is required; set REPO_REMEDY_GITHUB_PAT or use --pat.",
        ),
        (
            lambda monkeypatch, _: monkeypatch.setenv(PAT_ENVIRONMENT_VARIABLE, "first\nsecond"),
            [],
            "The GitHub PAT must not contain whitespace.",
        ),
        (
            lambda _, tmp_path: _WriteReport(tmp_path, ReportJson(error="Interrupted.")),
            [],
            "The report is incomplete: Interrupted.",
        ),
        (
            lambda _, tmp_path: _WriteReportUrl(tmp_path, "file:///work/example-repo"),
            [],
            "The report audited a local clone ('file:///work/example-repo'); specify its GitHub repository with --repo.",
        ),
        (
            None,
            ["--repo", "https://github.com/example-org/other-repo"],
            f"--repo 'https://github.com/example-org/other-repo' does not match the report's repository '{REPO_URL}'.",
        ),
        (
            lambda _, tmp_path: _WriteReportUrl(tmp_path, ENTERPRISE_REPO_URL),
            [],
            f"The report's repository '{ENTERPRISE_REPO_URL}' is not on github.com; confirm it with --repo.",
        ),
    ],
    ids=[
        "MissingPat",
        "PatWithWhitespace",
        "ReportError",
        "LocalCloneWithoutRepo",
        "RepoMismatch",
        "UnconfirmedHost",
    ],
)
def test_InvalidInputs(output, mocked_responses, monkeypatch, tmp_path, setup, args, expected_error):
    report_path = (setup(monkeypatch, tmp_path) if setup else None) or REPORT_PATH

    assert _Invoke(*args, report_path=report_path).exit_code == -1
    assert _Output(output) == f"ERROR: {expected_error}\n\nResults: DONE! (-1, <time>)\n\n"
    # Inputs are checked before contacting GitHub.
    assert len(mocked_responses.calls) == 0


# ----------------------------------------------------------------------
def test_InvalidReportSchema(output, tmp_path):
    report_path = _WriteReport(tmp_path, ReportJson(**{"$schema": "https://example.com/v4.json"}))

    assert _Invoke(report_path=report_path).exit_code == -1
    assert _Output(output).startswith(f"ERROR: '{report_path}' is not a valid RepoAuditorWeb v5 report:\n")


# ----------------------------------------------------------------------
def test_LocalCloneWithRepo(output, mocked_responses, tmp_path):
    report_path = _WriteReportUrl(tmp_path, "file:///work/example-repo")
    _MockPlan(mocked_responses)

    # Different case and a '.git' suffix still identify the same repository.
    assert _Invoke("--repo", REPO_URL, report_path=report_path).exit_code == 0
    assert _Invoke("--repo", f"{REPO_URL.upper()}.git").exit_code == 0


# ----------------------------------------------------------------------
def test_ConfirmedHost(output, mocked_responses, tmp_path):
    report_path = _WriteReportUrl(tmp_path, ENTERPRISE_REPO_URL)
    api_url = "https://ghe.example.com/api/v3/repos/example-org/example-repo"
    mocked_responses.get(api_url, json={"has_issues": True, "permissions": {"triage": True}})
    mocked_responses.get(f"{api_url}/issues", json=[])

    assert _Invoke("--repo", ENTERPRISE_REPO_URL, report_path=report_path).exit_code == 0


# ----------------------------------------------------------------------
def test_ApplyReadFailureKeepsResults(output, mocked_responses):
    _MockPlan(mocked_responses)
    mocked_responses.get(f"{API_URL}/labels/reporemedy", json={"name": "reporemedy"})
    mocked_responses.post(ISSUES_URL, json=IssueJson(9, "GitHub/License"))
    mocked_responses.get(f"{ISSUES_URL}/2", status=403)

    assert _Invoke("--apply", "--yes").exit_code == -1
    assert _Output(output).endswith(
        textwrap.dedent(
            f"""\
            applied: Create #9 GitHub/License
            applied: Create #9 JOSS/License
            ERROR: 403 Client Error: Forbidden for url: {ISSUES_URL}/2

            Results: DONE! (-1, <time>)

            """,
        ),
    )


# ----------------------------------------------------------------------
def test_InsufficientPermissions(output, mocked_responses):
    mocked_responses.get(API_URL, json={"has_issues": True, "permissions": {"pull": True}})

    assert _Invoke().exit_code == -1
    assert _Output(output) == (
        f"ERROR: The provided PAT requires triage access or higher to manage issues in '{REPO_URL}'.\n\n"
        "Results: DONE! (-1, <time>)\n\n"
    )
