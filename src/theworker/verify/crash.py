"""C01: end the worker at each point of each kind of send, and count what the receiver holds.

One citizen per kind, so that no armed kill can be used up by another kind's work. The kinds run
side by side. Every takeover waits for a real lease to run out, so the points are shared out over
several worlds to keep the whole matrix short.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from theworker.contracts import SendKind
from theworker.verify.evidence import Book, Check
from theworker.verify.procs import Watched
from theworker.verify.proxy import Exchange
from theworker.verify.world import (
    DAY,
    ENGLISH_EXAM,
    ENGLISH_PF,
    HINDI_PF,
    LEASE_SECONDS,
    MEENA_EXAM,
    Agent,
    World,
    until,
)

POINTS = {
    "BEFORE_INTENT": "before the intent",
    "AFTER_INTENT": "after the intent",
    "AFTER_REQUEST_SENT": "after the request left",
    "AFTER_REPLY": "after the reply arrived",
    "AFTER_RECORD": "after the record",
}
KILLED = 137
FOLLOW_UPS = (3, 7, 14, 21, 28)


EARLY, LATE = tuple(POINTS)[:3], tuple(POINTS)[3:]
OFFICE_KINDS = (SendKind.FILE, SendKind.REFILE, SendKind.REMIND)
OTHER_KINDS = (SendKind.AMEND, SendKind.SKILL_REQUEST)


def _rows(kinds: Sequence[SendKind], points: Sequence[str]) -> dict[str, str]:
    return {
        f"C01 {k.value} {p}": f"{k.value}: worker killed {POINTS[p]}, one record at the receiver"
        for k in kinds
        for p in points
    }


ROWS_OFFICE_EARLY = _rows(OFFICE_KINDS, EARLY)
ROWS_OFFICE_LATE = _rows(OFFICE_KINDS, LATE)
ROWS_OTHER_EARLY = _rows(OTHER_KINDS, EARLY)
ROWS_OTHER_LATE = _rows(OTHER_KINDS, LATE)


@dataclass(frozen=True)
class Shot:
    """How to start one send, tell that it has settled, and count it where it arrives."""

    fire: Callable[[], None]
    settled: Callable[[], bool]
    count: Callable[[], int]
    receiver: str
    path: str


def shoot(c: Check, w: World, agent: Agent, kind: SendKind, point: str, shot: Shot) -> None:
    before, mark = shot.count(), len(w.tape.all())
    old = agent.worker_pid()
    with Watched(old) as worker:
        agent.post("/lab/kill", {"point": point, "kind": kind.value})
        shot.fire()
        gone = worker.wait_gone(30)
        code = worker.exit_code()
    c.need(gone, f"the worker process {old} is gone")
    unknown = code is None and sys.platform != "win32"  # only Windows tells a non-parent
    c.need(code == KILLED or unknown, f"it ended by the armed kill, not otherwise ({code})")
    new = agent.new_worker(old)
    c.need(new != old, "another process took over")
    until(shot.settled, f"{kind.value} to settle after {point}", LEASE_SECONDS + 40)
    time.sleep(1.5)  # a second copy would come from the next step, not from this one
    after = shot.count()
    c.need(after - before == 1, f"exactly one new record at the receiver, not {after - before}")
    # Others file at the same time: only what this citizen's agent sent counts here.
    since = [e for e in w.tape.product(shot.receiver) if e.seq >= mark and _from(w, agent, e)]
    mine = [e for e in since if e.method == "POST" and shot.path in e.path]
    keys = {e.key or e.body.decode() for e in mine}
    c.need(len(keys) == 1, f"every try used one key, not {len(keys)}")
    looked = [e for e in since if e.path.startswith("/sends/")]
    if len(mine) > 1 and kind is not SendKind.SKILL_REQUEST:
        between = [e for e in looked if mine[0].seq < e.seq < mine[-1].seq]
        c.need(bool(between), "it looked the key up before it sent again")
    c.saw(
        f"pid {old} exit {code}, then pid {new}; records {before}→{after};"
        f" requests with the key {len(mine)}, lookups {len(looked)}"
    )


def _from(w: World, agent: Agent, e: Exchange) -> bool:
    token = w.stack.config["agents"][agent.citizen]["office_token"]
    return e.part != "office" or e.headers.get("authorization") == f"Bearer {token}"


def each_point(
    book: Book,
    w: World,
    agent: Agent,
    kind: SendKind,
    points: Sequence[str],
    load: Callable[[int], Shot],
) -> None:
    for number, point in enumerate(points):
        with book.check(f"C01 {kind.value} {point}", w.brain) as c:
            shoot(c, w, agent, kind, point, load(number))


def granted(agent: Agent, case_id: str, count: Callable[[], int], path: str) -> Shot:
    approval = agent.case(case_id)["approval"]
    return Shot(
        fire=lambda: void(agent.grant(approval)),
        settled=lambda: agent.case(case_id)["state"] == "FILED",
        count=count,
        receiver="office",
        path=path,
    )


def void(_: object) -> None:
    return None


def together(*jobs: Callable[[], None]) -> None:
    with ThreadPoolExecutor(len(jobs)) as pool:
        for done in [pool.submit(j) for j in jobs]:
            done.result()


def run_office_early(book: Book, w: World) -> None:
    _office_kinds(book, w, EARLY)


def run_office_late(book: Book, w: World) -> None:
    _office_kinds(book, w, LATE)


def run_other_early(book: Book, w: World) -> None:
    _other_kinds(book, w, EARLY)


def run_other_late(book: Book, w: World) -> None:
    _other_kinds(book, w, LATE)


def _office_kinds(book: Book, w: World, points: Sequence[str]) -> None:
    for agent in (w.asha, w.ravi, w.meena):
        agent.add_papers()

    def file(_: int) -> Shot:
        case = w.asha.draft(HINDI_PF)
        return granted(w.asha, case["case_id"], lambda: w.filings_of("asha"), "/filings")

    def refile(_: int) -> Shot:
        case = w.ravi.file(ENGLISH_PF)
        w.officer.follow_draft(case["filing_id"])
        w.ravi.wait_event(case["case_id"], "REFUSED")
        w.ravi.wait(case["case_id"], "AWAITING_APPROVAL")
        return granted(w.ravi, case["case_id"], lambda: w.filings_of("ravi"), "/filings")

    watched = w.meena.file(MEENA_EXAM)["case_id"]
    days = [b - a for a, b in zip((0, *FOLLOW_UPS), FOLLOW_UPS, strict=False)]

    def remind(number: int) -> Shot:
        # Only her own calendar moves, so that nobody else's approval runs out meanwhile.
        seconds = days[number] * DAY + (60 if number == 0 else 0)
        return Shot(
            fire=lambda: void(w.meena.post("/lab/clock", {"advance_seconds": seconds})),
            settled=lambda: w.meena.codes(watched).count("REMINDED") == number + 1,
            count=lambda: w.reminders_of("meena"),
            receiver="office",
            path="/reminders",
        )

    together(
        lambda: each_point(book, w, w.asha, SendKind.FILE, points, file),
        lambda: each_point(book, w, w.ravi, SendKind.REFILE, points, refile),
        lambda: each_point(book, w, w.meena, SendKind.REMIND, points, remind),
    )


def _other_kinds(book: Book, w: World, points: Sequence[str]) -> None:
    w.ravi.add_papers()
    w.asha.add_papers()
    # Asha has something to share, so that a repeated answer could be stored twice.
    skill_id = publish_from_refusal(w, w.asha)
    filed = [w.ravi.file(ENGLISH_EXAM)["case_id"] for _ in points]
    w.officer.post("/lab/rule-change")
    for case_id in filed:
        w.ravi.wait(case_id, "AWAITING_APPROVAL")

    def amend(number: int) -> Shot:
        return granted(w.ravi, filed[number], lambda: w.filings_of("ravi"), "/amendments")

    def ask(_: int) -> Shot:
        known = len(w.meena.get("/peers/requests"))

        def settled() -> bool:
            asked = w.meena.get("/peers/requests")
            held = [x["skill"]["skill_id"] for x in w.meena.get("/skills")]
            answered = all(r["status"] == "ANSWERED" for r in asked)
            return len(asked) == known + 1 and answered and held == [skill_id]

        body = {"peer": "asha", "task": "PF_WITHDRAWAL"}
        return Shot(
            fire=lambda: void(w.meena.post("/peers/request-skill", body)),
            settled=settled,
            count=lambda: int(w.one("agent_asha", "SELECT count(*) FROM peer_log")),
            receiver="asha",
            path="/peer/skill-requests",
        )

    def requests() -> None:
        each_point(book, w, w.meena, SendKind.SKILL_REQUEST, points, ask)

    together(lambda: each_point(book, w, w.ravi, SendKind.AMEND, points, amend), requests)


def publish_from_refusal(w: World, agent: Agent) -> str:
    """The short way to a supported, public skill: refused, fixed, accepted, published."""
    case = agent.file(HINDI_PF)
    w.officer.follow_draft(case["filing_id"])
    agent.wait_event(case["case_id"], "REFUSED")
    case = agent.wait(case["case_id"], "AWAITING_APPROVAL")
    [activate] = agent.pending("ACTIVATE_SKILL")
    agent.grant(activate)
    agent.grant(case["approval"])
    case = agent.wait(case["case_id"], "FILED")
    w.officer.follow_draft(case["filing_id"])
    agent.wait(case["case_id"], "DONE")
    skill_id = str(activate["skill_id"])
    agent.wait_skill(skill_id, "supported")
    agent.grant(agent.post(f"/skills/{skill_id}/publish"))
    return skill_id
