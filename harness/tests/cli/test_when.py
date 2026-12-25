from __future__ import annotations

from datetime import UTC, datetime

import pytest

from theworker_harness.cli import when
from theworker_harness.core import schedule

# Friday 25 December 2026, 09:00 in Kolkata.
NOW = datetime(2026, 12, 25, 3, 30, tzinfo=UTC)
INDIA = "Asia/Kolkata"
LONDON = "Europe/London"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tomorrow 9am", "Sat 26 Dec 2026 09:00"),
        ("Tomorrow at 17:30", "Sat 26 Dec 2026 17:30"),
        ("today 12pm", "Fri 25 Dec 2026 12:00"),
        ("monday noon", "Mon 28 Dec 2026 12:00"),
        ("in 2h", "Fri 25 Dec 2026 11:00"),
        ("in 1h 30m", "Fri 25 Dec 2026 10:30"),
        ("in 3 days", "Mon 28 Dec 2026 09:00"),
        ("2027-01-05 14:00", "Tue 5 Jan 2027 14:00"),
        ("2027-01-05 09:00+00:00", "Tue 5 Jan 2027 14:30"),
    ],
)
def test_plain_times_are_understood_and_echoed_with_the_zone(text: str, expected: str) -> None:
    moment = when.parse_at(text, INDIA, NOW)

    assert when.describe(moment, INDIA) == f"{expected} {INDIA} (UTC+05:30)"


@pytest.mark.parametrize(
    "text",
    [
        "9am",  # which day
        "tomorrow",  # which time
        "tomorrow 9",  # morning or evening
        "friday 9am",  # today is Friday
        "next monday 9am",
        "05/01/2027 14:00",
        "2027-01-05",
        "tomorrow midnight",
        "today 8am",  # already past
        "in 2 fortnights",
        "soon",
        "",
    ],
)
def test_an_unclear_time_is_an_error_not_a_guess(text: str) -> None:
    with pytest.raises(when.WhenError):
        when.parse_at(text, INDIA, NOW)


def test_a_time_the_clocks_skip_is_refused() -> None:
    with pytest.raises(when.WhenError, match="does not exist"):
        when.parse_at("2027-03-28 01:30", LONDON, NOW)


def test_a_time_that_happens_twice_asks_which_and_accepts_either_answer() -> None:
    with pytest.raises(when.WhenError, match=r"\+01:00.*\+00:00"):
        when.parse_at("2027-10-31 01:30", LONDON, NOW)

    first = when.parse_at("2027-10-31 01:30+01:00", LONDON, NOW)
    second = when.parse_at("2027-10-31 01:30+00:00", LONDON, NOW)

    assert (second - first).total_seconds() == 3600


def test_days_keep_the_clock_and_hours_count_real_time_across_a_clock_change() -> None:
    saturday = datetime(2027, 3, 27, 9, 0, tzinfo=UTC)  # 09:00 in London, before the change

    assert when.parse_at("in 1 day", LONDON, saturday).hour == 8  # 09:00 summer time
    assert when.parse_at("in 24h", LONDON, saturday).hour == 9


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("weekday 9am", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=9;BYMINUTE=0;BYSECOND=0"),
        ("every day at 18:30", "FREQ=DAILY;BYHOUR=18;BYMINUTE=30;BYSECOND=0"),
        ("friday,monday 9am", "FREQ=WEEKLY;BYDAY=MO,FR;BYHOUR=9;BYMINUTE=0;BYSECOND=0"),
        ("every 2h", "FREQ=HOURLY;INTERVAL=2"),
        ("30 minutes", "FREQ=MINUTELY;INTERVAL=30"),
    ],
)
def test_repeats(text: str, rule: str) -> None:
    assert when.parse_every(text) == rule


@pytest.mark.parametrize("text", ["week", "day", "weekday 9", "month 9am", "0h"])
def test_an_unclear_repeat_is_an_error(text: str) -> None:
    with pytest.raises(when.WhenError):
        when.parse_every(text)


def test_HL06_a_typed_repeat_keeps_local_time_across_a_clock_change() -> None:
    rule = when.parse_every("weekday 9am")
    friday = datetime(2027, 3, 26, 10, 0, tzinfo=UTC)

    monday = schedule.next_occurrence(rule, LONDON, friday)

    assert monday == datetime(2027, 3, 29, 8, 0, tzinfo=UTC)
    assert when.describe(monday, LONDON) == "Mon 29 Mar 2027 09:00 Europe/London (UTC+01:00)"


def test_this_computers_zone_is_found_and_TZ_overrides_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TZ", raising=False)
    assert "/" in when.local_zone() or when.local_zone() == "UTC"

    monkeypatch.setenv("TZ", LONDON)
    assert when.local_zone() == LONDON
