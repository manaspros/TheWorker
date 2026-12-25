"""Round 4 of the benchmark: the arms part only at the limit, and each remedy is a fair one."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Sequence
from dataclasses import asdict, replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from bench import round4
from bench.long import DEPENDENT, EDIT, INDEPENDENT, POINTS, build, check
from bench.round4 import ARMS, AUTO, CLEAR, KEEP, SUMMARY, Acting, Row, Shared, judge, play_all
from bench.run import CapReached, Purse
from theworker_harness.context.look import look_tools
from theworker_harness.context.messages import Message, ToolCall, ToolResult
from theworker_harness.native.models import Reply, Scripted
from theworker_harness.types import TextDelta, ToolSpec, Usage


async def test_HX08_the_arms_share_every_request_up_to_the_limit_and_all_cross_it() -> None:
    paid: list[tuple[str, tuple[Message, ...]]] = []

    class Seen(Acting):
        async def stream(
            self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
        ) -> AsyncGenerator[TextDelta | Reply, None]:
            paid.append((system, tuple(messages)))
            async for part in super().stream(system, messages, tools):
                yield part

    rows, stopped = await play_all(Seen, None, [1], kinds=[DEPENDENT, EDIT])
    assert stopped is None
    assert all(r.right == r.asked for r in rows)
    for kind in (DEPENDENT, EDIT):
        by = {a: [r for r in rows if (r.arm, r.kind) == (a, kind)] for a in ARMS}
        for arm in ARMS:
            assert (sum(r.rebuilds for r in by[arm]) > 0) == (arm != KEEP)
        assert max(r.largest_input for r in by[KEEP]) > round4.LIMIT
    calls = sum(r.calls for r in rows)
    assert len(paid) == calls - sum(r.shared for r in rows)
    assert len({json.dumps([s, repr(m)]) for s, m in paid}) == len(paid)  # nothing paid twice
    assert sum(r.shared for r in rows) >= 3 * 10


async def test_a_reply_is_shared_only_for_the_very_same_request() -> None:
    model = Scripted(["one", "two", "three"])
    shared = Shared(model)
    asked = [Message("person", "a")]
    first, known = await shared.reply("s", asked, ())
    assert not known
    assert await shared.reply("s", asked, ()) == (first, True)
    assert (await shared.reply("s", [Message("person", "b")], ()))[1] is False
    assert (await shared.reply("t", asked, ()))[1] is False
    assert len(model.requests) == 3


def remedied(kind: type[round4.AtLimit], steps: list[Any]) -> tuple[round4.AtLimit, Scripted]:
    model = Scripted(steps)
    return kind(Shared(model), 1_000), model


def looks(count: int, size: int = 800) -> list[Message]:
    out = [Message("person", "the question")]
    for n in range(count):
        out.append(Message("agent", calls=(ToolCall(str(n), "read_file", {"path": f"f{n}"}),)))
        out.append(Message("tools", results=(ToolResult(str(n), f"{n} " * (size // 2)),)))
    return out


async def test_clear_keeps_the_newest_results_and_acts_once() -> None:
    arm, model = remedied(round4.Clear, ["x", "y", "z"])
    talk = looks(8)
    async for _ in arm.stream("s", talk, ()):
        pass
    texts = [r.text for m in model.requests[0] for r in m.results]
    assert arm.rebuilds == 1
    assert texts[0] == "[Old tool result cleared]"
    assert texts[-1] == talk[-1].results[0].text
    assert 1 <= sum(t[0] != "[" for t in texts) <= 4
    before = model.requests[0]
    async for _ in arm.stream("s", [*talk, Message("agent", "x"), Message("person", "?")], ()):
        pass
    assert model.requests[1][: len(before)] == before  # so the cache is used


async def test_summary_keeps_the_newest_message_and_steps_word_for_word() -> None:
    arm, model = remedied(round4.Summary, ["The facts.", "x", "More facts.", "y"])
    talk = looks(8)
    async for _ in arm.stream("s", talk, ()):
        pass
    asked, view = model.requests
    assert asked == (*talk, Message("person", round4.SUMMARISE))
    assert "The facts." in view[0].text
    assert view[0].text.endswith("The newest message, word for word:\n\nthe question")
    assert view[1:] == tuple(talk[-len(view) + 1 :])
    assert view[1].role == "agent"
    # A second summary in the same turn keeps the question, and not the first summary with it.
    talk += looks(8)[1:]
    async for _ in arm.stream("s", talk, ()):
        pass
    assert model.requests[-1][0].text.count("The newest message") == 1
    assert model.requests[-1][0].text.endswith("the question")
    assert "The facts." not in model.requests[-1][0].text


async def test_a_summary_that_calls_a_tool_is_asked_for_again() -> None:
    arm, model = remedied(round4.Summary, [ToolCall("a", "read_file", {}), "The facts.", "x"])
    async for _ in arm.stream("s", looks(8), look_tools()):
        pass
    assert "The facts." in model.requests[-1][0].text
    assert len(arm.calls) == 3  # and it is paid for


async def test_one_step_larger_than_the_limit_is_not_summarised_again_and_again() -> None:
    """This went in a circle in the first run of round 4."""
    arm, model = remedied(round4.Summary, ["x", "The facts.", "y"])
    one, *many = looks(6)
    calls = tuple(c for m in many for c in m.calls)
    results = tuple(r for m in many for r in m.results)
    talk = [one, Message("agent", calls=calls), Message("tools", results=results)]
    async for _ in arm.stream("s", talk, ()):
        pass
    assert model.requests == [tuple(talk)]  # new to the model, and nothing else could go
    talk += [Message("agent", calls=(ToolCall("n", "note", {}),))]
    talk += [Message("tools", results=(ToolResult("n", "Noted."),))]
    async for _ in arm.stream("s", talk, ()):
        pass
    assert len(model.requests) == 3
    assert model.requests[-1][1:] == tuple(talk[-2:])


@pytest.mark.parametrize("seed", [*round4.SEEDS, 301])
def test_every_question_is_answered_by_the_files(tmp_path: Path, seed: int) -> None:
    tasks, job = build(tmp_path, seed)
    for kind in (INDEPENDENT, DEPENDENT):
        assert len(tasks[kind].stages) == 16
        for stage in tasks[kind].stages:
            if stage.path:
                text = (tmp_path / stage.path).read_text("utf-8")
                assert text.count(stage.quote) >= 1
                assert stage.answer in stage.quote or stage.answer in stage.path
    names = list(job.expected)
    for here, after in pairwise(names):
        assert job.expected[here]["PUBLISH_TO"] == job.expected[after]["CONSUME_FROM"]


def test_the_check_of_the_edit_task_sees_each_mistake(tmp_path: Path) -> None:
    _, job = build(tmp_path, 1)
    assert sum(check(tmp_path, job).values()) == 0
    names = list(job.expected)
    for name in names:
        w = job.expected[name]
        with (tmp_path / "services" / name / "config.py").open("a", encoding="utf-8") as file:
            file.write(
                f'REJECT_CODE = "{w["REJECT_CODE"]}"\nCOLLECT_LIMIT = {w["COLLECT_LIMIT"]}\n'
            )
    lines = [
        f"{n}: {w['REJECT_CODE']}, {w['COLLECT_LIMIT']}, {w['PAGE_SIZE']}"
        for n, w in job.expected.items()
    ]
    moved = tmp_path / "docs" / "moved.md"
    moved.write_text("\n".join([*lines, f"total: {job.total}"]) + "\n", "utf-8")
    assert sum(check(tmp_path, job).values()) == POINTS == 13

    moved.write_text("\n".join([*lines, f"total: {job.total + 1}"]), "utf-8")
    assert [k for k, good in check(tmp_path, job).items() if not good] == ["total"]
    moved.write_text("\n".join([lines[1], lines[0], *lines[2:], f"total: {job.total}"]), "utf-8")
    assert sum(check(tmp_path, job).values()) == POINTS - 2
    config = tmp_path / "services" / names[0] / "config.py"
    good = config.read_text("utf-8")
    for bad in (
        good.replace("PAGE_SIZE", "PAGES"),
        good + "def broken(:\n",
        good + "COLLECT_LIMIT = 0\n",
        good.replace('REJECT_CODE = "', "REJECT_CODE = str('") + "')",
    ):
        config.write_text(bad, "utf-8")
        assert not check(tmp_path, job)[f"settings of {names[0]}"]


def row(arm: str, right: int, rs: float) -> Row:
    return Row(1, arm, EDIT, 1, 100, right, "", "", "ok", 1, 0, 1, 0, 1, rs, 1, 0, 0.0, None)


@pytest.mark.parametrize(
    ("auto", "clear", "summary", "default"),
    [
        ((95, 1.0), (95, 1.0), (90, 0.5), AUTO),
        ((92, 1.0), (95, 1.0), (90, 0.5), AUTO),  # three fewer of a hundred is the margin
        ((91, 0.1), (95, 1.0), (90, 0.5), KEEP),
        ((99, 1.01), (95, 1.0), (90, 0.5), KEEP),
        ((95, 0.9), (95, 1.0), (95, 0.5), KEEP),  # of two equal rivals, the cheaper one counts
        ((95, 0.9), (90, 0.5), (96, 1.0), AUTO),
    ],
)
def test_the_rule_of_round_4(
    auto: tuple[int, float], clear: tuple[int, float], summary: tuple[int, float], default: str
) -> None:
    rows = [row(AUTO, *auto), row(CLEAR, *clear), row(SUMMARY, *summary), row(KEEP, 100, 0.01)]
    verdict = judge(rows)
    assert verdict.default == default
    assert any(f"{100 - auto[0]} answers of 100" in line for line in verdict.lines)


async def test_a_stop_by_the_cap_leaves_whole_seeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The purse is asked before each paid call, and a seed it stops is left out."""
    asked = 0

    async def refuse(self: Shared, *_: Any) -> tuple[Reply, bool]:
        nonlocal asked
        asked += 1
        if asked > 60:
            raise CapReached("no more")
        return Reply(Message("agent", "ANSWER: 1"), "end", Usage(1, 0, 1)), False

    monkeypatch.setattr(Shared, "reply", refuse)
    kept: list[Row] = []
    rows, stopped = await play_all(
        Acting, None, [1, 2], kinds=[INDEPENDENT], arms=[KEEP, CLEAR, AUTO], on_rows=kept.extend
    )
    assert stopped is not None
    assert "seed 2" in stopped
    assert {r.seed for r in rows} == {r.seed for r in kept} == {1}
    purse = Purse(tmp_path / "s.jsonl", 0.001)
    with pytest.raises(CapReached):
        purse.hold(1_000, 100)


def test_a_row_reads_back_as_it_was(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    some = replace(row(AUTO, 9, 0.5), error="नहीं")
    path.write_text(json.dumps(asdict(some)) + "\n", "utf-8")
    assert round4.load(path) == [some]
