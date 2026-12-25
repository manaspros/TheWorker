"""Files, quotes, findings, stored text and search, without any model."""

from __future__ import annotations

import os
import subprocess
import sys
import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.context import search, verify
from theworker_harness.context.blobs import Blobs
from theworker_harness.context.findings import Findings
from theworker_harness.context.look import look_tools, outcome
from theworker_harness.context.tools import context_tools, notes
from theworker_harness.context.workspace import list_paths, read_text
from theworker_harness.home import Home
from theworker_harness.native.files import file_tools
from theworker_harness.types import ToolContext, ToolError, ToolSpec


def by_name(tools: list[ToolSpec]) -> dict[str, ToolSpec]:
    return {t.name: t for t in tools}


def link_folder(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def claim(quote: str, line: int = 5, path: str = "src/net.py", **more: object) -> dict[str, object]:
    return {
        "status": "found",
        "answer": "41 seconds",
        "evidence": [{"path": path, "line": line, "quote": quote}],
        **more,
    }


def test_HX02_a_quote_that_is_not_in_the_file_is_refused(home: Home, ctx: ToolContext) -> None:
    findings = Findings(home.db)
    for wrong in ("TIMEOUT_SECONDS = 42", "TIMEOUT_SECONDS = 41\nRETRIES = 7", "41", ""):
        with pytest.raises(ToolError):
            findings.report(ctx, "q", claim(wrong), ["a", "b"])
    good = {"path": "src/net.py", "line": 4, "quote": "RETRIES = 7"}
    bad = {"path": "src/net.py", "line": 5, "quote": "TIMEOUT_SECONDS = 99"}
    with pytest.raises(ToolError):
        findings.report(ctx, "q", {**claim(""), "evidence": [good, bad]}, ["a", "b"])
    with pytest.raises(ToolError):
        findings.report(ctx, "q", {**claim(""), "evidence": []}, ["a", "b"])
    assert home.db.read().execute("SELECT count(*) FROM findings").fetchone()[0] == 0


def test_HX02_line_numbers_come_from_the_file_not_from_the_model(
    home: Home, ctx: ToolContext
) -> None:
    finding = Findings(home.db).report(ctx, "q", claim("  TIMEOUT_SECONDS = 41  ", 99), ["a"])
    evidence = finding.evidence[0]
    assert (evidence.start, evidence.end, evidence.quote) == (5, 5, "TIMEOUT_SECONDS = 41")
    assert verify.check(evidence, ctx.workspace) == "ok"
    assert verify.check(evidence.model_copy(update={"quote": "x"}), ctx.workspace) == "wrong"

    (ctx.workspace / "twice.txt").write_text("same line\nother\nsame line\n", "utf-8")
    with pytest.raises(ToolError, match="several lines"):
        verify.prove(ctx.workspace, "twice.txt", 2, "same line")
    assert verify.prove(ctx.workspace, "twice.txt", 3, "same line").start == 3


def test_HX02_evidence_outside_the_workspace_or_in_a_secret_file_is_refused(
    home: Home, ctx: ToolContext
) -> None:
    (ctx.workspace.parent / "outside.txt").write_text("TIMEOUT_SECONDS = 41\n", "utf-8")
    (ctx.workspace / ".env").write_text("TOKEN=abcdef\n", "utf-8")
    for path, quote in (("../outside.txt", "TIMEOUT_SECONDS = 41"), (".env", "TOKEN=abcdef")):
        with pytest.raises(ToolError):
            Findings(home.db).report(ctx, "q", claim(quote, 1, path), ["a"])


def test_HX03_a_finding_goes_stale_when_its_file_changes(home: Home, ctx: ToolContext) -> None:
    findings = Findings(home.db)
    question = "What is the timeout?"
    made = findings.report(ctx, question, claim("TIMEOUT_SECONDS = 41"), ["a"])
    assert findings.answering(ctx.owner, ctx.workspace, "what is the timeout") is not None
    assert [f.id for f in findings.current(ctx.owner, ctx.workspace)] == [made.id]

    # The quoted line still stands, but the file is another one now.
    with (ctx.workspace / "src" / "net.py").open("a", encoding="utf-8") as file:
        file.write("TIMEOUT_SECONDS = 5\n")
    again = findings.get(ctx.owner, ctx.workspace, made.id)
    assert again is not None
    assert again.stale
    assert findings.answering(ctx.owner, ctx.workspace, question) is None
    assert findings.current(ctx.owner, ctx.workspace) == []
    assert "STALE" in by_name(context_tools(home))["recall"].handler(ctx, {"id": made.id})


def test_HX03_absent_holds_only_while_the_folder_is_the_same(home: Home, ctx: ToolContext) -> None:
    findings = Findings(home.db)
    absent = {"status": "absent", "answer": "There is no proxy setting."}
    with pytest.raises(ToolError, match="two different ways"):
        findings.report(ctx, "Is there a proxy?", absent, ["text 'proxy'"])
    findings.report(ctx, "Is there a proxy?", absent, ["text 'proxy'", "text 'gateway'"])
    assert findings.answering(ctx.owner, ctx.workspace, "Is there a proxy?") is not None
    (ctx.workspace / "proxy.ini").write_text("proxy = yes\n", "utf-8")
    assert findings.answering(ctx.owner, ctx.workspace, "Is there a proxy?") is None


def test_HX06_recall_returns_the_original_text_to_its_owner_only(
    home: Home, ctx: ToolContext
) -> None:
    text = "पहली पंक्ति\r\n\ttabs and \u2028 odd breaks\n" + "x" * 30_000 + "END"
    blob_id = Blobs(home.db).put(ctx.owner, ctx.scope, "find", {}, text)
    recall = by_name(context_tools(home))["recall"].handler
    got, start = "", 0
    while start < len(text):
        page = recall(ctx, {"id": blob_id[:16], "start": start}).split("\n", 1)[1]
        got += page
        start += len(page)
    assert got == text
    with pytest.raises(ToolError):
        recall(replace(ctx, owner="someone-else"), {"id": blob_id})
    with pytest.raises(ToolError):
        recall(ctx, {"id": "%"})


def test_text_that_is_not_from_files_stays_in_its_chat_or_task(
    home: Home, ctx: ToolContext
) -> None:
    """docs/CONNECTIONS.md, point 7: what a connected service answered goes nowhere else."""
    blobs = Blobs(home.db)
    recall = by_name(context_tools(home))["recall"].handler
    other = replace(ctx, task_id="t2")
    for tool in ("crm__find_customer", "ping", "recall", "note"):
        blob_id = blobs.put(ctx.owner, ctx.scope, tool, {}, f"Customer 7 owes 300, says {tool}.")
        for wanted in (blob_id, blob_id[:16]):
            assert "owes 300" in recall(ctx, {"id": wanted})
            with pytest.raises(ToolError, match="no stored text"):
                recall(other, {"id": wanted})
    assert "owes 300" not in recall(other, {})

    # The same words, read from a file by one task, are that file's and open to the owner.
    text = "Customer 7 owes 300, says crm__find_customer."
    blob_id = blobs.put(ctx.owner, "t3", "read_file", {"path": "a.txt"}, text)
    assert text in recall(other, {"id": blob_id})
    with pytest.raises(ToolError):
        recall(replace(other, owner="someone-else"), {"id": blob_id})


def test_notes_outlast_the_conversation(home: Home, ctx: ToolContext) -> None:
    tools = by_name(context_tools(home))
    tools["note"].handler(ctx, {"text": "We keep port 81 because of the old printer."})
    assert notes(home, ctx.owner, ctx.scope) == ["We keep port 81 because of the old printer."]
    assert "old printer" in tools["recall"].handler(ctx, {})
    assert notes(home, "someone-else", ctx.scope) == []


def test_paths_cannot_leave_the_workspace(ctx: ToolContext) -> None:
    outside = ctx.workspace.parent / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("private zebra", "utf-8")
    link_folder(ctx.workspace / "link", outside)
    tools = by_name(file_tools("workspace_write"))
    bad = [
        "../outside/secret.txt",
        "src/../../outside/secret.txt",
        "link/secret.txt",
        str(outside / "secret.txt"),
        "/etc/passwd",
        "//server/share/x.txt",
        "bad\0name",
    ]
    if os.name == "nt":
        bad += [r"..\outside\secret.txt", "C:secret.txt", r"\\server\share\x", "src/net.py:hidden"]
    for path in bad:
        for name, more in (
            ("read_file", {}),
            ("write_file", {"text": "changed"}),
            ("edit_file", {"old": "private", "new": "public"}),
        ):
            with pytest.raises(ToolError):
                tools[name].handler(ctx, {"path": path, **more})
    assert (outside / "secret.txt").read_text("utf-8") == "private zebra"
    assert "link" not in tools["list_files"].handler(ctx, {})
    assert "private" not in tools["search_text"].handler(ctx, {"pattern": "private"})
    assert all("private" not in str(p) for p in search.rank(ctx.workspace, "private zebra"))


def test_secret_files_are_refused_under_every_name(ctx: ToolContext) -> None:
    (ctx.workspace / ".env").write_text("KEY=topsecret\n", "utf-8")
    (ctx.workspace / ".env.example").write_text("KEY=\n", "utf-8")
    (ctx.workspace / ".git").mkdir()
    (ctx.workspace / ".git" / "config").write_text("topsecret\n", "utf-8")
    tools = by_name(file_tools("workspace_write"))
    names = [".env", ".ENV", "src/../.env", ".git/config", ".env.local", "deploy.pem", ".ssh/x"]
    if os.name == "nt":
        names += [".env.", ".env ", ".env::$DATA"]
    for name in names:
        for tool, more in (("read_file", {}), ("write_file", {"text": "x"})):
            with pytest.raises(ToolError):
                tools[tool].handler(ctx, {"path": name, **more})
    assert tools["search_text"].handler(ctx, {"pattern": "topsecret"}) == "No line matches."
    assert "KEY=" in tools["read_file"].handler(ctx, {"path": ".env.example"})
    listed = [path for path, _ in list_paths(ctx.workspace)]
    assert ".env.example" in listed
    assert not {".env", ".git/config"} & set(listed)


def test_editing_needs_one_exact_match_and_keeps_line_ends(ctx: ToolContext) -> None:
    edit = by_name(file_tools("workspace_write"))["edit_file"].handler
    file = ctx.workspace / "dos.txt"
    file.write_bytes(b"one\r\ntwo\r\ntwo\r\n")
    with pytest.raises(ToolError, match="2 times"):
        edit(ctx, {"path": "dos.txt", "old": "two", "new": "2"})
    with pytest.raises(ToolError, match="is not in"):
        edit(ctx, {"path": "dos.txt", "old": "three", "new": "3"})
    edit(ctx, {"path": "dos.txt", "old": "one\ntwo", "new": "1\n2"})
    assert file.read_bytes() == b"1\r\n2\r\ntwo\r\n"


def test_which_tools_exist_depends_on_the_access() -> None:
    def names(tools: list[ToolSpec]) -> set[str]:
        return {t.name for t in tools}

    reading = {"search_text", "read_file", "list_files"}
    assert names(file_tools("read_only", commands=True)) == reading
    assert names(file_tools("workspace_write")) == reading | {"write_file", "edit_file"}
    assert "run_command" in names(file_tools("workspace_write", commands=True))


def test_hindi_words_are_found_whole(home: Home, ctx: ToolContext) -> None:
    line = "पैसा निकलवाने के लिए फॉर्म 19 भरना ज़रूरी है।"
    (ctx.workspace / "docs" / "hindi.md").write_text(f"# सूचना\n\n{line}\n", "utf-8")
    (ctx.workspace / "docs" / "decoy.md").write_text("निकल गया। लव वन न।\n" * 5, "utf-8")
    assert "निकलवाने" in search.words("पैसा निकलवाने के लिए कौन सा फॉर्म?")
    assert search.rank(ctx.workspace, "निकलवाने")[0].path == "docs/hindi.md"
    # A fragment of the word is not the word.
    assert search.rank(ctx.workspace, "निकलव") == []
    # The same word typed with a separate nukta sign.
    typed = unicodedata.normalize("NFD", "ज़रूरी")
    assert [p.path for p in search.rank(ctx.workspace, typed)] == ["docs/hindi.md"]
    found = Findings(home.db).report(
        ctx, "कौन सा फॉर्म?", claim(line, 3, "docs/hindi.md", answer="फॉर्म 19"), ["a"]
    )
    assert found.evidence[0].quote == line


def test_ranking_splits_names_and_follows_changes(ctx: ToolContext) -> None:
    assert search.rank(ctx.workspace, "Where is the http reply parsed?")[0].path == "src/app.py"
    assert search.rank(ctx.workspace, "How many seconds is the timeout?")[0].path == "src/net.py"
    (ctx.workspace / "src" / "net.py").unlink()
    (ctx.workspace / "new.py").write_text("walrus = 1\n", "utf-8")
    assert [p.path for p in search.rank(ctx.workspace, "TIMEOUT_SECONDS")] == []
    assert search.rank(ctx.workspace, "walrus")[0].path == "new.py"


def test_a_pattern_that_never_ends_is_stopped(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    (ctx.workspace / "long.txt").write_text("a" * 60 + "!\n", "utf-8")
    monkeypatch.setattr(search, "PATTERN_SECONDS", 2)
    with pytest.raises(ToolError, match="simpler"):
        search.grep(ctx.workspace, "(a+)+$")
    with pytest.raises(ToolError, match="not a valid"):
        search.grep(ctx.workspace, "(")


def test_search_with_repeats_gives_the_same_result_as_plain_search(ctx: ToolContext) -> None:
    hits, count = search.grep(ctx.workspace, r"TIMEOUT_\w+ = \d+", "*.py")
    assert (hits, count) == search.grep(ctx.workspace, "TIMEOUT_SECONDS = 41", "src/**")
    assert count == 1
    assert (hits[0].path, hits[0].line) == ("src/net.py", 5)


def test_long_files_are_read_in_parts(ctx: ToolContext) -> None:
    (ctx.workspace / "big.txt").write_text("\n".join(f"line {i}" for i in range(1, 1001)), "utf-8")
    read = by_name(look_tools())["read_file"].handler
    first = read(ctx, {"path": "big.txt"})
    assert first.startswith("big.txt, lines 1-400 of 1000. Continue with start=401")
    assert read(ctx, {"path": "big.txt", "start": 999}).endswith("999\tline 999\n1000\tline 1000")
    assert len(read_text(ctx.workspace, "big.txt").lines) == 1000


def test_a_look_is_summed_up_by_what_came_back(ctx: ToolContext, repo: Path) -> None:
    (repo / "docs" / "long.md").write_text("word\n" * 900, "utf-8")
    tools = {tool.name: tool for tool in look_tools()}

    def look(name: str, **args: Any) -> str:
        return outcome(name, args, tools[name].handler(ctx, args), True)

    assert look("search_text", pattern="TIMEOUT") == "search_text 'TIMEOUT': 1 match"
    assert look("search_text", pattern="absent", glob="*.py") == (
        "search_text 'absent' in *.py: 0 matches"
    )
    assert look("search_text", pattern="word") == "search_text 'word': 900 matches"
    assert look("read_file", path="docs/guide.md") == "read_file docs/guide.md: 3 lines"
    assert look("read_file", path="docs/long.md") == ("read_file docs/long.md: lines 1-400 of 900")
    assert look("list_files") == "list_files: 4 files"
    assert look("list_files", glob="*.none") == "list_files *.none: 0 files"
    failed = outcome("read_file", {"path": "gone.py"}, "There is no file 'gone.py'.", False)
    assert failed == "read_file gone.py: it failed"
