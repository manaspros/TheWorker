"""What concerns this computer and not one task. Only a local server has these routes: a hosted
one belongs to many people, so none of them may stop it, move it or ask what runs on it."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import Field

from . import backend, views
from .deps import Body, Ctx, Owner, State, missing


class Question(Body):
    question: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{32,128}$")]


class Folder(Body):
    path: Annotated[str, Field(min_length=1, max_length=1000)]


class Switch(Body):
    on: bool


def a_folder(given: Path) -> Path:
    path = given.expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise HTTPException(400, f"{path} is not a folder here. Give the full path of a folder.")
    return path.resolve()


def engine_rows(state: State, owner: str) -> list[dict[str, Any]]:
    counts = [c for c in views.proof_counts(state.home, owner) if c["arm_kind"] == "engine"]
    return [
        asdict(found) | {"counts": [c for c in counts if c["arm"] == found.name]}
        for found in state.capabilities()
    ]


def _work(state: State) -> dict[str, Any]:
    keeper = state.keeper
    holding = keeper is not None and keeper.holding
    return {
        **backend.work_status(state.home),
        "works_here": state.works,
        "awake": {
            "on": backend.may_stay_awake(state.home),
            "holding": holding,
            "problem": keeper.problem if keeper and not holding else None,
        },
    }


def add_routes(app: FastAPI) -> None:
    @app.post("/api/proof")
    def proof(body: Question, request: Request, state: Ctx) -> dict[str, str]:
        """Without a sign-in: who asks wants to know whether to send one here at all."""
        reached = request.scope.get("server")  # from the socket; the Host header can be invented
        if state.proof is None or not reached or reached[1] is None:
            raise missing("page")
        return {"answer": state.proof.answer(reached, body.question)}

    @app.get("/api/work")
    def work(owner: Owner, state: Ctx) -> dict[str, Any]:
        return _work(state)

    @app.post("/api/work/pause")
    def pause(owner: Owner, state: Ctx) -> dict[str, Any]:
        backend.pause_work(state.home, owner)
        return _work(state)

    @app.post("/api/work/go-on")
    def go_on(owner: Owner, state: Ctx) -> dict[str, Any]:
        backend.go_on_with_work(state.home, owner)
        return _work(state)

    @app.post("/api/work/stop")
    def stop(owner: Owner, state: Ctx) -> dict[str, Any]:
        """This server ends too, after this answer."""
        backend.stop_work(state.home, owner)
        said = _work(state)
        if state.end is not None:
            state.end()
        return said

    @app.post("/api/awake")
    def awake(body: Switch, owner: Owner, state: Ctx) -> dict[str, Any]:
        backend.stay_awake(state.home, owner, body.on)
        return _work(state)

    @app.post("/api/engines/look")
    def look(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        backend.look_for_engines(state.home, owner)
        state.forget_capabilities()
        return engine_rows(state, owner)

    @app.post("/api/folder")
    def folder(body: Folder, owner: Owner, state: Ctx) -> dict[str, str]:
        """For new work that names no folder, until this server ends."""
        path = a_folder(Path(body.path))
        if backend.holds_our_data(state.home, path):
            raise HTTPException(
                400,
                f"TheWorker keeps its own data in {state.home.path}, with the keys of your"
                " sign-ins. Choose a folder that is not in it and does not contain it.",
            )
        state.default_workspace = path
        return {"default_workspace": str(state.default_workspace)}
