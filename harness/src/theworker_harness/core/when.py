"""Turn what a person types about time into an exact time, or refuse.

Ambiguity is an error that says what to type instead.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

AT_EXAMPLES = "Try: 'today 17:30', 'tomorrow 9am', 'friday 14:00', 'in 2h', '2027-01-05 14:00'."
EVERY_EXAMPLES = (
    "Try: 'weekday 9am', 'day 18:00', 'monday,friday 9am', 'last friday 5pm' (of each month), '2h'."
)
_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1}

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
_UNITS = {
    **dict.fromkeys(["s", "sec", "secs", "second", "seconds"], "seconds"),
    **dict.fromkeys(["m", "min", "mins", "minute", "minutes"], "minutes"),
    **dict.fromkeys(["h", "hr", "hrs", "hour", "hours"], "hours"),
    **dict.fromkeys(["d", "day", "days"], "days"),
    **dict.fromkeys(["w", "week", "weeks"], "weeks"),
}


class WhenError(ValueError):
    pass


def local_zone() -> str:
    """The IANA name of this computer's time zone. `TZ` overrides it."""
    for name in (os.environ.get("TZ"), _system_zone()):
        if name:
            try:
                ZoneInfo(name.removeprefix(":"))
            except (ValueError, OSError, KeyError):
                continue
            return name.removeprefix(":")
    raise WhenError(
        "I cannot tell which time zone this computer is in. "
        "Set TZ to a name such as Europe/London or Asia/Kolkata."
    )


def _system_zone() -> str | None:
    if sys.platform == "win32":
        import ctypes

        try:
            # ICU ships with Windows 10 1903 and later and answers with an IANA name.
            icu = ctypes.WinDLL("icu")
            name = ctypes.create_unicode_buffer(128)
            status = ctypes.c_int(0)
            icu.ucal_getDefaultTimeZone(name, len(name), ctypes.byref(status))
        except (OSError, AttributeError):
            return None
        return name.value if status.value <= 0 else None
    try:
        target = str(Path("/etc/localtime").resolve())
    except OSError:
        return None
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else None


def describe(moment: datetime, tz: str) -> str:
    local = moment.astimezone(ZoneInfo(tz))
    offset = local.strftime("%z")
    clock = local.strftime("%H:%M" if local.second == 0 else "%H:%M:%S")
    return (
        f"{local.strftime('%a')} {local.day} {local.strftime('%b %Y')} {clock} "
        f"{tz} (UTC{offset[:3]}:{offset[3:5]})"
    )


def parse_at(text: str, tz: str, now: datetime | None = None) -> datetime:
    """One moment, in the future, as an aware UTC time."""
    zone = ZoneInfo(tz)
    now = (now or datetime.now(UTC)).astimezone(zone)
    words = " ".join(text.lower().split())
    if not words:
        raise WhenError(f"The time is empty. {AT_EXAMPLES}")
    if words.startswith("in "):
        moment = _after(words[3:], now)
    elif re.match(r"\d{4}-\d{2}-\d{2}", words):
        moment = _iso(words, zone)
    elif re.match(r"\d{1,2}[/.]\d{1,2}", words):
        raise WhenError(
            f"'{text}' could be day/month or month/day. Write the date as year-month-day, "
            "for example 2027-01-05 14:00."
        )
    else:
        moment = _named_day(words, now, zone)
    if moment <= now:
        raise WhenError(f"'{text}' is {describe(moment, tz)}, which has already passed.")
    return moment.astimezone(UTC)


def _after(words: str, now: datetime) -> datetime:
    parts = re.findall(r"(\d+)\s*([a-z]+)", words)
    if not parts or re.sub(r"\d+\s*[a-z]+|and|,|\s", "", words):
        raise WhenError(f"I do not understand 'in {words}'. {AT_EXAMPLES}")
    elapsed = timedelta()
    calendar = timedelta()
    for count, unit in parts:
        kind = _UNITS.get(unit)
        if kind is None:
            raise WhenError(f"'{unit}' is not a unit I know. Use s, m, h, days or weeks.")
        step = timedelta(**{kind: int(count)})
        if kind in ("days", "weeks"):
            calendar += step
        else:
            elapsed += step
    # Days keep the clock time across a daylight-saving change; hours count real hours.
    moved = now + calendar
    return (moved.astimezone(UTC) + elapsed).astimezone(now.tzinfo)


def _iso(words: str, zone: ZoneInfo) -> datetime:
    day, _, clock = words.replace("t", " ", 1).partition(" ")
    if not clock:
        raise WhenError(f"Which time on {day}? For example '{day} 09:00'.")
    try:
        chosen = date.fromisoformat(day)
    except ValueError:
        raise WhenError(f"'{day}' is not a real date.") from None
    found = re.fullmatch(r"(.*?)\s*(z|[+-]\d{2}:?\d{2})", clock.removeprefix("at "))
    if found:
        offset = "+00:00" if found[2] == "z" else found[2]
        fixed = datetime.fromisoformat(f"2000-01-01T00:00{offset}").tzinfo
        return datetime.combine(chosen, _clock(found[1]), fixed).astimezone(zone)
    return _local(chosen, _clock(clock.removeprefix("at ")), zone)


def _named_day(words: str, now: datetime, zone: ZoneInfo) -> datetime:
    words = words.removeprefix("on ")
    head, _, rest = words.partition(" ")
    rest = rest.removeprefix("at ")
    today = now.date()
    if head == "next":
        raise WhenError(
            f"'{words}' can mean two different weeks. Give the date (2027-01-05 09:00) "
            "or just the day name for the next one coming."
        )
    if head in ("today", "tomorrow"):
        if not rest:
            raise WhenError(f"Which time {head}? For example '{head} 9am'.")
        return _local(today + timedelta(days=head == "tomorrow"), _clock(rest), zone)
    weekday = _weekday(head)
    if weekday is not None:
        if not rest:
            raise WhenError(f"Which time on {_DAYS[weekday]}? For example '{head} 9am'.")
        ahead = (weekday - today.weekday()) % 7
        if ahead == 0:
            raise WhenError(
                f"Today is {_DAYS[weekday]}. Say 'today {rest}', or give next week's date "
                f"({today + timedelta(days=7)} {rest})."
            )
        return _local(today + timedelta(days=ahead), _clock(rest), zone)
    if _looks_like_clock(words):
        raise WhenError(f"Which day? Say 'today {words}' or 'tomorrow {words}'.")
    raise WhenError(f"I do not understand the time '{words}'. {AT_EXAMPLES}")


def _weekday(word: str) -> int | None:
    for index, name in enumerate(_DAYS):
        if word in (name, name[:3], name + "s"):
            return index
    return None


def _looks_like_clock(words: str) -> bool:
    return bool(re.fullmatch(r"(at )?(noon|midnight|\d{1,2}(:\d{2})?\s*(am|pm)?)", words))


def _clock(words: str) -> time:
    words = words.strip()
    if words == "noon":
        return time(12)
    if words == "midnight":
        raise WhenError("'midnight' can mean either end of the day. Write 00:00 or 23:59.")
    found = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", words)
    if not found:
        raise WhenError(f"I do not understand the time '{words}'. Use 9am, 5:30pm or 17:30.")
    hour, minute, half = int(found[1]), int(found[2] or 0), found[3]
    if half:
        if not 1 <= hour <= 12:
            raise WhenError(f"'{words}' is not a time: with am or pm the hour is 1 to 12.")
        hour = hour % 12 + (12 if half == "pm" else 0)
    elif found[2] is None:
        raise WhenError(f"Is '{words}' morning or evening? Write {words}am, {words}pm or HH:MM.")
    if hour > 23 or minute > 59:
        raise WhenError(f"'{words}' is not a time of day.")
    return time(hour, minute)


def _local(day: date, clock: time, zone: ZoneInfo) -> datetime:
    """The wall time in the zone, refusing times that happen twice or never."""
    early = datetime.combine(day, clock, zone)
    late = early.replace(fold=1)
    if early.utcoffset() == late.utcoffset():
        return early
    stamp = f"{day} {clock.strftime('%H:%M')}"
    if early.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != early.replace(tzinfo=None):
        raise WhenError(
            f"{stamp} does not exist in {zone.key}: the clocks jump over it. Pick another time."
        )
    both = " or ".join(f"'{stamp}{_offset(m)}'" for m in (early, late))
    raise WhenError(f"{stamp} happens twice in {zone.key}. Say which one: {both}.")


def _offset(moment: datetime) -> str:
    text = moment.strftime("%z")
    return f"{text[:3]}:{text[3:5]}"


def parse_every(text: str) -> str:
    """A repeat such as 'weekday 9am' or '2h' as an RFC 5545 RRULE in local wall time."""
    words = " ".join(text.lower().split()).removeprefix("every ")
    fixed = {"hourly": "1 hour", "daily": "day", "weekdays": "weekday", "weekends": "weekend"}
    head, _, rest = words.partition(" ")
    words = f"{fixed.get(head, head)} {rest}".strip()

    interval = re.fullmatch(r"(\d*)\s*(m|mins?|minutes?|h|hrs?|hours?)", words)
    if interval:
        count = int(interval[1] or 1)
        if count < 1:
            raise WhenError("The interval must be at least 1.")
        freq = "MINUTELY" if interval[2].startswith("m") else "HOURLY"
        return f"FREQ={freq};INTERVAL={count}"

    monthly = re.fullmatch(r"(first|second|third|fourth|last) ([a-z]+) (?:at )?(.+)", words)
    if monthly and (monthly[2] == "day" or _weekday(monthly[2]) is not None):
        clock = _clock(monthly[3])
        at = f"BYHOUR={clock.hour};BYMINUTE={clock.minute};BYSECOND=0"
        number, name = _NTH[monthly[1]], monthly[2]
        if name == "day":
            if number not in (1, -1):
                raise WhenError("Say 'first day' or 'last day' of the month.")
            return f"FREQ=MONTHLY;BYMONTHDAY={number};{at}"
        return f"FREQ=MONTHLY;BYDAY={number}{_CODES[_weekday(name) or 0]};{at}"

    found = re.fullmatch(
        r"([a-z]+(?:\s*(?:,|and)\s*[a-z]+)*?)\s+(?:at\s+)?(noon|midnight|\d.*)", words
    )
    if not found:
        raise WhenError(f"I do not understand 'every {words}'. {EVERY_EXAMPLES}")
    clock = _clock(found[2])
    at = f"BYHOUR={clock.hour};BYMINUTE={clock.minute};BYSECOND=0"
    names = [n for n in re.split(r"\s*(?:,|\band\b)\s*", found[1]) if n]
    if names == ["day"]:
        return f"FREQ=DAILY;{at}"
    if names == ["weekday"]:
        days = _CODES[:5]
    elif names == ["weekend"]:
        days = _CODES[5:]
    else:
        indexes = [_weekday(n) for n in names]
        if None in indexes:
            raise WhenError(f"I do not understand 'every {words}'. {EVERY_EXAMPLES}")
        days = [_CODES[i] for i in sorted({i for i in indexes if i is not None})]
    return f"FREQ=WEEKLY;BYDAY={','.join(days)};{at}"


def describe_rule(rule: str) -> str:
    line = next((x for x in rule.split() if "FREQ=" in x), rule).removeprefix("RRULE:")
    parts = dict(p.split("=", 1) for p in line.split(";") if "=" in p)
    freq = parts.get("FREQ", "")
    if freq in ("MINUTELY", "HOURLY"):
        unit = "minute" if freq == "MINUTELY" else "hour"
        count = int(parts.get("INTERVAL", 1))
        return f"every {count} {unit}{'s' if count != 1 else ''}"
    if "BYHOUR" not in parts:
        return rule
    clock = f"{int(parts['BYHOUR']):02d}:{int(parts.get('BYMINUTE', 0)):02d}"
    if freq == "DAILY":
        return f"every day at {clock}"
    if freq == "MONTHLY":
        nth = {str(number): word for word, number in _NTH.items()}
        if day := nth.get(parts.get("BYMONTHDAY", "")):
            return f"every {day} day of the month at {clock}"
        found = re.fullmatch(r"(-?\d)([A-Z]{2})", parts.get("BYDAY", ""))
        if found and found[1] in nth and found[2] in _CODES:
            day = _DAYS[_CODES.index(found[2])].title()
            return f"every {nth[found[1]]} {day} of the month at {clock}"
        return rule
    days = parts.get("BYDAY", "").split(",")
    if days == _CODES[:5]:
        return f"every weekday at {clock}"
    if all(d in _CODES for d in days):
        return f"every {', '.join(_DAYS[_CODES.index(d)].title() for d in days)} at {clock}"
    return rule
