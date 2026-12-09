# noqa: CPY001

import re

import pytest
import responses

from RepoRemedy.github.session import GetApiBaseUrl, GitHubApiSession, GitHubSession


API_URL = "https://api.github.com/repos/owner/repo"


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("scheme", "netloc", "expected"),
    [
        ("https", "github.com", "https://api.github.com"),
        ("http", "WWW.GitHub.com", "https://api.github.com"),
        ("http", "ghe.example.com", "http://ghe.example.com/api/v3"),
    ],
)
def test_GetApiBaseUrl(scheme, netloc, expected):
    assert GetApiBaseUrl(scheme, netloc) == expected


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("api_url", "github_pat", "expected"),
    [
        ("http://ghe.example.com/api/v3/", None, "http://ghe.example.com/api/v3"),
        ("http://ghe.example.com/api/v3", "token", "https://ghe.example.com/api/v3"),
    ],
)
def test_GitHubApiSessionUrl(api_url, github_pat, expected):
    assert GitHubApiSession(api_url, github_pat).api_url == expected


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "api_url",
    [
        "ftp://api.github.com",
        "https://",
        "https://api.github.com/repos;params",
        "https://api.github.com/repos?query=1",
        "https://api.github.com/repos#fragment",
    ],
)
def test_GitHubApiSessionInvalidUrl(api_url):
    with pytest.raises(ValueError, match=re.escape(f"'{api_url}' is not a valid GitHub API URL.")):
        GitHubApiSession(api_url, None)


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("github_pat", "expected_authorization"),
    [
        (None, None),
        ("token", "Bearer token"),
    ],
)
def test_GitHubApiSessionHeaders(mocked_responses, github_pat, expected_authorization):
    session = GitHubApiSession(API_URL, github_pat)
    mocked_responses.get(f"{API_URL}/issues")

    session.get("issues")

    headers = mocked_responses.calls[0].request.headers
    assert headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers.get("Authorization") == expected_authorization
    assert session.has_pat is bool(github_pat)


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", "issues"),
        ("POST", "/issues"),
    ],
)
def test_GitHubApiSessionRequestIsRelativeToApiUrl(mocked_responses, method, url):
    mocked_responses.add(method, f"{API_URL}/issues")

    GitHubApiSession(API_URL, None).request(method, url)

    assert mocked_responses.calls[0].request.url == f"{API_URL}/issues"


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kwargs", "expected_timeout"),
    [
        ({}, GitHubApiSession.TIMEOUT_SECONDS),
        ({"timeout": 5}, 5),
    ],
)
def test_GitHubApiSessionTimeout(mocked_responses, kwargs, expected_timeout):
    mocked_responses.get(f"{API_URL}/issues")

    GitHubApiSession(API_URL, None).get("issues", **kwargs)

    assert mocked_responses.calls[0].request.req_kwargs["timeout"] == expected_timeout


# ----------------------------------------------------------------------
def test_GitHubApiSessionRetriesTransientErrors(mocked_responses):
    mocked_responses.get(f"{API_URL}/issues", status=503)
    mocked_responses.get(f"{API_URL}/issues", status=200)

    assert GitHubApiSession(API_URL, None).get("issues").status_code == 200
    assert len(mocked_responses.calls) == 2


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("github_url", "api_url", "is_enterprise"),
    [
        ("https://github.com/owner/repo/", "https://api.github.com/repos/owner/repo", False),
        ("https://ghe.example.com/owner/repo", "https://ghe.example.com/api/v3/repos/owner/repo", True),
    ],
)
def test_GitHubSession(github_url, api_url, is_enterprise):
    session = GitHubSession(github_url, "token")

    assert session.api_url == api_url
    assert session.github_url == github_url.removesuffix("/")
    assert session.github_username == "owner"
    assert session.github_repository == "repo"
    assert session.is_enterprise is is_enterprise


# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "github_url",
    [
        "https://github.com/owner",
        "https://github.com/owner/repo/extra",
        "https://github.com/owner/..",
        "https://github.com/ow ner/repo",
        "ftp://github.com/owner/repo",
        "github.com/owner/repo",
    ],
)
def test_GitHubSessionInvalidUrl(github_url):
    with pytest.raises(ValueError, match=re.escape(f"'{github_url}' is not a valid GitHub repository URL.")):
        GitHubSession(github_url, None)
