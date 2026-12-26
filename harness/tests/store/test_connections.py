"""Each thread has its own connection, and there are many threads."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from theworker_harness.home import Home


def test_HF11_helping_threads_keep_little_of_the_data_in_memory(home: Home) -> None:
    """By default each keeps up to 2 MB, and a server grew by that for each as its data grew."""

    def kept(_: int = 0) -> int:
        size = home.db.read().execute("PRAGMA cache_size").fetchone()[0]
        return int(-size) if size < 0 else int(size) * 4  # KiB, or pages of 4 KiB

    assert kept() == 2000
    with ThreadPoolExecutor(3) as pool:
        assert list(pool.map(kept, range(3))) == [256] * 3
