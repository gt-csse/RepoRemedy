"""Models for the RepoAuditorWeb JSON report (schema v5) that RepoRemedy remediates."""

import enum
import typing as t

import pydantic as pyd

if t.TYPE_CHECKING:
    from pathlib import Path


# Other versions are rejected rather than parsed loosely; a changed result vocabulary could otherwise
# close issues for requirements that were never evaluated.
SCHEMA_URL = (
    "https://raw.githubusercontent.com/gt-csse/RepoAuditorWeb/main/src/RepoAuditorWeb/schemas/"
    "json_experience_v5.schema.json"
)


# ----------------------------------------------------------------------
class ResultStatus(enum.StrEnum):
    """Outcome of a requirement's evaluation."""

    Skipped = "skipped"
    DoesNotApply = "does_not_apply"
    Success = "success"
    Warning = "warning"
    Error = "error"


# ----------------------------------------------------------------------
class RequirementResult(pyd.BaseModel):
    """Evaluation of one requirement; context, resolution, and rationale are Markdown."""

    module: str
    requirement: str
    description: str
    result: ResultStatus
    context: str | None
    resolution: str | None
    rationale: str | None

    # ----------------------------------------------------------------------
    @property
    def failure_id(self) -> str:
        """Identifies the requirement across reports."""

        # Requirement names alone are not unique: 'License', for example, appears in several modules.
        return f"{self.module}/{self.requirement}"


# ----------------------------------------------------------------------
class CommonArguments(pyd.BaseModel):
    """Repository the report evaluated."""

    # The report's 'pat' (a path to the auditor's token file) is deliberately not loaded.
    url: str
    branch: str | None


# ----------------------------------------------------------------------
class RepositoryReport(pyd.BaseModel):
    """Results for one repository; results is None when the repository could not be evaluated."""

    common_arguments: CommonArguments
    error: str | None
    results: list[RequirementResult] | None


# ----------------------------------------------------------------------
class Report(pyd.BaseModel):
    """RepoAuditorWeb report; a run error means the repositories may be incomplete."""

    schema_url: str = pyd.Field(alias="$schema")
    # Aware, so that it compares with GitHub's timestamps.
    created: pyd.AwareDatetime
    error: str | None
    repositories: list[RepositoryReport]

    # ----------------------------------------------------------------------
    @pyd.field_validator("schema_url")
    @classmethod
    def _ValidateSchemaUrl(cls, schema_url: str) -> str:
        if schema_url != SCHEMA_URL:
            msg = f"Unsupported report schema '{schema_url}'; RepoRemedy supports '{SCHEMA_URL}'."
            raise ValueError(msg)

        return schema_url

    # ----------------------------------------------------------------------
    @classmethod
    def FromFile(cls, path: Path) -> t.Self:
        """Load and validate a report file."""

        return cls.model_validate_json(path.read_text(encoding="utf-8"))
