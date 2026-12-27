"""HK05: what a server says about itself to a desktop app, before anybody signs in."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from theworker_harness.web.about import SPEAKS


@pytest.mark.parametrize("which", ["local", "hosted"])
def test_HK05_a_server_says_what_it_is_and_nothing_more(
    which: str, local: TestClient, hosted_app: FastAPI
) -> None:
    hosted = which == "hosted"
    client = TestClient(hosted_app, base_url="http://127.0.0.1:8765") if hosted else local
    client.cookies.clear()
    answer = client.get("/api/about")
    assert answer.status_code == 200
    # No version and no name of a person or folder: everybody who finds the address can read it.
    assert answer.json() == {"what": "theworker", "speaks": SPEAKS, "hosted": hosted}
    assert answer.headers["cache-control"] == "no-store"
