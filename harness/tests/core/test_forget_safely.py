"""What a security review found: guards that a forget took away, and things of others that went."""

from __future__ import annotations

from pathlib import Path

from forget_support import Planter, World, repo

from theworker_harness.context import own_log
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Records
from theworker_harness.core import asking, forget, life, prompts
from theworker_harness.core.asking import Asker
from theworker_harness.home import Home

# --- What used a service --------------------------------------------------------------------------


def withheld(home: Home, task_id: str, folder: Path) -> str | None:
    """What an agent outside is told instead of the words of this task."""
    asker = Asker("local", "agent", provider="anthropic", outside=True, folder=folder)
    return asking._with_words(home, asker, life.load(home.db.read(), task_id))[2]


def test_HF12_the_words_of_a_forgotten_service_are_still_kept_from_others(
    home: Home, tmp_path: Path
) -> None:
    """What an agent wrote after it had used a service may repeat what that showed. The rows of the
    calls said so, and they go with the connection."""
    folder = repo(tmp_path / "ours")
    world = World(Planter(home), "local", folder)
    with home.db.tx() as tx:
        for ident, column, work in (("m1", "task_id", world.top), ("m2", "chat_id", world.chat)):
            tx.execute(
                f"INSERT INTO messages(id, {column}, role, text, created_at)"
                " VALUES (?,?,'agent','The heron costs 91000','2027-01-05T09:00:00.000000Z')",
                (ident, work),
            )
        tx.execute("INSERT INTO task_deps VALUES (?,?)", (world.asker, world.top))
    before = withheld(home, world.top, folder)
    assert before is not None
    # The words were not in the index yet when the connection went.
    forget.forget(home, "connection", world.conn)
    conn = home.db.read()
    assert withheld(home, world.top, folder) == before
    assert own_log.of_task(conn, world.top).connections
    assert Records(home.db).search("local", "heron 91000", Reach()).hits == []
    assert world.top not in prompts._results(conn, world.asker)
    marks = [tuple(r) for r in conn.execute("SELECT * FROM used_service ORDER BY work")]
    assert marks == sorted((w, "2027-01-03T09:00:00.000000Z") for w in (world.chat, world.top))
    forget.forget(home, "chat", world.chat)
    forget.forget(home, "task", world.top)
    assert not conn.execute("SELECT 1 FROM used_service").fetchone()
