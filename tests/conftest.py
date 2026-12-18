import os

import pytest

from northwind import seed as seed_mod
from northwind import server

# Set TEST_DATABASE_URL (e.g. the docker compose Postgres) to also run the suite on Postgres.
BACKENDS = ["sqlite"] + (["postgres"] if os.environ.get("TEST_DATABASE_URL") else [])


@pytest.fixture(params=BACKENDS)
def db(request, tmp_path, monkeypatch):
    if request.param == "postgres":
        target = os.environ["TEST_DATABASE_URL"]
        monkeypatch.setenv("DATABASE_URL", target)
    else:
        target = str(tmp_path / "test.db")
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setenv("NORTHWIND_DB", target)
    seed_mod.seed(target)
    monkeypatch.setenv("NORTHWIND_TIER", "sensitive")
    server.reset_store()
    yield target
    server.reset_store()
