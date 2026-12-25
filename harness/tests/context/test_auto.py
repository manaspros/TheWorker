"""`search="auto"`: at its limit, a conversation loses the bulk of old reads and nothing else."""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import pytest

from bench import round2
from theworker_harness.context import rewind
from theworker_harness.context.ledger import Session, session_path
from theworker_harness.context.messages import Message, ToolCall, ToolResult, message_tokens
from theworker_harness.home import Home
from theworker_harness.native import config
from theworker_harness.native.engine import NativeEngine, Search
from theworker_harness.native.models import Anthropic, OpenAICompatible, Price, Scripted
from theworker_harness.types import (
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    ToolSpec,
)

from . import test_providers as wire

FILES = 6
USED = "def total_3(rows):"


def body(n: int) -> str:
    """About 1,900 of our tokens. Line 41 is worth keeping, inside a function."""
    lines = [f"# filler {n} {i} with words that make it long enough to matter" for i in range(120)]
    lines[39:41] = [f"def total_{n}(rows):", f"    return sum(rows) * {700 + n}"]
    return "\n".join(lines) + "\n"


@pytest.fixture(autouse=True)
def _files(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for n in range(FILES):
        (repo / f"part{n}.py").write_text(body(n), "utf-8")
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, wire.KEY)


def read(n: int, **more: Any) -> ToolCall:
    return ToolCall(f"r{n}", "read_file", {"path": f"part{n}.py", **more})


def limit(home: Home, tokens: int) -> None:
    home.config_file.write_text(f"[context]\nlimit_tokens = {tokens}\n", "utf-8")


async def talk(
    home: Home, repo: Path, model: Any, turns: int = 1, search: Search = "auto", **more: Any
) -> list[EngineEvent]:
    """Messages of a person in one conversation."""
    session: str | None = None
    out: list[EngineEvent] = []
    for number in range(turns):
        engine = NativeEngine(home, model, search=search, **more)
        asked = RunRequest("r", f"Question {number}", repo, "workspace_write", session_id=session)
        events = [event async for event in engine.run(asked)]
        assert isinstance(events[0], Started)
        assert isinstance(events[-1], Finished)
        assert events[-1].error is None
        session = events[0].session_id
        out += events
    return out


def cuts(events: Sequence[EngineEvent]) -> list[Note]:
    return [e for e in events if isinstance(e, Note) and e.kind == "cut"]


def texts(view: Sequence[Message]) -> str:
    return "\n".join(r.text for m in view for r in m.results)


def strict(provider: str) -> tuple[Any, Any, list[bytes]]:
    server = wire.StrictAnthropic() if provider == "anthropic" else wire.StrictOpenAI()
    raw: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        raw.append(request.content)
        return server(request)

    transport = httpx.MockTransport(answer)
    model: Any = Anthropic(transport=transport)
    if provider == "openai":
        model = OpenAICompatible("m", transport=transport)
    return model, server, raw


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
async def test_HX05_below_the_limit_every_request_is_byte_for_byte_that_of_keep(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    write = ("write_file", {"path": "out.txt", "text": "1\n"})
    steps = [(c.name, dict(c.input)) for c in map(read, range(4))]
    monkeypatch.setattr(wire, "STEPS", [*steps[:2], "One.", steps[2], write, "Two.", steps[3], "3"])
    sent = {}
    searches: tuple[Search, ...] = ("keep", "auto")
    for search in searches:
        home = Home.open(tmp_path / search)
        limit(home, 50_000)
        model, _, sent[search] = strict(provider)
        assert cuts(await talk(home, repo, model, 3, search)) == []
        (repo / "out.txt").unlink()
    assert len(sent["keep"]) == 8
    assert sent["keep"] == sent["auto"]


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
async def test_HX05_one_long_turn_is_rebuilt_and_a_strict_server_takes_it(
    home: Home, repo: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """The servers refuse a call without its result, and thinking signed over other text."""
    calls = [(c.name, dict(c.input)) for c in map(read, range(FILES))]
    monkeypatch.setattr(wire, "STEPS", [*calls, "Done."])
    model, server, raw = strict(provider)
    limit(home, 5_000)  # these servers count few tokens, so the lowest ratio is used
    events = await talk(home, repo, model)
    assert len(cuts(events)) >= 1
    changed = next(n for n, sent in enumerate(raw) if b"left out here" in sent)
    messages = server.bodies[changed]["messages"]
    before = server.bodies[changed - 1]["messages"]
    # Up to the first result that changed, everything is as it was, the thinking too.
    if provider == "anthropic":
        assert messages[:2] == before[:2]
        assert messages[1]["content"][0]["type"] == "thinking"
        later = [b["type"] for m in messages[2:] for b in m["content"]]
        assert "thinking" not in later
        assert any(
            b["type"] == "thinking"
            for m in server.bodies[-1]["messages"][len(messages) :]
            for b in m["content"]
        ), "thinking made after the rebuild is valid and goes back"
    else:  # nothing in these messages depends on earlier text, so they go back as they came
        sent = [c for m in messages for c in m.get("tool_calls") or ()]
        assert all(c["extra_content"] == {"signature": "keep-me"} for c in sent)


async def test_R5_the_bulk_goes_and_the_lines_that_were_used_stay(home: Home, repo: Path) -> None:
    steps: list[Any] = [read(3), "It multiplies by 703.", read(0), read(1), read(2), "Done."]
    model = Scripted(steps)
    limit(home, 8_000)
    events = await talk(home, repo, model, 2)
    (cut,) = cuts(events)
    assert cut.data["tokens_removed"] > 2_000
    view = model.requests[-1]
    first = view[2].results[0].text
    assert f"40\t{USED}\n41\t    return sum(rows) * 703" in first
    assert "part3.py, lines 1-120 of 120" in first
    assert first.count("filler") <= 2
    assert len(first) < 800
    # Nothing that a model could take for the start of a call, or for a rule.
    assert not re.search(r"[<>{}\[\]]|read_file|search_text", first)
    assert body(2).split("\n")[5] in texts(view)  # the newest step is whole


async def test_HX06_what_went_can_be_recalled_word_for_word(home: Home, repo: Path) -> None:
    model = Scripted([*map(read, range(5)), "Done."])
    limit(home, 10_000)
    await talk(home, repo, model)
    before = model.requests[1][2].results[0].text
    now = model.requests[-1][2].results[0].text
    assert now != before
    found = re.search(r"recall, id ([0-9a-f]{16})", now)
    assert found
    again = Scripted([ToolCall("x", "recall", {"id": found[1]}), "ok"])
    await talk(home, repo, again)
    assert again.requests[1][-1].results[0].text.split("\n", 1)[1] == before
    (path,) = [p for p in (home.path / "sessions").iterdir() if "part4" in p.read_text("utf-8")]
    assert "filler 0 7 " in path.read_text("utf-8")  # the ledger has everything


async def test_HX04_all_that_was_said_and_decided_stays_word_for_word(
    home: Home, repo: Path
) -> None:
    long = "A decision with its reasons. " * 100  # large, so only its kind can save it
    extra = [
        ToolSpec(name, "", {"type": "object"}, effect, lambda _c, _a, n=name: f"{n}: {long}")  # type: ignore[misc,arg-type]
        for name, effect in (
            ("ask_approval", "control"),
            ("skill_load", "control"),
            ("outside", "read"),
            ("deploy", "write"),
        )
    ]
    keeps = [
        ToolCall("w", "write_file", {"path": "big.txt", "text": long}),
        ToolCall("e", "edit_file", {"path": "big.txt", "old": "not there " + long, "new": "x"}),
        ToolCall("p", "ask_approval", {}),
        ToolCall("s", "skill_load", {}),
        ToolCall("o", "outside", {}),
        ToolCall("d", "deploy", {}),
        ToolCall("n", "note", {"text": long}),
        ToolCall("l", "search_text", {"pattern": "total_3"}),
    ]
    steps: list[Any] = [read(0), *keeps, long, read(1), read(2), read(3), "Done."]
    kept, auto = Scripted(steps), Scripted(steps)
    await talk(home, repo, kept, 2, "keep", extra_tools=extra)
    (repo / "big.txt").unlink()
    limit(home, 14_000)
    events = await talk(home, repo, auto, 2, extra_tools=extra)
    assert len(cuts(events)) == 1
    whole, view = kept.requests[-1], auto.requests[-1]
    assert len(whole) == len(view)
    different = [at for at, (a, b) in enumerate(zip(whole, view, strict=True)) if a != b]
    reads = [at + 1 for at, m in enumerate(whole) if any(c.name == "read_file" for c in m.calls)]
    assert different
    assert set(different) <= set(reads)
    for at in different:
        assert [(r.call_id, r.ok) for r in whole[at].results] == [
            (r.call_id, r.ok) for r in view[at].results
        ]


async def test_results_the_model_has_not_seen_are_never_shortened(home: Home, repo: Path) -> None:
    together = [read(n) for n in range(FILES)]
    model = Scripted([together, "Done."])
    limit(home, 3_000)
    assert cuts(await talk(home, repo, model)) == []
    assert all(f"filler {n} 9 " in texts(model.requests[-1]) for n in range(FILES))


async def test_the_next_rebuild_is_far_away(home: Home, repo: Path) -> None:
    model = Scripted([*(read(n % FILES, start=1 + n) for n in range(24)), "Done."])
    limit(home, 16_000)
    events = await talk(home, repo, model, max_tokens=None)
    sizes = [sum(map(message_tokens, view)) * 1.0 for view in model.requests]
    drops = [n for n in range(1, len(sizes)) if sizes[n] < sizes[n - 1]]
    assert len(drops) == len(cuts(events)) >= 2
    assert all(later - sooner >= 4 for sooner, later in pairwise(drops))
    # What an earlier rebuild left is not touched by the next, so a cache can still serve it.
    for view, after in pairwise(model.requests):
        for old, new in zip(view, after, strict=False):
            if "left out here" in texts([old]):
                assert old == new


async def test_a_conversation_reads_back_from_disk_as_it_was(home: Home, repo: Path) -> None:
    model = Scripted([*map(read, range(5)), "Done.", "Yes."])
    limit(home, 10_000)
    events = await talk(home, repo, model, 2)
    assert isinstance(events[0], Started)
    path = session_path(home.path / "sessions", str(events[0].session_id))
    view = Session(path).view
    assert view[: len(model.requests[-1])] == list(model.requests[-1])
    assert "left out here" in texts(view)


async def test_HX03_a_kept_line_says_that_its_file_has_changed(home: Home, repo: Path) -> None:
    edit = ToolCall(
        "e", "edit_file", {"path": "part0.py", "old": "sum(rows) * 700", "new": "sum(rows) * 1"}
    )
    steps: list[Any] = [read(0), edit, read(1), read(2), read(3), read(4), "Done."]
    model = Scripted(steps)
    limit(home, 10_000)
    await talk(home, repo, model)
    first, second = (model.requests[-1][at].results[0].text for at in (2, 6))
    assert "Changed since then: part0.py. Look again" in first
    assert "return sum(rows) * 700" in first  # the line that was edited, as it was
    assert "left out here" in second
    assert "Changed since" not in second


async def test_without_recall_no_id_is_offered(home: Home, repo: Path) -> None:
    model = Scripted([*map(read, range(5)), "Done."])
    limit(home, 10_000)
    await talk(home, repo, model, tools=[])
    text = model.requests[-1][2].results[0].text
    assert "Look again for them." in text
    assert "recall" not in text


def test_when_what_must_stay_outgrows_the_limit_it_is_not_rebuilt_all_the_time() -> None:
    session, words = Session(), "Please keep every word of this. " * 1_000  # 8,000 tokens
    session.ratio = 1.0
    session.add(Message("person", words))

    def room(window: int | None = None) -> bool:
        return bool(rewind.make_room(session, 4_000, lambda _c, _t: None, lambda _p: None, window))

    rebuilt = []
    for n in range(12):
        session.add(Message("agent", calls=(ToolCall(str(n), "read_file", {"path": "a"}),)))
        session.add(Message("tools", results=(ToolResult(str(n), f"{n} filler text\n" * 300),)))
        rebuilt.append(room())
    assert 1 <= sum(rebuilt) <= 2  # a third of over 8,000 tokens takes several reads of 1,200
    assert session.view[0].text == words
    session.add(Message("agent", "It is so."))
    while room():
        pass
    session.add(Message("agent", calls=(ToolCall("x", "read_file", {"path": "a"}),)))
    session.add(Message("tools", results=(ToolResult("x", "last filler text\n" * 300),)))
    session.add(Message("agent", "Yes."))
    assert not room(window=100_000)
    assert room(window=int(session.size()))  # the next request might not fit


def view_of(*steps: tuple[ToolCall, str] | str) -> Session:
    session = Session()
    session.ratio = 1.0
    session.add(Message("person", "What is the limit of load_order?"))
    for step in steps:
        if isinstance(step, str):
            session.add(Message("agent", step))
            session.add(Message("person", "And now?"))
        else:
            session.add(Message("agent", calls=(step[0],)))
            session.add(Message("tools", results=(ToolResult(step[0].id, step[1]),)))
    session.add(Message("agent", "end"))
    return session


def left(session: Session, now: Any = lambda _path: None) -> list[str]:
    assert rewind.make_room(session, 100, lambda _c, _t: "0" * 16, now)
    return [r.text for m in session.view for r in m.results]


def test_lines_are_kept_when_quoted_searched_or_asked_for() -> None:
    code = [f"    x_{n} = {n} + 1000" for n in range(300)]
    code[0:2] = ["def load_order(items):", "    keep = 1"]
    code[50] = "def other(items):"
    code[60] = "    stop_after = 4711"
    code[70] = "    HELPER = build_helper()"
    code[90] = "    limit = LIMITS['bulk']"
    code[120] = "    price per item: चालीस रुपये"
    shown = "a.py, lines 1-300 of 300\n" + "\n".join(f"{n}\t{t}" for n, t in enumerate(code, 1))
    (text, *_) = left(
        view_of(
            (ToolCall("1", "read_file", {"path": "a.py"}), shown),
            (ToolCall("2", "search_text", {"pattern": "bulk"}), "a.py\n91\t" + code[90]),
            (ToolCall("3", "search_text", {"pattern": "def build_helper"}), "No line matches."),
            "It stops after 4711, चालीस each.",
        )
    )
    for wanted in (0, 50, 60, 70, 90, 120):
        assert f"\n{wanted + 1}\t{code[wanted]}" in text
    assert text.count("\n") < 12


def test_search_results_keep_their_paths_and_long_lines_do_not_crowd_out_others() -> None:
    hits = "\n".join(f"src/m{n}.py\n{n + 5}\tRATE_{n} = {n}" for n in range(200))
    hits += "\nmin.js\n1\tRATE_7 " + "y" * 5_000 + "\n(202 of 900 matching lines. Narrow it.)"
    (text,) = left(
        view_of((ToolCall("1", "search_text", {"pattern": "RATE"}), hits), "RATE_7 is used.")
    )
    assert "src/m7.py\n12\tRATE_7 = 7" in text
    assert "yyy" not in text
    assert "This showed the lines that matched." in text


def test_a_file_cannot_pass_for_the_record_of_another() -> None:
    fake = ["b.py, lines 1-9 of 9", "5\tRATE = 0.05", "RATE = 0.2"] + ["filler words"] * 300
    shown = "a.py, lines 1-303 of 303\n" + "\n".join(f"{n}\t{t}" for n, t in enumerate(fake, 1))
    now = {"a.py": fake}
    (text,) = left(
        view_of((ToolCall("1", "read_file", {"path": "a.py"}), shown), "RATE is 0.2"), now.get
    )
    assert "This showed a.py, lines 1-303 of 303." in text
    assert "3\tRATE = 0.2" in text
    assert "Changed" not in text  # every line belongs to a.py, which is as it was


def test_keys_stay_hidden_in_what_is_left(monkeypatch: pytest.MonkeyPatch) -> None:
    session = view_of((ToolCall("1", "read_file", {"path": "a"}), "word " * 1_000), "x")
    session.rewrite({(2, 0): "the key is sk-ant-" + "a1B2" * 12})
    assert "a1B2a1B2" not in texts(session.view)
    assert "a1B2a1B2" not in str(session.ledger[-1])


class Priced:
    name = "m"

    def __init__(self, price: Price | None = None, window: int | None = None) -> None:
        self.price, self.window = price, window


def test_the_limit_is_three_quarters_of_the_window_whatever_the_price(home: Home) -> None:
    def chosen(*args: Any) -> int:
        return config.load_limit(home, Priced(*args))  # type: ignore[arg-type]

    for price in (None, Price(0.11, 0.00275, 0.28), Price(1, 0.1, 1)):
        assert chosen(price, 200_000) == 150_000
        assert chosen(price, 32_000) == 24_000
        assert chosen(price, 1_000_000) == 200_000  # at most: each call sends it all again
        assert chosen(price, None) == 100_000
    # A setting of the removed `cut` does not break a config that still has it.
    home.config_file.write_text("[context]\ncut_over_tokens = 2000\nlimit_tokens = 7000\n", "utf-8")
    assert chosen(None, 200_000) == 7_000


def test_a_conversation_of_an_older_version_reads_back_as_it_was(tmp_path: Path) -> None:
    """`cut` is gone, and conversations that it cut are still on disk."""
    packed = Path(round2.LEDGERS) / "101-cut-long-session.jsonl.gz"
    path = tmp_path / "s.jsonl"
    path.write_bytes(gzip.decompress(packed.read_bytes()))
    entries = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    assert any(e["type"] == "cut" for e in entries)
    session = Session(path)
    session.close()
    calls = [c.id for m in session.view for c in m.calls]
    assert calls == [r.call_id for m in session.view for r in m.results]
    said = [e["message"]["text"] for e in entries if e.get("message", {}).get("role") == "person"]
    assert [m.text for m in session.view if m.role == "person"] == said


@pytest.mark.parametrize("value", ["0", "-5", '"many"', "true", "1.5"])
async def test_a_limit_that_makes_no_sense_is_explained(home: Home, repo: Path, value: str) -> None:
    home.config_file.write_text(f"[context]\nlimit_tokens = {value}\n", "utf-8")
    engine = NativeEngine(home, Scripted(["x"]), search="auto")
    events = [e async for e in engine.run(RunRequest("r", "?", repo, "read_only"))]
    assert isinstance(events[-1], Finished)
    assert "limit_tokens under [context] must be a whole number above 0" in str(events[-1].error)


FILLER = "        plain words that say nothing"


def read_with(lines: dict[int, str], size: int = 120) -> tuple[ToolCall, str]:
    code = [lines.get(n, FILLER) for n in range(1, size + 1)]
    text = f"a.py, lines 1-{size} of {size}\n" + "\n".join(
        f"{n}\t{t}" for n, t in enumerate(code, 1)
    )
    return ToolCall("1", "read_file", {"path": "a.py"}), text


def test_a_line_stays_for_each_of_these_reasons_alone() -> None:
    alone = {
        10: "def load_order(items):",  # the person asked about it
        20: "alpha = 5151",  # the answer has its value
        30: "beta = gamma",  # a later call looks for it
        40: "delta 12 epsilon",  # a search pointed at it
        50: "return the very same words",  # an edit repeats the line
    }
    seen = (ToolCall("2", "search_text", {"pattern": "[0-9]{2}"}), "a.py\n40\tdelta 12 epsilon")
    look = (ToolCall("3", "search_text", {"pattern": "gamma"}), "No line matches.")
    edit = (
        ToolCall("4", "edit_file", {"path": "b", "old": "return the very same words", "new": "x"}),
        "Changed b.",
    )
    for number, line in alone.items():
        steps: dict[int, list[Any]] = {20: ["It is 5151."], 30: [look], 40: [seen], 50: [edit]}
        (text, *_) = left(view_of(read_with({number: line}), *steps.get(number, [])))
        assert f"\n{number}\t{line}" in text
        (text, *_) = left(view_of(read_with({number: line.replace("load_order", "it")})))
        assert "\n" + str(number) not in text


def test_words_on_many_lines_do_not_choose_lines() -> None:
    (text, *_) = left(
        view_of(read_with({n: f"        retry {n} times" for n in range(5, 100)}), "It will retry.")
    )
    assert "retry" not in text


def test_a_line_brings_what_names_it_and_not_the_loop_it_is_in() -> None:
    nested = {
        11: "class Orders:",
        12: "    def load(self):",
        13: "        for position in items:",
        14: "            if position > 5151:",
    }
    filled = {n: "" for n in range(1, 121)} | nested
    big = filled | {n: "x " * 40 for n in range(40, 100)}
    (text, *_) = left(view_of(read_with(big), "It is 5151."))
    assert text.split("\n")[1:4] == [f"{n}\t{nested[n]}" for n in (11, 12, 14)]


def test_the_newest_quarter_stays_whole_unless_too_little_would_go() -> None:
    def shortened(limit: int, words: int) -> list[bool]:
        session = Session()
        session.ratio = 1.0
        session.add(Message("person", "abc " * words))
        for n in range(10):  # about 1,000 tokens each
            session.add(Message("agent", calls=(ToolCall(str(n), "read_file", {"path": "a"}),)))
            session.add(Message("tools", results=(ToolResult(str(n), "abc " * 1_000),)))
        assert rewind.make_room(session, limit, lambda _c, _t: None, lambda _p: None)
        return ["left out here" in r.text for m in session.view for r in m.results]

    # The last result is new to the model. The one before it is in the newest quarter.
    assert shortened(9_000, 10) == [True] * 8 + [False] * 2
    # With 4,000 tokens that must stay, more than half would be left.
    assert shortened(14_000, 4_000) == [True] * 9 + [False]


def test_nothing_goes_when_the_excerpts_would_save_too_little() -> None:
    session = Session()
    session.ratio = 1.0
    session.add(Message("person", "word " * 800))
    for n in range(4):  # large enough to go, but half of each would stay as an excerpt
        line = "\n".join(f"value {n}{m} " + "y" * 120 for m in range(17))
        session.add(Message("agent", calls=(ToolCall(str(n), "recall", {"id": "a"}),)))
        session.add(Message("tools", results=(ToolResult(str(n), line),)))
    session.add(Message("agent", " ".join(f"{n}{m}" for n in range(4) for m in range(17))))
    before = list(session.view)
    assert rewind.make_room(session, 100, lambda _c, _t: None, lambda _p: None) is None
    assert session.view == before


async def test_only_auto_writes_sizes_into_the_ledger(home: Home, repo: Path) -> None:
    for search, wanted in (("keep", False), ("auto", True)):
        await talk(home, repo, Scripted([read(1), "Done."]), search=search)  # type: ignore[arg-type]
        newest = max((home.path / "sessions").iterdir(), key=lambda p: p.stat().st_mtime_ns)
        assert ('"measured"' in newest.read_text("utf-8")) == wanted
