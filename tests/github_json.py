# noqa: CPY001
"""Report and GitHub API JSON shared by the tests."""

import json
import typing as t

from pathlib import Path

from RepoRemedy.compliance import LABEL
from RepoRemedy.github.issues import RRMetadata


REPORT_PATH = Path(__file__).parent / "data" / "report_v5.json"
EARLY = "2026-01-01T10:00:00Z"


# ----------------------------------------------------------------------
def ReportJson(**overrides: object) -> dict[str, t.Any]:
    """Return the test report's JSON with top-level overrides."""

    return {**json.loads(REPORT_PATH.read_text(encoding="utf-8")), **overrides}


# ----------------------------------------------------------------------
def IssueJson(
    number: int,
    failure_id: str | None = None,
    *,
    state: str = "open",
    updated_at: str = EARLY,
    reported_at: str = EARLY,
    **overrides: object,
) -> dict[str, object]:
    """Return a labelled issue as listed by GitHub; with failure_id, its body carries RepoRemedy metadata."""

    return {
        "number": number,
        "title": f"Issue {number}",
        "state": state,
        "labels": [{"name": LABEL}],
        "body": None
        if failure_id is None
        else RRMetadata.model_validate({"failure_id": failure_id, "reported_at": reported_at}).ApplyTo(
            "Body"
        ),
        "updated_at": updated_at,
        **overrides,
    }


# ----------------------------------------------------------------------
def CommentJson(
    body: str = "Comment", comment_id: int = 1, author_association: str = "OWNER"
) -> dict[str, object]:
    """Return an issue comment as listed by GitHub."""

    return {"id": comment_id, "body": body, "updated_at": EARLY, "author_association": author_association}
