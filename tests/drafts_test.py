# noqa: CPY001

import textwrap

from RepoRemedy.compliance import LABEL
from RepoRemedy.drafts import DraftIssue
from RepoRemedy.github.issues import NewIssue
from RepoRemedy.report import Report, RequirementResult
from github_json import REPORT_PATH


REPORT = Report.FromFile(REPORT_PATH)
[REPOSITORY] = REPORT.repositories


# ----------------------------------------------------------------------
def test_DraftIssue():
    assert REPOSITORY.results is not None
    assert DraftIssue(REPORT, REPOSITORY, REPOSITORY.results[0]) == NewIssue(
        title="[RepoRemedy] GitHub: License",
        body=textwrap.dedent(
            """\
            Validates the repository's license.

            - Requirement: `GitHub/License`

            ## Context

            No license value was set.

            ## Resolution

            Add a `LICENSE` file.

            ## Rationale

            Without a license, all rights are reserved.

            _Created by RepoRemedy from the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC._

            <!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-02T10:00:00Z"} -->""",
        ),
        labels=[LABEL],
    )


# ----------------------------------------------------------------------
def test_DraftIssueNotesBranchAndOmitsEmptySections():
    repository = REPOSITORY.model_copy(
        update={"common_arguments": REPOSITORY.common_arguments.model_copy(update={"branch": "dev"})},
    )
    result = RequirementResult.model_validate(
        {
            "module": "GitHub",
            "requirement": "License",
            "description": "Validates the license.",
            "result": "error",
            "context": "Ask @octocat or mail a@b.com.",
            "resolution": None,
            "rationale": None,
        },
    )

    assert DraftIssue(REPORT, repository, result).body == textwrap.dedent(
        """\
        Validates the license.

        - Requirement: `GitHub/License`
        - Branch: `dev`

        ## Context

        Ask @\u200boctocat or mail a@b.com.

        _Created by RepoRemedy from the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC._

        <!-- reporemedy: {"failure_id":"GitHub/License","reported_at":"2026-01-02T10:00:00Z"} -->""",
    )
