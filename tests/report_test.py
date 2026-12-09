# noqa: CPY001

import datetime

import pydantic as pyd
import pytest

from RepoRemedy.report import SCHEMA_URL, CommonArguments, Report, RequirementResult, ResultStatus
from github_json import REPORT_PATH, ReportJson


# ----------------------------------------------------------------------
def test_FromFile():
    report = Report.FromFile(REPORT_PATH)

    assert report.schema_url == SCHEMA_URL
    assert report.created == datetime.datetime(2026, 1, 2, 10, 0, 0, tzinfo=datetime.UTC)
    assert report.error is None

    [repository] = report.repositories
    assert repository.common_arguments == CommonArguments(
        url="https://github.com/example-org/example-repo", branch=None
    )
    assert repository.error is None
    assert repository.results is not None
    assert repository.results[0] == RequirementResult(
        module="GitHub",
        requirement="License",
        description="Validates the repository's license.",
        result=ResultStatus.Error,
        context="No license value was set.",
        resolution="Add a `LICENSE` file.",
        rationale="Without a license, all rights are reserved.",
    )
    assert [(result.failure_id, result.result) for result in repository.results] == [
        ("GitHub/License", ResultStatus.Error),
        ("JOSS/License", ResultStatus.Error),
        ("GitHub/Description", ResultStatus.Success),
        ("GitHub/Topics", ResultStatus.Warning),
        ("GitHub/Wiki", ResultStatus.Skipped),
        ("GitHub/Pages", ResultStatus.DoesNotApply),
    ]


# ----------------------------------------------------------------------
def test_RejectsOtherSchemaVersion():
    with pytest.raises(pyd.ValidationError, match="json_experience_v5"):
        Report.model_validate(ReportJson(**{"$schema": SCHEMA_URL.replace("_v5", "_v4")}))


# ----------------------------------------------------------------------
def test_RejectsCreatedWithoutTimezone():
    with pytest.raises(pyd.ValidationError, match="timezone"):
        Report.model_validate(ReportJson(created="2026-01-02T10:00:00"))


# ----------------------------------------------------------------------
def test_RunAndRepositoryErrors():
    report = Report.model_validate(
        ReportJson(
            error="The run was interrupted.",
            repositories=[
                {
                    "common_arguments": {
                        "url": "https://github.com/example-org/example-repo",
                        "branch": "main",
                    },
                    "error": "The repository does not exist.",
                    "summary": None,
                    "results": None,
                },
            ],
        ),
    )

    assert report.error == "The run was interrupted."
    assert report.repositories[0].error == "The repository does not exist."
    assert report.repositories[0].results is None
