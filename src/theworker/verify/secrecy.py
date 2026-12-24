"""F01, F02 and F04: read everything that crossed a boundary or was stored, and look for people."""

from __future__ import annotations

import json
from collections.abc import Iterable

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from theworker.demo.people import PEOPLE
from theworker.stack import CITIZENS
from theworker.verify import proof
from theworker.verify.evidence import Book, Check
from theworker.verify.privacy import (
    Leak,
    Secret,
    all_secrets,
    foreign,
    given_names,
    search,
)
from theworker.verify.proxy import Exchange
from theworker.verify.world import World

ROWS = {
    "F01a": "No private value in any public profile, public route or peer message",
    "F01b": "No private value and no token in the logs or the spending ledger",
    "F01c": "No private value of one person in another agent's database",
    "F02a": "The office received only approved payloads, and nothing from other papers",
    "F02b": "No agent received the officer's internal note",
    "F04": "No database role can connect to another part's database",
}


def run(book: Book, w: World, note: str) -> None:
    with book.check("F01a", w.brain) as c:
        public_traffic(c, w)
    with book.check("F01b", w.brain) as c:
        logs_and_ledger(c, w)
    with book.check("F01c", w.brain) as c:
        other_databases(c, w)
    with book.check("F02a", w.brain) as c:
        office_received(c, w)
    with book.check("F02b", w.brain) as c:
        officer_note(c, w, note)
    with book.check("F04", w.brain) as c:
        roles(c, w)


def _everything() -> list[Secret]:
    return [s for found in all_secrets().values() for s in found]


def _tokens(w: World) -> dict[str, str]:
    """Things that let someone act as somebody else. Only their names are ever printed."""
    config = w.stack.config
    found = {"officer token": config["office"]["tokens"]["officer"]}
    found["clerk token"] = config["office"]["tokens"]["clerk"]
    found["office key"] = config["office"]["secret_key"]
    for citizen in CITIZENS:
        agent = config["agents"][citizen]
        found |= {
            f"{citizen} {k}": agent[k] for k in ("owner_token", "office_token", "signing_secret")
        }
    for name, url in config["databases"].items():
        found[f"{name} password"] = str(conninfo_to_dict(url)["password"])
    return found


def _report(c: Check, leaks: Iterable[Leak], claim: str) -> None:
    found = sorted({str(leak) for leak in leaks})
    c.need(not found, claim if not found else f"{claim}; found {'; '.join(found[:6])}")


def _shown(e: Exchange) -> str:
    """What the two sides of one exchange could read. Our own request is not the product's."""
    asked = "" if e.ours else f"{e.path}\n{json.dumps(e.headers)}\n{_text(e.body)}"
    return f"{asked}\n{_text(e.reply.body) if e.reply else ''}"


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", "replace")


def public_traffic(c: Check, w: World) -> None:
    secrets = _everything() + [n for p in PEOPLE.values() for n in given_names(p)]
    for citizen in CITIZENS:  # so that a profile was certainly read, by a stranger
        w.public[citizen].get("/public/profile")
    crossed = [e for e in w.tape.all() if e.public]
    leaks: list[Leak] = []
    for e in crossed:
        where = f"{e.part} {e.method} {e.path.partition('?')[0]}"
        leaks += search(_shown(e), secrets, where)
        shown = _shown(e)
        leaks += [Leak(n, "secret", where) for n, t in _tokens(w).items() if t in shown]
    peer = sum(e.path.startswith("/peer/") for e in crossed)
    profiles = sum(e.path.startswith("/public/profile") for e in crossed)
    size = sum(len(_shown(e)) for e in crossed)
    c.need(profiles > 0, "at least one profile was read")
    _report(c, leaks, f"none of {len(secrets)} private values crossed")
    c.saw(
        f"{len(crossed)} exchanges read ({profiles} profiles, {peer} peer requests, {size} bytes)"
        f" for {len(secrets)} values, {sum(len(s.spellings) for s in secrets)} spellings"
    )


def logs_and_ledger(c: Check, w: World) -> None:
    secrets = _everything()
    logs, ledger = w.logs(), w.dump("ops")
    leaks = [x for name, text in (logs | ledger).items() for x in search(text, secrets, name)]
    for name, text in (logs | ledger).items():
        leaks += [Leak(n, "secret", name) for n, t in _tokens(w).items() if t in text]
    lines = sum(t.count("\n") for t in logs.values())
    entries = len(ledger["ledger"].splitlines())
    c.need(lines > 0 and entries > 0, "there are logs and ledger entries to read")
    _report(c, leaks, "no private value or token was written")
    c.saw(f"{len(logs)} log files with {lines} lines, {entries} ledger entries")


def other_databases(c: Check, w: World) -> None:
    secrets = all_secrets()
    leaks: list[Leak] = []
    sizes = []
    for citizen in CITIZENS:
        dump = w.dump(f"agent_{citizen}")
        for table, text in dump.items():
            leaks += search(text, foreign(secrets, citizen), f"agent_{citizen}.{table}")
        sizes.append(f"{citizen} {len(dump)} tables, {sum(map(len, dump.values()))} characters")
    own = search(w.dump("agent_asha")["papers"], secrets["asha"], "papers")
    c.need(bool(own), "the search does find Asha's values in her own database")
    _report(c, leaks, "nobody else's values are in an agent's database")
    c.saw(f"{'; '.join(sizes)}; control: {len(own)} of Asha's own values found in her own")


def office_received(c: Check, w: World) -> None:
    approved: dict[str, str] = {}
    shown = ""
    for citizen in CITIZENS:
        for a in w.agents[citizen].get("/approvals"):
            if a["action"] in ("FILE", "REFILE", "AMEND") and a["status"] == "CONSUMED":
                approved[a["approval_id"]] = a["payload_hash"]
                shown += json.dumps(a["preview"], ensure_ascii=False) + "\n"
    posts = [e for e in w.tape.product("office", "POST") if "/reminders" not in e.path]
    for e in posts:
        same = approved.get(e.key) == proof.digest(json.loads(e.body))
        c.need(same, f"request {e.seq} carries the payload of the approval that is its key")
    c.need(bool(posts), "filings were sent")
    secrets = _everything()
    allowed = {(x.owner, x.label) for x in search(shown, secrets, "")}
    spoken = {s.value for s in secrets if (s.owner, s.label) in allowed}
    rest = [s for s in secrets if s.value not in spoken and not search(shown, [s], "")]
    leaks = [x for t, text in w.dump("office").items() for x in search(text, rest, f"office.{t}")]
    for e in w.tape.product("office"):
        leaks += search(f"{e.path}\n{_text(e.body)}", rest, f"request {e.method} {e.path}")
        c.need(b"%PDF" not in e.body and b"\xff\xd8\xff" not in e.body, "no file was sent")
    c.need(any("Account number" in s.label for s in rest), "a value from her bank proof is sought")
    _report(c, leaks, "the office has nothing that no approved payload shows")
    c.saw(
        f"{len(posts)} filing requests match {len(approved)} spent approvals; {len(rest)} values"
        " from the papers were in no approved payload and are nowhere at the office"
    )


def officer_note(c: Check, w: World, note: str) -> None:
    marker = note.split()[0]
    c.need(marker in w.dump("office")["decisions"], "the note is in the office's database")
    told = [e for e in w.tape.all() if e.reply and not (e.part == "office" and e.ours)]
    held = [e.path for e in told if marker in _text(e.reply.body if e.reply else b"")]
    c.need(not held, f"no reply to an agent or a citizen has it {held[:3]}")
    stored = [x for x in CITIZENS if any(marker in t for t in w.dump(f"agent_{x}").values())]
    c.need(not stored, f"no agent's database has it {stored}")
    c.need(not any(marker in t for t in w.logs().values()), "no log has it")
    c.saw(f"{len(told)} replies and 3 databases searched for the note's marker")


def roles(c: Check, w: World) -> None:
    urls = w.stack.config["databases"]
    refused = 0
    for mine, url in urls.items():
        with psycopg.connect(url, connect_timeout=10):
            pass  # the password is right, so a refusal below is about the database
        for other in urls:
            if other == mine:
                continue
            target = str(conninfo_to_dict(urls[other])["dbname"])
            try:
                with psycopg.connect(make_conninfo(url, dbname=target), connect_timeout=10):
                    c.need(False, f"{mine}'s role was let into {other}")
            except psycopg.OperationalError as error:
                denied = "permission denied for database" in str(error)
                refused += c.need(denied, f"{mine} to {other} is refused by permission")
    c.saw(f"{refused} of {len(urls) * (len(urls) - 1)} role and database pairs refused by Postgres")
