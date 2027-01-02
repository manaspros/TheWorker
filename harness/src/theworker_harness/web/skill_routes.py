"""The Skills page: places, reading, publishing, updates and "does it help" (docs/SKILLS.md).

Only a local server has these routes: a hosted server's operator does all of this at the command
line. The person at this computer decides, so no page that a run served can change anything.
Names and texts from a place are another person's: what cannot be seen is written out, and the
page shows them as text.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import Field

from ..connect.person import is_a_run
from ..connect.shown import brief, shown_text
from ..skills import for_bots, measure, package, places, publishing, registry, sign, source, updates
from ..skills.package import SkillError
from .deps import Body, Ctx, Owner, Short

_LOG = logging.getLogger(__name__)
Long = Annotated[str, Field(max_length=1_000)]
Names = Annotated[list[Short], Field(max_length=measure.MOST_TASKS)]


def _file(text: str) -> str:
    """The line ends of Windows are line ends. A return alone is still written out."""
    return shown_text(text.replace("\r\n", "\n"))


class AddPlace(Body):
    location: Long
    trust: Short | None = None
    own: Short | None = None


class Added(Body):
    folder: Long | None = None
    github: Long | None = None


class Named(Body):
    name: Short


class Install(Body):
    place: Short
    name: Short
    version: Short | None = None


class Publish(Body):
    place: Short
    seen: Short


class Unpublish(Body):
    place: Short
    reason: Long


class Daily(Body):
    on: bool


class Wanted(Body):
    digest: Short
    tasks: Names
    times: int = 3
    models: Annotated[list[Short], Field(max_length=measure.MOST_MODELS, default_factory=list)]
    limit: int | None = None


class Start(Wanted):
    mark: Short


class LeaveOut(Body):
    model: Short
    back: bool = False


def _person() -> None:
    if is_a_run():
        raise HTTPException(403, "A process of a run cannot do this. Only a person can.")


Person = Annotated[None, Depends(_person)]


def add_routes(app: FastAPI) -> None:
    @app.get("/api/registry")
    def page(owner: Owner, state: Ctx) -> dict[str, Any]:
        rows = state.home.db.read().execute(
            "SELECT t.id, t.title FROM tasks t WHERE t.owner = ? AND t.bot_id IS NULL AND EXISTS"
            " (SELECT 1 FROM proofs p WHERE p.task_id = t.id AND p.passed = 1)"
            " ORDER BY t.rowid DESC LIMIT 50",
            (owner,),
        )
        return {
            "places": [
                {
                    "id": places.ident(p),
                    "publisher": p.publisher,
                    "location": brief(places.shown_address(p.location), 300),
                    "mine": p.mine,
                }
                for p in places.all_(state.home)
            ],
            "daily": updates.daily_is_on(state.home),
            "proven": [{"id": r["id"], "title": shown_text(r["title"])} for r in rows],
        }

    @app.post("/api/registry/add")
    def add(body: Added, owner: Owner, state: Ctx, _: Person) -> dict[str, str]:
        """From a folder or GitHub, as `worker skills add` does. Nothing is approved."""
        if (body.folder is None) == (body.github is None):
            raise HTTPException(400, "Give one of a folder and a GitHub address.")
        if body.github is not None:
            return {"digest": source.add_github(state.home, body.github)}
        folder = Path(body.folder or "")
        if not folder.is_absolute():
            raise HTTPException(400, "Give the full path of the skill's folder.")
        return {"digest": source.add_folder(state.home, folder)}

    @app.post("/api/registry/starters")
    def starters(owner: Owner, state: Ctx, _: Person) -> dict[str, int]:
        return {"added": len(registry.add_starters(state.home))}

    @app.post("/api/registry/places")
    def add_place(body: AddPlace, owner: Owner, state: Ctx, _: Person) -> dict[str, Any]:
        try:
            place = places.add(state.home, body.location, trust=body.trust, own=body.own)
        except sign.UnknownPublisher as error:
            # The person checks the key with the publisher by another way, then says yes to it.
            return {"trust": {"name": brief(error.name, 64), "mark": error.fingerprint}}
        return {"added": place.publisher}

    @app.post("/api/registry/places/remove")
    def remove_place(body: Named, owner: Owner, state: Ctx, _: Person) -> dict[str, bool]:
        places.remove(state.home, body.name)
        return {"ok": True}

    @app.get("/api/registry/search")
    def search(owner: Owner, state: Ctx, _: Person, q: str = "") -> dict[str, Any]:
        offers, problems = places.search(state.home, q[:200])
        return {
            "problems": [brief(p, 300) for p in problems],
            "offers": [
                {
                    "place": o.place.publisher,
                    "place_id": places.ident(o.place),
                    "name": brief(o.name, 64),
                    "version": o.version,
                    "version_shown": brief(o.version, 64),
                    "description": brief(o.description, 500),
                    "here": o.here,
                }
                for o in offers[:200]
            ],
        }

    @app.post("/api/registry/install")
    def install(body: Install, owner: Owner, state: Ctx, _: Person) -> dict[str, str]:
        return {"digest": places.install(state.home, body.place, body.name, body.version)}

    @app.get("/api/skills/{digest}/text")
    def read(digest: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        """What a person reads before their yes, which is for these bytes alone."""
        skill = registry.show(state.home, _digest(digest))
        stored = registry.stored(state.home, skill.digest)
        row = (
            state.home.db.read()
            .execute("SELECT digest FROM skill_active WHERE name = ?", (skill.name,))
            .fetchone()
        )
        used = row["digest"] if row and row["digest"] != skill.digest else None
        differences, old = [], None
        if used:
            old = registry.show(state.home, used).version
            differences = [
                {
                    "path": shown_text(c.path),
                    "kind": c.kind,
                    "cut": c.cut,
                    "lines": [shown_text(line) for line in c.lines],
                }
                for c in for_bots.differences(registry.stored(state.home, used).files, stored.files)
            ]
        return {
            "digest": skill.digest,
            "version": skill.version,
            "compared_version": old,
            "differences": differences,
            "grants": [shown_text(g) for g in package.run_grants(stored)],
            "findings": [asdict(f) for f in skill.findings],
            "files": [
                {
                    "path": shown_text(path),
                    "size": len(data),
                    "script": package.is_script(path, data),
                    "text": _file(data.decode("utf-8")),
                }
                for path, data in stored.files.items()
            ],
        }

    @app.get("/api/skills/{digest}/publish")
    def preview(digest: str, place: str, owner: Owner, state: Ctx, _: Person) -> dict[str, Any]:
        found = _own(state, place)
        made = publishing.preview(state.home, _digest(digest), found.location, found.publisher)
        return asdict(made) | {"files": {shown_text(p): _file(t) for p, t in made.files.items()}}

    @app.post("/api/skills/{digest}/publish")
    def publish(digest: str, body: Publish, owner: Owner, state: Ctx, _: Person) -> dict[str, int]:
        found = _own(state, body.place)
        serial = publishing.publish(
            state.home, _digest(digest), found.location, found.publisher, seen=body.seen
        )
        return {"serial": serial}

    @app.post("/api/skills/{digest}/unpublish")
    def unpublish(
        digest: str, body: Unpublish, owner: Owner, state: Ctx, _: Person
    ) -> dict[str, int]:
        found = _own(state, body.place)
        serial = publishing.unpublish(
            state.home, _digest(digest), found.location, body.reason, found.publisher
        )
        return {"serial": serial}

    @app.get("/api/registry/updates")
    def look(owner: Owner, state: Ctx, _: Person) -> dict[str, Any]:
        found = updates.look(state.home)
        return {
            "problems": [brief(p, 300) for p in found.problems],
            "revoked": list(found.revoked),
            "updates": [
                {
                    "name": u.name,
                    "version": brief(u.version, 64),
                    "digest": u.digest,
                    "publisher": brief(u.publisher, 64),
                    "waiting": u.waiting,
                }
                for u in found.updates
            ],
        }

    @app.post("/api/registry/update")
    def bring(body: Named, owner: Owner, state: Ctx, _: Person) -> dict[str, str]:
        found, _differences = updates.bring(state.home, body.name)
        return {"digest": found.digest}

    @app.post("/api/registry/daily")
    def daily(body: Daily, owner: Owner, state: Ctx, _: Person) -> dict[str, bool]:
        updates.set_daily(state.home, body.on)
        return {"ok": True}

    @app.get("/api/skills/{digest}/measure")
    def result(digest: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = measure.result(state.home, _digest(digest))
        return {"result": None if found is None else measure.plain(found)}

    @app.post("/api/registry/measure/plan")
    def plan(body: Wanted, owner: Owner, state: Ctx, _: Person) -> dict[str, Any]:
        return measure.plain(_plan(state, body))

    @app.post("/api/registry/measure/start")
    def start(body: Start, owner: Owner, state: Ctx, _: Person) -> dict[str, bool]:
        made = _plan(state, body)
        if made.mark != body.mark:
            raise SkillError("It is not what you saw. Look again, and confirm.")
        if measure.running(state.home):
            raise SkillError("A measurement is running already. One at a time.")

        def work() -> None:
            try:
                measure.start(state.home, made)
            except Exception:
                _LOG.exception("a measurement failed")  # what came of it is stored
            finally:
                state.home.db.close()

        threading.Thread(target=work, name="skill-measure", daemon=True).start()
        return {"ok": True}

    @app.post("/api/skills/{digest}/leave-out")
    def leave_out(
        digest: str, body: LeaveOut, owner: Owner, state: Ctx, _: Person
    ) -> dict[str, bool]:
        measure.leave_out(state.home, _digest(digest), body.model, leave=not body.back)
        return {"ok": True}

    def _plan(state: Any, body: Wanted) -> measure.Plan:
        return measure.plan(
            state.home,
            _digest(body.digest),
            body.tasks,
            times=body.times,
            models=body.models,
            limit=body.limit,
        )


def _digest(text: str) -> str:
    """A whole digest, never a name: a yes is for exact bytes."""
    if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
        raise HTTPException(404, "There is no such skill.")
    return text


def _own(state: Any, name: str) -> places.Place:
    place = places.find(state.home, name)
    if not place.mine:
        raise SkillError("You can only publish to a place of your own.")
    return place
