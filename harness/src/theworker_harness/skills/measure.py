"""Does a skill help? Proven tasks are done again, with it and without (docs/SKILLS.md).

Each run gets a copy of the task's folder as it was before the task's first run, and a harness
of its own in a temporary place, so that nothing of the person's folder, tasks, saved scripts or
records of skills is touched. The same checks judge both. The copy is thrown away after each run.

A copy is not a wall: a check or an agent that names a full path reaches it. That is why a task
whose goal or checks name its folder is refused, as is one with full access.

Only a person starts this: it uses a model. What it costs is said first, and a limit stops it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..connect.person import is_a_run
from ..core import contracts, errors, pictures, tasks, tick, usage, work
from ..core.life import Task
from ..engines.process import clean_env, resolve_program
from ..engines.redact import Redactor
from ..home import LOCAL_OWNER, Home
from ..store.db import canonical, new_id, now
from ..store.locks import held
from ..types import CommandCheck, Engine, FileCheck, Limits
from . import copies, registry, verdict
from . import package as packages
from .package import SkillError

MOST_TASKS = 20
MOST_TIMES = 20
MOST_MODELS = 4
ASSUMED_TOKENS = 50_000  # for a run, where no earlier run of it says
ROOM = 3  # the limit is this many times the estimate, unless the person gives one
PURPOSE = "measuring skills"
_MODEL = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}(:[A-Za-z0-9][A-Za-z0-9._/:@-]{0,99})?")
_LOCK = "skill-measure"
_UNDO = re.compile(r"(?ms)^[ \t]*\[undo\][ \t]*$.*?(?=^[ \t]*\[|\Z)")


@dataclass(frozen=True)
class Work:
    """One proven task that can be done again."""

    task: str
    title: str
    start: str  # "picture", "commit" or "folder": where the copy comes from
    at: str  # the tree or commit
    repo: str  # where that is
    empty: tuple[str, ...]  # empty folders of the picture
    estimate: int  # tokens for one run
    assumed: bool


@dataclass(frozen=True)
class Plan:
    digest: str
    name: str
    version: str
    tasks: tuple[Work, ...]
    models: tuple[str, ...]
    times: int
    runs: int
    estimate: int  # tokens in all
    assumed: bool  # some of it is not from earlier runs
    limit: int
    mark: str  # what a yes is for


def load_engines(home: Home) -> Mapping[str, Engine]:
    """The engines as the person set them up, working in this home."""
    from ..core.controls import EngineControls
    from ..engines import registry as engines

    return engines.load(home, controls=EngineControls(home))


class _Ours(SkillError):
    """A reason in our own words, which may be kept: it names no path and quotes nothing."""


def need_person() -> None:
    if is_a_run():
        raise SkillError("A process of a run cannot do this. Only a person can.")


# --- Planning -------------------------------------------------------------------------------------


def plan(
    home: Home,
    ref: str,
    task_ids: Sequence[str],
    *,
    times: int = 3,
    models: Sequence[str] = (),
    limit: int | None = None,
) -> Plan:
    """How many runs it is and about what they use. Nothing is done again yet: only the checks are
    tried in a copy, as a check that passes before the run proves nothing."""
    need_person()
    skill = registry.show(home, ref)
    if problem := registry.unusable(skill):
        raise SkillError(f"{skill.name} cannot be measured: {problem}.")
    registry.stored(home, skill.digest)
    if not 1 <= len(task_ids) <= MOST_TASKS or len(set(task_ids)) != len(task_ids):
        raise SkillError(f"Name from 1 to {MOST_TASKS} tasks, each once, with --task.")
    if not 1 <= times <= MOST_TIMES:
        raise SkillError(f"--times is from 1 to {MOST_TIMES}.")
    if limit is not None and limit < 1:
        raise SkillError("The limit of tokens must be at least 1.")
    chosen = list(dict.fromkeys(models))
    if len(chosen) > MOST_MODELS or not all(_MODEL.fullmatch(m) for m in chosen):
        raise SkillError(f"A model is ENGINE or ENGINE:MODEL, at most {MOST_MODELS} of them.")
    found = [_work(home, ident) for ident in task_ids]
    if not chosen:
        chosen = list(dict.fromkeys(_model_of(home, w.task) for w in found))
        if len(chosen) > MOST_MODELS:
            raise SkillError("These tasks were done by too many models. Say which with --model.")
    _refuse_if_in_user_folder(skill.name, chosen)
    runs = len(found) * len(chosen) * times * 2
    estimate = sum(w.estimate for w in found) * len(chosen) * times * 2
    limit = limit or ROOM * estimate
    what = [skill.digest, [w.task for w in found], [w.at for w in found], chosen, times, limit]
    return Plan(
        digest=skill.digest,
        name=skill.name,
        version=skill.version,
        tasks=tuple(found),
        models=tuple(chosen),
        times=times,
        runs=runs,
        estimate=estimate,
        assumed=any(w.assumed for w in found),
        limit=limit,
        mark=hashlib.sha256(canonical(what).encode()).hexdigest(),
    )


def _work(home: Home, ident: str) -> Work:
    try:
        task = tasks.get(home, home.owner, ident)
    except errors.NotFound as error:
        raise SkillError(f"There is no task {ident!r}.") from error

    def refuse(why: str) -> SkillError:
        return SkillError(f"{task.id} cannot be measured: {why}.")

    conn = home.db.read()
    if (
        task.bot_id is not None
        or conn.execute("SELECT 1 FROM calls WHERE task_id = ?", (task.id,)).fetchone()
    ):
        raise refuse("it uses connections to other services, which a copy cannot stand in for")
    if task.access == "full":
        raise refuse("it had full access, so it would not stay in the copy")
    if task.parent_id is not None:
        raise refuse("it is a part of another task")
    if not task.contract.checks or not all(
        isinstance(c, CommandCheck | FileCheck) for c in task.contract.checks
    ):
        raise refuse("a command or a file did not decide alone whether it was done")
    if not conn.execute(
        "SELECT 1 FROM proofs WHERE task_id = ? AND passed = 1", (task.id,)
    ).fetchone():
        raise refuse("it was never proven")
    folder = task.workspace
    if not folder.is_dir():
        raise refuse("its folder does not exist any more")
    if _names_folder(task, folder):
        raise refuse("its goal or a check names the folder itself, so a copy would reach into it")
    start, at, repo, empty = _start_of(home, task)
    tokens, assumed = _estimate(home, task.id)
    found = Work(task.id, task.title, start, at, repo, empty, tokens, assumed)
    with copies.scratch(home) as place:
        _copy(home, found, task, place / "work")
        _refuse_if_done(home, task, place)
    return found


def _names_folder(task: Task, folder: Path) -> bool:
    said = [task.goal]
    for check in task.contract.checks:
        said += check.argv if isinstance(check, CommandCheck) else [check.path]  # type: ignore[union-attr]
    text = "\n".join(said).replace("\\", "/").casefold()
    return str(folder).replace("\\", "/").casefold() in text


def _refuse_if_done(home: Home, task: Task, place: Path) -> None:
    scratch = _open_scratch(home, place)
    try:
        copy = tasks.create(
            scratch,
            LOCAL_OWNER,
            task.goal,
            place / "work",
            access=task.access,
            contract=task.contract,
        )
        try:
            left = asyncio.run(
                contracts.problems_now(scratch, tasks.get(scratch, LOCAL_OWNER, copy))
            )
        except ValueError as error:
            why = Redactor().text(str(error))
            raise SkillError(f"{task.id} cannot be measured: {why}") from error
    finally:
        scratch.db.close()
    if not left:
        raise SkillError(
            f"{task.id} cannot be measured: its checks pass already before any run, so a pass"
            " afterwards would prove nothing."
        )


def _model_of(home: Home, task_id: str) -> str:
    row = (
        home.db.read()
        .execute(
            "SELECT r.engine, m.asked FROM proofs p JOIN runs r ON r.id = p.run_id"
            " LEFT JOIN run_models m ON m.run_id = r.id WHERE p.task_id = ? AND p.passed = 1"
            " AND r.engine NOT IN ('job','saved') ORDER BY p.rowid DESC LIMIT 1",
            (task_id,),
        )
        .fetchone()
    )
    if row is None:
        raise SkillError(f"No model proved {task_id}. Say which to use with --model.")
    return f"{row['engine']}:{row['asked']}" if row["asked"] else str(row["engine"])


def _estimate(home: Home, task_id: str) -> tuple[int, bool]:
    conn = home.db.read()
    for where, values in (("task_id = ?", (task_id,)), ("1", ())):
        rows = conn.execute(
            f"SELECT usage FROM runs WHERE {where} AND engine NOT IN ('job','saved')"  # noqa: S608
            " ORDER BY rowid DESC LIMIT 50",
            values,
        ).fetchall()
        spent = [usage._usage(r["usage"])[0] for r in rows]
        if spent := [n for n in spent if n > 0]:
            return sum(spent) // len(spent), where == "1"
    return ASSUMED_TOKENS, True


# --- The copy -------------------------------------------------------------------------------------


def _start_of(home: Home, task: Task) -> tuple[str, str, str, tuple[str, ...]]:
    """Where the folder as it was before the first run can be had: from the picture taken for
    `undo`, else from the commit it started at. Else the copy is of the folder as it is now."""
    folder = pictures.place(task.workspace)
    repo = pictures.repo_of(home, folder)
    if repo.is_dir():
        for entry in pictures.entries(repo):
            if entry.meta.get("task") == task.id and entry.meta.get("kind") == "run":
                empty = tuple(entry.meta.get("empty", ()))
                return "picture", entry.before.tree, str(repo), empty
    row = (
        home.db.read()
        .execute("SELECT commit_id FROM task_starts WHERE task_id = ?", (task.id,))
        .fetchone()
    )
    if row is not None and row["commit_id"]:
        return "commit", str(row["commit_id"]), str(folder), ()
    return "folder", "", str(folder), ()


def _copy(home: Home, found: Work, task: Task, target: Path) -> None:
    """The person's folder and repositories are only read."""
    target.mkdir()
    try:
        if found.start == "picture":
            index = target.parent / "index"
            repo = Path(found.repo)
            pictures.run(repo, "read-tree", found.at, index=index)
            pictures.run(repo, "checkout-index", "-a", "-f", work=target, index=index)
            index.unlink(missing_ok=True)
            for name in found.empty:
                if ".." not in name.split("/") and not os.path.isabs(name):
                    Path(pictures.long(target / name)).mkdir(parents=True, exist_ok=True)
        elif found.start == "commit":
            _from_commit(Path(found.repo), found.at, target)
        else:
            _from_folder(home, task.workspace, target)
    except (pictures.NoPicture, OSError, subprocess.SubprocessError) as error:
        raise SkillError(f"{task.id}: its folder could not be copied. {error}") from error


def _from_folder(home: Home, folder: Path, target: Path) -> None:
    """The files that a picture would hold: no links, no files that may hold keys, nothing that git
    ignores."""
    found = pictures.find(home, folder, pictures.settings(home))
    source = pictures.place(folder)
    for name in found.files:
        copied = Path(pictures.long(target / name))
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pictures.long(source / name), copied)
    for name in found.empty:
        Path(pictures.long(target / name)).mkdir(parents=True, exist_ok=True)


def _from_commit(folder: Path, commit: str, target: Path) -> None:
    """The files of the folder in that commit, read as objects: no filter or hook of the person
    runs."""

    def git(*args: str) -> bytes:
        env = clean_env(extra={"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"})
        command = [*resolve_program("git", env), "-C", str(folder), "-c", "core.fsmonitor=false"]
        done = subprocess.run(
            [*command, *args], env=env, capture_output=True, timeout=120, check=False
        )
        if done.returncode:
            raise SkillError(f"git could not {args[0]} in {folder}.")
        return done.stdout

    inside = git("rev-parse", "--show-prefix").decode("utf-8").strip().rstrip("/")
    listed = git("ls-tree", "-r", "-z", "--full-tree", f"{commit}:{inside}" if inside else commit)
    for entry in listed.split(b"\0"):
        if not entry:
            continue
        about, _, raw = entry.partition(b"\t")
        mode, _, blob = about.decode().split(" ")
        name = os.fsdecode(raw)
        if mode not in ("100644", "100755") or ".." in name.split("/") or os.path.isabs(name):
            continue
        copied = Path(pictures.long(target / name))
        copied.parent.mkdir(parents=True, exist_ok=True)
        copied.write_bytes(git("cat-file", "blob", blob))


def _open_scratch(home: Home, place: Path) -> Home:
    scratch = Home.open(place / "home")
    with contextlib.suppress(OSError):
        # The same engines, models and held commands, byte for byte.
        scratch.config_file.write_bytes(home.config_file.read_bytes())
    scratch.set_setting("undo.off", "1")  # a copy needs no pictures for undo
    return scratch


# --- The skill in the copy ------------------------------------------------------------------------


def _skill_folders(top: Path, name: str) -> list[Path]:
    """Where Claude Code or Codex would find a skill of this name in the folder, at any depth."""
    found = []
    for text in sorted(top.rglob("SKILL.md")):
        folder = text.parent
        skills, tool = folder.parent.name.casefold(), folder.parent.parent.name.casefold()
        if skills != "skills" or tool not in (".claude", ".agents"):
            continue
        head = text.read_bytes()[:4000].decode("utf-8", "replace")
        said = re.search(r"(?m)^name:[ \t]*[\"']?([A-Za-z0-9_-]+)", head)
        if folder.name.casefold() == name or (said and said[1].casefold() == name):
            found.append(folder)
    return found


def _set_skill(home: Home, work_folder: Path, digest: str, with_skill: bool) -> None:
    """A skill that the folder holds would reach the runs without it too. It is taken out of every
    copy, and the runs with it get the measured version in its place."""
    skill = registry.show(home, digest)
    package = registry.stored(home, digest)
    for folder in _skill_folders(work_folder, skill.name):
        shutil.rmtree(pictures.long(folder))
        if not with_skill:
            continue
        for path, data in package.files.items():
            if packages.is_script(path, data) and not skill.scripts_allowed:
                continue
            target = Path(pictures.long(folder / path))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def _refuse_if_in_user_folder(name: str, models: Sequence[str]) -> None:
    """What the person's own folder holds, a copy cannot take away from Claude Code or Codex."""
    for engine, tool in (("claude", ".claude"), ("codex", ".agents")):
        if not any(m.partition(":")[0] == engine for m in models):
            continue
        folder = Path.home() / tool / "skills"
        if folder.is_dir() and _skill_folders(Path.home() / tool, name):
            raise SkillError(
                f"{name} is placed in your user folder, where {engine} would read it in the runs"
                f" without it too. Take it away first: worker skills unplace {name} --for"
                f" {engine} --user"
            )


# --- Running --------------------------------------------------------------------------------------


def start(home: Home, made: Plan, *, say: Callable[[str], None] = lambda _: None) -> str:
    """Do the planned runs, in mixed order. Call it only after the person's yes to this plan."""
    need_person()
    try:
        with held(home.path / "locks" / _LOCK, 0):
            return _run_all(home, made, say)
    except TimeoutError as error:
        raise SkillError("A measurement is running already. One at a time.") from error


def _run_all(home: Home, made: Plan, say: Callable[[str], None]) -> str:
    if why := work.held(home):
        raise SkillError(why)
    # It may have been withdrawn or suspended since the yes.
    if problem := registry.unusable(registry.show(home, made.digest)):
        raise SkillError(f"{made.name} cannot be measured: {problem}.")
    copies.sweep(home)
    measure = new_id("measure")
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE skill_measures SET state = 'stopped', why = 'It was cut off.',"
            " ended_at = ? WHERE state = 'running'",
            (now(),),
        )
        tx.execute(
            "INSERT INTO skill_measures(id, owner, digest, state, planned, limit_tokens, made_at)"
            " VALUES (?,?,?,'running',?,?,?)",
            (measure, home.owner, made.digest, made.runs, made.limit, now()),
        )
    runs = [
        (item, model, pair, with_skill)
        for item in made.tasks
        for model in made.models
        for pair in range(made.times)
        for with_skill in (True, False)
    ]
    random.Random(measure).shuffle(runs)  # noqa: S311
    state, why, spent = "failed", "It was cut off.", 0
    try:
        for number, (item, model, pair, with_skill) in enumerate(runs, 1):
            if held_now := work.held(home):
                state, why = "stopped", held_now
                return measure
            if spent >= made.limit:
                state, why = "stopped", f"The limit of {made.limit:,} tokens was reached."
                return measure
            say(
                f"Run {number} of {len(runs)}: {item.task}, {model}, "
                f"{'with' if with_skill else 'without'} the skill."
            )
            done = _trial(home, made, item, model, with_skill, made.limit - spent)
            with home.db.tx() as tx:
                tx.execute(
                    "INSERT INTO skill_trials(measure_id, number, task_id, model, pair, with_skill,"
                    " passed, loaded, tokens, cached, reported, microusd, seconds, at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        measure,
                        number,
                        item.task,
                        model,
                        pair,
                        with_skill,
                        done.passed,
                        done.loaded,
                        done.tokens,
                        done.cached,
                        done.reported,
                        done.microusd,
                        done.seconds,
                        now(),
                    ),
                )
            # A count that the engine did not give is taken to be what was expected.
            spent += done.tokens if done.reported else max(done.tokens, item.estimate)
            if done.stop:
                state, why = "stopped", done.stop
                return measure
        state, why = "done", ""
    except _Ours as error:
        why = str(error)
        raise
    except SkillError:
        # The message can name a folder of the person, which `forget` could not find here.
        why = "It could not go on. Who started it was shown why."
        raise
    finally:
        with home.db.tx() as tx:
            tx.execute(
                "UPDATE skill_measures SET state = ?, why = ?, ended_at = ? WHERE id = ?",
                (state, why, now(), measure),
            )
    return measure


@dataclass(frozen=True)
class _Done:
    passed: bool | None
    loaded: bool = False
    tokens: int = 0
    cached: int = 0
    reported: bool = False
    microusd: int | None = None
    seconds: float = 0
    stop: str = ""  # why no further run should start


def _trial(home: Home, made: Plan, item: Work, model: str, with_skill: bool, left: int) -> _Done:
    task = tasks.get(home, home.owner, item.task)
    with copies.scratch(home) as place:
        _copy(home, item, task, place / "work")
        _set_skill(home, place / "work", made.digest, with_skill)
        # In a function of its own, so that nothing holds the copy's harness when it is removed.
        return _in_copy(home, made, task, model, with_skill, left, place)


def _in_copy(
    home: Home, made: Plan, task: Task, model: str, with_skill: bool, left: int, place: Path
) -> _Done:
    engine, _, named = model.partition(":")
    scratch = _open_scratch(home, place)
    try:
        if with_skill:
            _install(home, scratch, made.digest)
        engines = load_engines(scratch)
        found = engines.get(engine)
        if found is None or not found.probe().available:
            raise _Ours(f"The engine {engine} cannot run here now.")
        copy = tasks.create(
            scratch,
            LOCAL_OWNER,
            task.goal,
            place / "work",
            engine=engine,
            model=named or None,
            access=task.access,
            contract=task.contract,
            limits=Limits(
                max_attempts=1,
                max_turns=task.limits.max_turns,
                run_timeout_s=task.limits.run_timeout_s,
                max_tokens=max(left, 1),
            ),
            task_class=task.task_class,
        )
        began = time.monotonic()
        asyncio.run(tick.tick(scratch, engines, max_parallel=1))
        seconds = time.monotonic() - began
        return _outcome(scratch, copy, made.digest, model, seconds, left)
    finally:
        scratch.db.close()


def _outcome(
    scratch: Home, task_id: str, digest: str, model: str, seconds: float, left: int
) -> _Done:
    conn = scratch.db.read()
    if not conn.execute("SELECT 1 FROM runs").fetchone():
        return _Done(None, stop=f"No run started with {model}.")
    used = usage.load(scratch, None, datetime(1970, 1, 2, tzinfo=UTC))
    loaded = conn.execute("SELECT 1 FROM skill_uses WHERE digest = ?", (digest,)).fetchone()
    paused = conn.execute("SELECT 1 FROM engine_pauses").fetchone() is not None
    done = tasks.get(scratch, LOCAL_OWNER, task_id).status == "done"
    # A run that the limit cut did not get to show what it can.
    cut = not done and sum(r.tokens for r in used) >= left
    stop = f"The provider of {model} did not answer." if paused else ""
    if cut:
        stop = "The limit of tokens stopped a run. That run counts for nothing."
    return _Done(
        # Nor does a provider that did not answer say anything about the skill.
        passed=None if paused or cut else done,
        loaded=loaded is not None,
        tokens=sum(r.tokens for r in used),
        cached=sum(r.cached for r in used),
        reported=all(r.reported for r in used),
        microusd=None
        if any(r.microusd is None for r in used)
        else sum(r.microusd or 0 for r in used),
        seconds=round(seconds, 2),
        stop=stop,
    )


def _install(home: Home, scratch: Home, digest: str) -> None:
    """The measured skill alone, as approved."""
    skill = registry.show(home, digest)
    registry.add_package(scratch, registry.stored(home, digest), origin="local")
    registry.approve(scratch, digest)
    if skill.scripts_allowed:
        registry.allow_scripts(scratch, digest)


# --- What came of it ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Side:
    proven: int
    tokens: int  # on average for a run that reported them
    seconds: float


@dataclass(frozen=True)
class ByModel:
    model: str
    pairs: int  # of runs with and without that both count
    with_skill: Side
    without: Side
    loaded: int  # runs with the skill in which its text was read
    word: verdict.Word
    left_out: bool


@dataclass(frozen=True)
class Measurement:
    measure: str
    state: str
    why: str
    planned: int
    done: int
    limit: int
    made_at: str


@dataclass(frozen=True)
class Result:
    """The latest measurement of these bytes, and the words over all of them together: looking only
    at the last of several would let one keep measuring until a word one likes comes up."""

    measure: str
    state: str
    why: str
    planned: int
    done: int
    limit: int
    made_at: str
    models: tuple[ByModel, ...]
    all: tuple[Measurement, ...]  # oldest first


def result(home: Home, digest: str) -> Result | None:
    """Of these bytes. Another version of the skill has none."""
    conn = home.db.read()
    rows = conn.execute(
        "SELECT * FROM skill_measures WHERE digest = ? AND owner = ? ORDER BY rowid",
        (digest, home.owner),
    ).fetchall()
    if not rows:
        return None
    trials = conn.execute(
        "SELECT t.* FROM skill_trials t JOIN skill_measures m ON m.id = t.measure_id"
        " WHERE m.digest = ? AND m.owner = ? ORDER BY m.rowid, t.number",
        (digest, home.owner),
    ).fetchall()
    alive = running(home)
    every = []
    for row in rows:
        state, why = row["state"], row["why"]
        if state == "running" and not alive:
            state, why = "stopped", "It was cut off."
        done = sum(t["measure_id"] == row["id"] for t in trials)
        limit, made_at = row["limit_tokens"], row["made_at"]
        every.append(Measurement(row["id"], state, why, row["planned"], done, limit, made_at))
    out = {m for _, m in left_out(home, digest)}
    models = []
    for model in dict.fromkeys(t["model"] for t in trials):
        mine = [t for t in trials if t["model"] == model and t["passed"] is not None]
        pairs: dict[tuple[str, str, int], dict[bool, Any]] = {}
        for t in mine:
            key = (t["measure_id"], t["task_id"], t["pair"])
            pairs.setdefault(key, {})[bool(t["with_skill"])] = t
        both = [p for p in pairs.values() if len(p) == 2]
        outcomes = [(bool(p[True]["passed"]), bool(p[False]["passed"])) for p in both]
        models.append(
            ByModel(
                model=model,
                pairs=len(both),
                with_skill=_side([p[True] for p in both]),
                without=_side([p[False] for p in both]),
                loaded=sum(p[True]["loaded"] for p in both),
                word=verdict.verdict(outcomes),
                left_out=model in out,
            )
        )
    last = every[-1]
    return Result(**asdict(last), models=tuple(models), all=tuple(every))


def _side(found: list[Any]) -> Side:
    reported = [t["tokens"] for t in found if t["reported"]]
    return Side(
        proven=sum(t["passed"] for t in found),
        tokens=sum(reported) // len(reported) if reported else 0,
        seconds=round(sum(t["seconds"] for t in found) / len(found), 1) if found else 0.0,
    )


def running(home: Home) -> bool:
    try:
        with held(home.path / "locks" / _LOCK, 0):
            return False
    except TimeoutError:
        return True


def plain(found: Plan | Result) -> dict[str, Any]:
    made = asdict(found)
    if isinstance(found, Plan):
        made["tasks"] = [
            {"task": w.task, "title": w.title, "start": w.start, "estimate": w.estimate}
            for w in found.tasks
        ]
    return dict(json.loads(canonical(made)))


# --- Not offering it to a model -------------------------------------------------------------------


def left_out(home: Home, digest: str | None = None) -> list[tuple[str, str]]:
    rows = home.db.read().execute(
        "SELECT digest, model FROM skill_left_out WHERE ? IS NULL OR digest = ?", (digest, digest)
    )
    return [(r["digest"], r["model"]) for r in rows]


def leave_out(home: Home, ref: str, model: str, leave: bool = True) -> str:
    """The person agreed that a skill that hurt with a model is not offered to it, or takes that
    back. Code never does this by itself."""
    need_person()
    digest = registry.resolve(home, ref)
    if leave:
        found = result(home, digest)
        if found is None or not any(m.model == model and m.word == "hurts" for m in found.models):
            raise SkillError(
                f"No measurement of these bytes says that it hurts {model}. Measure it first."
            )
    elif (digest, model) not in left_out(home, digest):
        raise SkillError(f"It is not left out for {model}.")
    with home.db.tx() as conn:
        if leave:
            conn.execute(
                "INSERT OR IGNORE INTO skill_left_out(digest, model, at) VALUES (?,?,?)",
                (digest, model, now()),
            )
        else:
            conn.execute(
                "DELETE FROM skill_left_out WHERE digest = ? AND model = ?", (digest, model)
            )
        registry._log(conn, digest, "offered", model=model, offered=not leave)
    return digest
