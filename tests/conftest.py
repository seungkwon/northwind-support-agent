import pytest

from northwind import seed as seed_mod
from northwind import server


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "test.db")
    seed_mod.seed(path)
    monkeypatch.setenv("NORTHWIND_DB", path)
    monkeypatch.setenv("NORTHWIND_TIER", "sensitive")
    server.reset_store()
    yield path
    server.reset_store()
