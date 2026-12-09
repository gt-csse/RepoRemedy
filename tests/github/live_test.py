# noqa: CPY001

# Exercises a real GitHub repository to confirm the API behaves as the mocked tests assume (see the
# live_repository fixture). Each run leaves one closed issue behind, as the REST API cannot delete issues.

import datetime
import time
import uuid

from RepoRemedy.github.issues import (
    GitHubIssue,
    GitHubIssues,
    IssueState,
    NewComment,
    NewIssue,
    RRMetadata,
)


LABEL = "reporemedy-live-test"
LISTING_TIMEOUT_SECONDS = 60


# ----------------------------------------------------------------------
def _ListOnceVisible(
    issues: GitHubIssues,
    state: IssueState,
    title_prefix: str,
    number: int,
) -> list[GitHubIssue]:
    # GitHub's issue list lags behind writes. RepoRemedy lists before writing, but this test lists after.
    start = time.monotonic()

    while True:
        listed = issues.ListIssues(state, LABEL, title_prefix)
        elapsed = time.monotonic() - start

        if [issue.number for issue in listed] == [number] or elapsed > LISTING_TIMEOUT_SECONDS:
            break

        time.sleep(2)

    print(f"Listing {state} issues took {elapsed:.1f}s to reflect issue #{number}.")

    assert [issue.number for issue in listed] == [number]
    return listed


# ----------------------------------------------------------------------
def test_IssueLifecycle(live_issues):
    live_issues.VerifyPermissions()
    live_issues.EnsureLabel(LABEL)

    run_id = uuid.uuid4().hex
    title_prefix = f"[RR live test {run_id}]"
    reported_at = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
    metadata = RRMetadata(failure_id=run_id, reported_at=reported_at)

    created = live_issues.CreateIssue(
        NewIssue(
            title=f"{title_prefix} Issue",
            body=metadata.ApplyTo("Created by the RepoRemedy live test."),
            labels=[LABEL],
        ),
    )
    assert created.error is None
    assert created.value is not None

    number = created.value.number

    try:
        # GitHub silently drops labels the PAT's role cannot apply.
        assert created.value.labels == [LABEL]

        [listed] = _ListOnceVisible(live_issues, IssueState.Open, title_prefix, number)
        assert listed.rr_metadata == metadata

        comment_metadata = metadata.model_copy(
            update={"reported_at": reported_at + datetime.timedelta(days=1)}
        )
        commented = live_issues.AddComment(NewComment(number=number, body=comment_metadata.ApplyTo("Update")))
        assert commented.error is None

        assert [comment.rr_metadata for comment in live_issues.ListComments(number)] == [comment_metadata]

        # The state table relies on RepoRemedy's comments advancing the issue's updated_at, and on them
        # leaving the (possibly human-edited) body untouched.
        fetched = live_issues.GetIssue(number)
        assert fetched is not None
        assert fetched.updated_at > listed.updated_at
        assert fetched.body == listed.body

        closed = live_issues.CloseIssue(number)
        assert closed.value is not None
        assert closed.value.state == IssueState.Closed
        assert closed.value.body == listed.body
        _ListOnceVisible(live_issues, IssueState.Closed, title_prefix, number)

        reopened = live_issues.ReopenIssue(number)
        assert reopened.value is not None
        assert reopened.value.state == IssueState.Open
        assert reopened.value.body == listed.body
    finally:
        live_issues.CloseIssue(number)
