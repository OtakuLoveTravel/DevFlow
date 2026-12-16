from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from task_center.integrations.activity import GitCommit, collect_git_commits, parse_task_numbers


NOW = datetime(2026, 12, 16, tzinfo=UTC)
SHA = "ab" * 20


def candidate(number="DF-1024", project="p", task_id="t"):
    return SimpleNamespace(number=number, project_id=project, id=task_id)


def collect(commits, candidates, **kwargs):
    return collect_git_commits(
        commits, source="repo-a", project_id="p", authorized_tasks=candidates, **kwargs
    )


@pytest.mark.parametrize("number", ["TC-012345ABCD", "TC-DEMO-009", "IMP-abcdef123456-17", "DF-1024"])
def test_explicit_number_in_body(number):
    message = f"修复\n关联{number.lower()}，复查 [{number}]"
    assert parse_task_numbers(message) == (number.upper(),)
    event, = collect([GitCommit(SHA, message, NOW)], [candidate(number)])
    assert event.task_id == "t"
    assert not event.needs_confirmation


@pytest.mark.parametrize("message", [
    "", "修复 1024", "XDF-1024", "DF-10240", "DF-1024x", "DF-1024-extra",
    "DF-1024_2", "DF-9999", "DF-1024 DF-9999", "DF-1024 DF-1025", "DF-1025",
])
def test_unresolved_or_ambiguous_requires_confirmation(message):
    tasks = [candidate(), candidate("DF-1025", "other", "hidden")]
    event, = collect([GitCommit(SHA, message, NOW)], tasks)
    assert event.needs_confirmation and event.task_id is None


def test_recheck_authorization_and_ambiguous_candidates():
    commits = [GitCommit(SHA, "DF-1024", NOW)]
    for tasks in ([], [candidate(project="other")], [candidate(), candidate(task_id="t2")]):
        assert collect(commits, tasks)[0].needs_confirmation


def test_replays_share_one_evidence_and_do_not_accept():
    task = candidate()
    task.status = "in_progress"
    first = GitCommit(SHA, "DF-1024", NOW)
    replay = GitCommit(SHA.upper(), "DF-1024", NOW)
    event, = collect([first, replay], [task])
    assert event.key == ("repo-a", SHA)
    assert event.evidence_ref == SHA
    assert task.status == "in_progress"
    assert not collect([replay], [task], seen={event.key})
    assert collect([first], [task], seen={("repo-b", SHA)}) == [event]


def test_unique_events_sorted_by_time_then_sha():
    earlier = NOW - timedelta(days=1)
    commits = [GitCommit(SHA, "", NOW), GitCommit("c"*64, "", earlier), GitCommit("1"*40, "", NOW)]
    events = collect(reversed(commits), [])
    assert [event.event_id for event in events] == ["c"*64, "1"*40, SHA]
    assert events[0].occurred_at == earlier


def test_conflicting_replay_cannot_choose_a_task_by_input_order():
    with pytest.raises(ValueError):
        collect([GitCommit(SHA, "DF-1024", NOW), GitCommit(SHA, "", NOW)], [candidate()])


@pytest.mark.parametrize("sha,at", [("abc", NOW), ("z"*40, NOW), (SHA, NOW.replace(tzinfo=None))])
def test_reject_invalid_identity_or_time(sha, at):
    with pytest.raises(ValueError):
        collect([GitCommit(sha, "", at)], [])


def test_two_visible_tasks_still_require_confirmation():
    tasks = [candidate(), candidate("DF-1025", task_id="t2")]
    event, = collect([GitCommit(SHA, "DF-1024、DF-1025", NOW)], tasks)
    assert event.needs_confirmation


@pytest.mark.parametrize("source,project", [(" ", "p"), ("repo-a", "")])
def test_missing_repository_binding(source, project):
    with pytest.raises(ValueError):
        collect_git_commits([], source=source, project_id=project, authorized_tasks=[])
