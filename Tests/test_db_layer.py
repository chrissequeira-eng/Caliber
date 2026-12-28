"""Tests for the data-access layer, against the seeded fixture (version 1).

IDs below refer to the fixture in caliber/Db/seed.py. If you change the seed
data, update these expectations (and bump FIXTURE_VERSION).
"""

from datetime import timedelta, timezone

import pytest

from caliber.config import get_settings
from caliber.Db import contacts, drafts, events, notes, tasks
from caliber.Db.errors import ConflictError, InvalidArgumentError, NotFoundError

NOW = get_settings().run_config().frozen_now.replace(tzinfo=timezone.utc)
TODAY = NOW.date()


def day(offset: int):
    return TODAY + timedelta(days=offset)


# ---------- events ----------


def test_list_events_single_day(conn):
    assert [e.id for e in events.list_events(conn, TODAY, TODAY)] == [1, 2]


def test_list_events_whole_week(conn):
    assert len(events.list_events(conn, day(0), day(6))) == 8


def test_list_events_rejects_reversed_range(conn):
    with pytest.raises(InvalidArgumentError):
        events.list_events(conn, day(1), day(0))


def test_overlap_detection_finds_the_planted_pair(conn):
    design_sync = events.get_event(conn, 5)
    found = events.find_overlapping(conn, design_sync.start_at, design_sync.end_at, exclude_id=5)
    assert [e.id for e in found] == [6]


def test_back_to_back_events_do_not_overlap(conn):
    standup = events.get_event(conn, 1)
    assert events.find_overlapping(conn, standup.end_at, standup.end_at + timedelta(minutes=30)) == []


def test_create_event(conn):
    ev = events.create_event(conn, " Coffee ", NOW.replace(hour=17), NOW.replace(hour=18), ["Sam Lee", " "])
    assert ev.id == 9 and ev.title == "Coffee" and ev.attendees == ["Sam Lee"]


def test_create_event_rejects_end_not_after_start(conn):
    with pytest.raises(InvalidArgumentError):
        events.create_event(conn, "Bad", NOW, NOW)


def test_update_event_changes_only_given_fields(conn):
    before = events.get_event(conn, 3)
    after = events.update_event(conn, 3, title="Dentist (moved)")
    assert after.title == "Dentist (moved)"
    assert (after.start_at, after.end_at) == (before.start_at, before.end_at)


def test_update_event_errors(conn):
    with pytest.raises(InvalidArgumentError):
        events.update_event(conn, 3, start=NOW + timedelta(days=30))  # would start after it ends
    with pytest.raises(InvalidArgumentError):
        events.update_event(conn, 3)  # nothing to update
    with pytest.raises(NotFoundError):
        events.update_event(conn, 99, title="x")


def test_delete_event_returns_the_deleted_row(conn):
    deleted = events.delete_event(conn, 4)
    assert deleted.title.startswith("Lunch")
    with pytest.raises(NotFoundError):
        events.get_event(conn, 4)


def test_times_come_back_as_utc(conn):
    assert events.get_event(conn, 1).start_at.utcoffset() == timedelta(0)


# ---------- tasks ----------


def test_list_tasks_defaults_to_open_soonest_first(conn):
    assert [t.id for t in tasks.list_tasks(conn)] == [3, 1, 7, 4, 2, 5]


def test_list_tasks_filters(conn):
    assert [t.id for t in tasks.list_tasks(conn, status="done")] == [6, 8]
    assert len(tasks.list_tasks(conn, status="all")) == 8
    assert [t.id for t in tasks.list_tasks(conn, due_before=day(3))] == [3, 1]


def test_list_tasks_rejects_unknown_status(conn):
    with pytest.raises(InvalidArgumentError):
        tasks.list_tasks(conn, status="finished")


def test_create_task_defaults_and_validation(conn):
    task = tasks.create_task(conn, "Pay rent")
    assert task.id == 9 and task.priority == "medium" and task.status == "open" and task.due_date is None
    with pytest.raises(InvalidArgumentError):
        tasks.create_task(conn, "Bad", priority="urgent")


def test_complete_task(conn):
    assert tasks.complete_task(conn, 1).status == "done"
    assert tasks.complete_task(conn, 1).status == "done"  # idempotent
    with pytest.raises(NotFoundError):
        tasks.complete_task(conn, 99)


# ---------- notes ----------


def test_search_notes_matches_title_or_body(conn):
    assert sorted(n.id for n in notes.search_notes(conn, "trip")) == [1, 2]


def test_search_notes_requires_every_word(conn):
    assert [n.id for n in notes.search_notes(conn, "trip packing")] == [2]


def test_search_notes_treats_wildcards_as_text(conn):
    assert notes.search_notes(conn, "%") == []
    assert notes.search_notes(conn, "zzz-no-match") == []


def test_search_notes_rejects_empty_query(conn):
    with pytest.raises(InvalidArgumentError):
        notes.search_notes(conn, "   ")


def test_add_and_delete_note(conn):
    note = notes.add_note(conn, "Buy stamps", NOW)
    assert note.id == 7 and note.title is None and note.created_at == NOW
    assert notes.delete_note(conn, 7).body == "Buy stamps"
    with pytest.raises(NotFoundError):
        notes.delete_note(conn, 7)


# ---------- contacts ----------


def test_find_contact_returns_every_match(conn):
    assert [c.id for c in contacts.find_contact(conn, "sam")] == [1, 2]  # ambiguous on purpose
    assert [c.id for c in contacts.find_contact(conn, "sam carter")] == [1]
    assert contacts.find_contact(conn, "nobody") == []


# ---------- drafts and outbox ----------


def test_create_and_queue_draft(conn):
    draft = drafts.create_draft(conn, "sam.lee@example.com", "Hello", "Hi Sam", NOW)
    assert draft.id == 4
    entry = drafts.queue_draft(conn, draft.id, NOW)
    assert entry.draft_id == 4 and entry.id == 2


def test_create_draft_rejects_bad_email(conn):
    with pytest.raises(InvalidArgumentError):
        drafts.create_draft(conn, "not-an-email", "Hello", "Hi", NOW)


def test_queue_draft_conflict_and_not_found(conn):
    with pytest.raises(ConflictError):
        drafts.queue_draft(conn, 3, NOW)  # draft 3 is already queued in the fixture
    with pytest.raises(NotFoundError):
        drafts.queue_draft(conn, 99, NOW)
