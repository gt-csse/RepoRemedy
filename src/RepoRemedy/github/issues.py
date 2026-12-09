"""Manage RepoRemedy issues in a GitHub repository."""

import datetime
import enum
import re
import time
import typing as t

from http import HTTPStatus
from urllib.parse import quote

import pydantic as pyd
import requests

if t.TYPE_CHECKING:
    from RepoRemedy.github.session import GitHubSession


# GitHub's limit for issue and comment bodies.
MAX_BODY_LENGTH = 65536


# ----------------------------------------------------------------------
class GitHubPermissionError(Exception):
    """Raised when the session cannot manage issues in the repository."""


# ----------------------------------------------------------------------
class IssueState(enum.StrEnum):
    """Issue state values accepted by the GitHub API."""

    Open = "open"
    Closed = "closed"
    All = "all"


# ----------------------------------------------------------------------
class RRMetadata(pyd.BaseModel):
    """Metadata hidden in an issue or comment body.

    For example:

    <!-- reporemedy: {"failure_id": "GitHub/License", "reported_at": "2026-01-02T10:00:00Z"} -->
    """

    failure_id: str
    # Aware, so that it compares with the report's timestamp.
    reported_at: pyd.AwareDatetime

    # ----------------------------------------------------------------------
    @classmethod
    def FromBody(cls, body: str | None) -> t.Self | None:
        """Return the metadata in body, or None if it is missing or malformed."""

        match = _METADATA_REGEX.search(body or "")

        if match is None:
            return None

        try:
            return cls.model_validate_json(match.group(1))
        except pyd.ValidationError:
            return None

    # ----------------------------------------------------------------------
    def ApplyTo(self, body: str | None) -> str:
        """Return body with this metadata appended, replacing any existing metadata."""

        # Escaping '>' keeps a value containing '-->' from ending the comment early.
        payload = self.model_dump_json().replace(">", "\\u003e")
        metadata = f"\n\n<!-- reporemedy: {payload} -->"
        body = _METADATA_REGEX.sub("", body or "").rstrip()

        # GitHub rejects longer bodies; the body is cut rather than the metadata, which marks ownership.
        if len(body) + len(metadata) > MAX_BODY_LENGTH:
            body = body[: MAX_BODY_LENGTH - len(metadata) - len(_TRUNCATED)] + _TRUNCATED

        return f"{body}{metadata}".lstrip()


# ----------------------------------------------------------------------
class _BodyWithMetadata(pyd.BaseModel):
    body: str | None
    updated_at: datetime.datetime

    # ----------------------------------------------------------------------
    @property
    def rr_metadata(self) -> RRMetadata | None:
        """RepoRemedy metadata in the body, if present and valid."""

        return RRMetadata.FromBody(self.body)


# ----------------------------------------------------------------------
class GitHubIssue(_BodyWithMetadata):
    """GitHub issue fields used by RepoRemedy."""

    number: int
    title: str
    state: IssueState
    labels: list[str]

    # ----------------------------------------------------------------------
    @pyd.field_validator("labels", mode="before")
    @classmethod
    def _ToLabelNames(cls, labels: list[dict[str, object] | str]) -> list[object]:
        # The API returns label objects; callers constructing the model pass names.
        return [label["name"] if isinstance(label, dict) else label for label in labels]


# ----------------------------------------------------------------------
class GitHubComment(_BodyWithMetadata):
    """GitHub issue comment fields used by RepoRemedy."""

    id: int
    author_association: str

    # ----------------------------------------------------------------------
    @property
    def has_repository_access(self) -> bool:
        """Whether the author can already manage the repository's issues, so their metadata can be trusted."""

        return self.author_association in _REPOSITORY_ACCESS_ASSOCIATIONS


# ----------------------------------------------------------------------
class NewIssue(pyd.BaseModel):
    """Issue to create; exists only in memory until passed to GitHubIssues.CreateIssue."""

    title: str
    body: str
    labels: list[str] = []


# ----------------------------------------------------------------------
class NewComment(pyd.BaseModel):
    """Comment to add; exists only in memory until passed to GitHubIssues.AddComment."""

    number: int
    body: str


# ----------------------------------------------------------------------
class WriteResult[T](pyd.BaseModel):
    """Outcome of a write: the resulting value on success, otherwise the error."""

    value: T | None = None
    error: str | None = None


# ----------------------------------------------------------------------
class GitHubIssues:
    """Issue operations for the repository of a GitHub session.

    Issue bodies are written only on creation; afterwards, RepoRemedy only comments and changes state so that
    it never overwrites human edits.
    """

    # Closing/reopening others' issues requires triage; below it, GitHub also silently drops labels on
    # create. GitHub reports these roles cumulatively, but older Enterprise servers omit triage/maintain.
    _ISSUE_MANAGER_ROLES = ("admin", "maintain", "push", "triage")

    _PAGE_SIZE = 100

    _LABEL_COLOR = "ededed"

    # ----------------------------------------------------------------------
    def __init__(self, session: GitHubSession, write_interval_seconds: float = 1.0) -> None:
        self.session = session

        # GitHub's secondary rate limits reject bursts of writes; it recommends a second between them.
        self.write_interval_seconds = write_interval_seconds
        # Spacing spans calls, as remediation writes one issue at a time.
        self._has_written = False

    # ----------------------------------------------------------------------
    def VerifyPermissions(self) -> None:
        """Raise GitHubPermissionError unless issues can be listed, created, and closed."""

        github_url = self.session.github_url

        if not self.session.has_pat:
            msg = f"A GitHub PAT is required to manage issues in '{github_url}'."
            raise GitHubPermissionError(msg)

        response = self.session.get("")

        if response.status_code == HTTPStatus.NOT_FOUND:
            msg = f"'{github_url}' does not exist or is not accessible with the provided PAT."
            raise GitHubPermissionError(msg)

        response.raise_for_status()
        repo = response.json()

        if not repo.get("has_issues"):
            msg = f"Issues are disabled in '{github_url}'."
            raise GitHubPermissionError(msg)

        permissions = repo.get("permissions", {})

        if not any(permissions.get(role) for role in self._ISSUE_MANAGER_ROLES):
            msg = f"The provided PAT requires triage access or higher to manage issues in '{github_url}'."
            raise GitHubPermissionError(msg)

    # ----------------------------------------------------------------------
    def EnsureLabel(self, name: str) -> None:
        """Create the label if it does not exist; raise GitHubPermissionError if it cannot be created."""

        response = self.session.get(f"labels/{quote(name, safe='')}")

        if response.status_code != HTTPStatus.NOT_FOUND:
            response.raise_for_status()
            return

        response = self.session.post(
            "labels",
            json={"name": name, "color": self._LABEL_COLOR, "description": "Managed by RepoRemedy"},
        )

        # Unprocessable means another run created the label first.
        if response.status_code in (HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND):
            msg = (
                f"The label '{name}' does not exist in '{self.session.github_url}', and the provided PAT "
                "cannot create it (write access is required). Create it under Issues > Labels."
            )
            raise GitHubPermissionError(msg)

        if response.status_code != HTTPStatus.UNPROCESSABLE_ENTITY:
            response.raise_for_status()

    # ----------------------------------------------------------------------
    def ListIssues(
        self,
        state: IssueState = IssueState.Open,
        label: str | None = None,
        title_prefix: str | None = None,
    ) -> list[GitHubIssue]:
        """Return the repository's issues (excluding pull requests) matching the filters."""

        # Oldest first, so that issues created while paging append to the last page rather than shifting
        # earlier ones onto the next.
        params: dict[str, str | int] = {"state": state, "sort": "created", "direction": "asc"}

        if label:
            params["labels"] = label

        issues = [
            GitHubIssue.model_validate(item)
            for item in self._GetAllPages("issues", params)
            if "pull_request" not in item
        ]

        # Changes while paging can still repeat an issue; the later copy is the more recent.
        issues = list({issue.number: issue for issue in issues}.values())

        # GitHub has no title filter, and its search API lags behind newly created issues.
        if title_prefix:
            issues = [issue for issue in issues if issue.title.startswith(title_prefix)]

        return issues

    # ----------------------------------------------------------------------
    def GetIssue(self, number: int) -> GitHubIssue | None:
        """Return the issue, or None if it was deleted."""

        response = self.session.get(f"issues/{number}")

        if response.status_code in (HTTPStatus.NOT_FOUND, HTTPStatus.GONE):
            return None

        response.raise_for_status()
        return GitHubIssue.model_validate(response.json())

    # ----------------------------------------------------------------------
    def ListComments(self, number: int) -> list[GitHubComment]:
        """Return the issue's comments, oldest first."""

        return [GitHubComment.model_validate(item) for item in self._GetAllPages(f"issues/{number}/comments")]

    # ----------------------------------------------------------------------
    def CreateIssue(self, issue: NewIssue) -> WriteResult[GitHubIssue]:
        """Create an issue."""

        return self._Write(GitHubIssue, "POST", "issues", issue.model_dump())

    # ----------------------------------------------------------------------
    def CloseIssue(self, number: int) -> WriteResult[GitHubIssue]:
        """Close an issue as completed."""

        return self._Write(
            GitHubIssue, "PATCH", f"issues/{number}", {"state": "closed", "state_reason": "completed"}
        )

    # ----------------------------------------------------------------------
    def ReopenIssue(self, number: int) -> WriteResult[GitHubIssue]:
        """Reopen an issue."""

        return self._Write(GitHubIssue, "PATCH", f"issues/{number}", {"state": "open"})

    # ----------------------------------------------------------------------
    def AddComment(self, comment: NewComment) -> WriteResult[GitHubComment]:
        """Add a comment to an issue."""

        return self._Write(GitHubComment, "POST", f"issues/{comment.number}/comments", {"body": comment.body})

    # ----------------------------------------------------------------------
    def _GetAllPages(self, url: str, params: dict[str, str | int] | None = None) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        page = 1

        while True:
            response = self.session.get(
                url, params={**(params or {}), "per_page": self._PAGE_SIZE, "page": page}
            )
            response.raise_for_status()
            items.extend(response.json())

            # The 'next' link holds an absolute url, which the session would prefix with its api url.
            if "next" not in response.links:
                return items

            page += 1

    # ----------------------------------------------------------------------
    def _Write[T: pyd.BaseModel](
        self,
        model: type[T],
        method: str,
        url: str,
        payload: dict[str, object],
    ) -> WriteResult[T]:
        # Failures are returned rather than raised so that one bad issue doesn't abandon the rest.
        # urllib3 does not retry POST/PATCH, which is desired: a retried create could duplicate the issue.
        if self._has_written:
            time.sleep(self.write_interval_seconds)

        self._has_written = True

        try:
            response = self.session.request(method, url, json=payload)
            response.raise_for_status()
            return WriteResult[T](value=model.model_validate(response.json()))
        except (requests.RequestException, pyd.ValidationError) as ex:
            return WriteResult[T](error=str(ex))


# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
_METADATA_REGEX = re.compile(r"\s*<!-- reporemedy: (.*?) -->", re.DOTALL)

_TRUNCATED = "\n\n_(Truncated to fit GitHub's length limit.)_"

# GitHub evaluates these when the comment is read, so revoked users lose them.
_REPOSITORY_ACCESS_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
