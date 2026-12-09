# noqa: CPY001

import os

from collections.abc import Iterator

import pytest
import responses

from RepoRemedy.github.issues import GitHubIssues
from RepoRemedy.github.session import GitHubSession


# ----------------------------------------------------------------------
@pytest.fixture
def mocked_responses():
    with responses.RequestsMock() as rsps:
        yield rsps


# ----------------------------------------------------------------------
@pytest.fixture
def live_repository() -> tuple[str, str]:
    # Live tests run only against a sandbox repository, with a PAT that has triage access or higher (or
    # write access until the 'reporemedy' label exists); see DEVELOPMENT.md.
    github_url = os.environ.get("RR_LIVE_TEST_GITHUB_URL")
    github_pat = os.environ.get("RR_LIVE_TEST_GITHUB_PAT")

    if not (github_url and github_pat):
        pytest.skip("RR_LIVE_TEST_GITHUB_URL and RR_LIVE_TEST_GITHUB_PAT are not set.")

    return github_url, github_pat


# ----------------------------------------------------------------------
@pytest.fixture
def live_issues(live_repository) -> Iterator[GitHubIssues]:
    with GitHubSession(*live_repository) as session:
        yield GitHubIssues(session)
