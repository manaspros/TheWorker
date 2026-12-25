from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from icalendar import Calendar

from theworker_harness import ics
from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.web.app import create_app

TITLE = "Fix the totals; books, pens \\ and a very long note about नमस्ते " + "x" * 40


def _two_waiting_and_one_cancelled(home: Home, workspace: Path) -> list[str]:
    at = datetime(2027, 1, 5, 8, 30, tzinfo=UTC)
    first = tasks.create(home, home.owner, TITLE, workspace, start_at=at)
    second = tasks.create(home, home.owner, "line one\nline two", workspace, start_at=at)
    gone = tasks.create(home, home.owner, "cancelled", workspace, start_at=at)
    tasks.cancel(home, home.owner, gone)
    return [first, second]


def test_HL08_the_feed_is_valid_and_has_one_event_per_pending_wake(
    home: Home, workspace: Path
) -> None:
    wanted = _two_waiting_and_one_cancelled(home, workspace)

    raw = ics.feed(home, home.owner)
    calendar = Calendar.from_ical(raw)

    assert not calendar.errors
    events = calendar.walk("VEVENT")
    assert len(events) == 2
    assert not any(event.errors for event in events)
    summaries = {str(e["SUMMARY"]) for e in events}
    assert summaries == {TITLE[:120], "line one"}
    for event in events:
        assert event.decoded("DTSTART") == datetime(2027, 1, 5, 8, 30, tzinfo=UTC)
        assert event.decoded("DTSTAMP").tzinfo is not None
    described = "".join(str(e["DESCRIPTION"]) for e in events)
    assert all(task_id in described for task_id in wanted)
    lines = raw.split(b"\r\n")
    assert b"\n" not in b"".join(lines)
    assert max(len(line) for line in lines) <= 75
    for line in lines:
        line.decode("utf-8")  # folding never splits a character


def test_HL08_event_ids_stay_the_same_between_reads(home: Home, workspace: Path) -> None:
    _two_waiting_and_one_cancelled(home, workspace)

    assert ics.feed(home, home.owner) == ics.feed(home, home.owner)


def test_HL08_the_feed_needs_its_secret_link(home: Home, workspace: Path) -> None:
    _two_waiting_and_one_cancelled(home, workspace)
    secret = ics.secret(home, home.owner)
    client = TestClient(create_app(home, {}), base_url="http://127.0.0.1:8765")

    assert len(secret) >= 32
    assert ics.secret(home, home.owner) == secret
    assert client.get("/calendar/guess.ics").status_code == 404
    found = client.get(f"/calendar/{secret}.ics")
    assert found.status_code == 200
    assert found.content == ics.feed(home, home.owner)

    new = ics.rotate(home, home.owner)

    assert new != secret
    assert client.get(f"/calendar/{secret}.ics").status_code == 404
    assert client.get(f"/calendar/{new}.ics").status_code == 200
    assert ics.owner_for(home, new) == home.owner


def test_HL08_one_persons_secret_never_shows_anothers_tasks(home: Home, workspace: Path) -> None:
    _two_waiting_and_one_cancelled(home, workspace)

    other = ics.secret(home, "someone-else")

    assert ics.owner_for(home, other) == "someone-else"
    assert b"VEVENT" not in ics.feed(home, "someone-else")
