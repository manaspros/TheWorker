"""The database itself refuses the states the rules forbid."""

from __future__ import annotations

import sqlite3

import pytest

from theworker_harness.home import Home
from theworker_harness.store.db import now


def add_task(home: Home, *, wake: bool = True) -> None:
    with home.db.tx() as tx:
        if wake:
            tx.execute(
                "INSERT INTO wakes(id, task_id, occurrence_key, kind, reason, due_at, created_at)"
                " VALUES ('w1','t1','k1','start','new',?,?)",
                (now(), now()),
            )
        tx.execute(
            "INSERT INTO tasks(id, owner, title, goal, workspace, contract, limits, status,"
            " next_wake_id, created_at, updated_at)"
            " VALUES ('t1','local','t','g','.','{}','{}','waiting_wake',?,?,?)",
            ("w1" if wake else None, now(), now()),
        )


def test_HL01_a_waiting_task_needs_a_pending_wake(home: Home) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        add_task(home, wake=False)
    add_task(home)
    for change in (
        "UPDATE tasks SET next_wake_id = NULL",
        "UPDATE tasks SET next_wake_id = 'missing'",
        "UPDATE wakes SET status = 'fired'",
        "UPDATE wakes SET status = 'cancelled'",
        "DELETE FROM wakes",
    ):
        with pytest.raises(sqlite3.IntegrityError), home.db.tx() as tx:
            tx.execute(change)


def test_HD06_done_needs_a_passing_proof_of_this_task(home: Home) -> None:
    add_task(home)
    with home.db.tx() as tx:
        tx.execute("INSERT INTO proofs VALUES ('p1','t1',NULL,'h',0,'[]',?)", (now(),))
    done = "UPDATE tasks SET status='done', next_wake_id=NULL, proof_id=?"
    for proof in (None, "missing", "p1"):
        with pytest.raises(sqlite3.IntegrityError), home.db.tx() as tx:
            tx.execute(done, (proof,))
    with pytest.raises(sqlite3.IntegrityError), home.db.tx() as tx:
        tx.execute("UPDATE proofs SET passed = 1")


def test_HD06_a_proof_of_other_checks_does_not_count(home: Home) -> None:
    add_task(home)
    done = "UPDATE tasks SET status='done', next_wake_id=NULL, proof_id='p1'"
    with home.db.tx() as tx:
        tx.execute("INSERT INTO proofs VALUES ('p1','t1',NULL,'h',1,'[]',?)", (now(),))
        tx.execute("UPDATE tasks SET contract = '{\"a\":1}', contract_hash = 'new'")
    with pytest.raises(sqlite3.IntegrityError, match="present contract"), home.db.tx() as tx:
        tx.execute(done)
    with pytest.raises(sqlite3.IntegrityError, match="own hash"), home.db.tx() as tx:
        tx.execute("UPDATE tasks SET contract = '{}'")
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET contract = '{}', contract_hash = 'h'")
        tx.execute(done)


def test_HB14_a_sent_call_is_never_sent_again_unless_it_was_refused(home: Home) -> None:
    at = now()
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO bots(id,name,created_by,created_at) VALUES ('b','B','local',?)", (at,)
        )
        tx.execute(
            "INSERT INTO connections(id,bot_id,name,url,auth,created_at)"
            " VALUES ('c','b','x','https://x.example','oauth',?)",
            (at,),
        )
        tx.execute(
            "INSERT INTO chats(id,owner,title,engine,workspace,created_at,updated_at)"
            " VALUES ('ch','local','t','native','.',?,?)",
            (at, at),
        )
        tx.execute(
            "INSERT INTO runs(id,chat_id,engine,status,started_at)"
            " VALUES ('r','ch','native','running',?)",
            (at,),
        )
        for call in ("k1", "k2"):
            tx.execute(
                "INSERT INTO calls(id,connection_id,epoch,mode,actor,run_id,chat_id,tool,args_hash,"
                " args_shown,status,created_at,expires_at)"
                " VALUES (?,'c',1,'shared','local','r','ch','t','h','{}','ready',?,?)",
                (call, at, at),
            )

    def change(sql: str) -> None:
        with home.db.tx() as tx:
            tx.execute(sql)

    change("UPDATE calls SET status='sent', sent_at='1'")
    change("UPDATE calls SET status='needs_sign_in', sent_at=NULL WHERE id='k1'")
    change("UPDATE calls SET status='ready' WHERE id='k1'")
    change("UPDATE calls SET status='sent', sent_at='2' WHERE id='k1'")
    change("UPDATE calls SET status='unknown', ended_at='3' WHERE id='k2'")
    for again in (
        "UPDATE calls SET status='ready' WHERE id='k1'",
        "UPDATE calls SET sent_at='9' WHERE id='k1'",
        "UPDATE calls SET args_hash='other' WHERE id='k1'",
        "UPDATE calls SET status='ready' WHERE id='k2'",
        "UPDATE connections SET mode='per_person'",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            change(again)
    change("UPDATE connections SET mode='per_person', epoch=2")
