"""Many pages open at once: every thread gets whole answers from the one shared connection (edge/shared_db.py)."""

import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from edge.config import ROOT
from edge.shared_db import open_db
from server import app as app_mod
from server import phone

ROWS = 300


def filled(tmp_path):
    db = open_db(tmp_path / "x.db")
    db.executescript("CREATE TABLE t (id INTEGER PRIMARY KEY, who TEXT, n INTEGER)")
    db.executemany("INSERT INTO t (who, n) VALUES (?,?)", ((f"m{i % 2}", i) for i in range(2 * ROWS)))
    db.commit()
    return db


def test_threads_that_read_and_write_at_once_never_fail_or_lose_rows(tmp_path):
    db = filled(tmp_path)
    go = threading.Barrier(8)

    def page(k: int) -> None:
        go.wait()
        for _ in range(150):
            who = f"m{k % 2}"
            rows = [dict(r) for r in db.execute("SELECT * FROM t WHERE who=? ORDER BY n", (who,))]
            assert len(rows) == ROWS and {r["who"] for r in rows} == {who}
            db.execute("INSERT INTO t (who, n) VALUES (?,?)", (f"new{k}", 0))
            db.commit()

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(page, range(8)))
    assert db.execute("SELECT COUNT(*) FROM t WHERE who LIKE 'new%'").fetchone()[0] == 8 * 150


def test_a_result_reads_like_a_cursor(tmp_path):
    db = filled(tmp_path)
    got = db.execute("SELECT n FROM t ORDER BY n LIMIT 4")
    assert got.fetchone()["n"] == 0 and next(got)["n"] == 1  # each row once, in order
    assert [r["n"] for r in got] == [2, 3] and got.fetchone() is None and got.fetchall() == []
    assert db.execute("INSERT INTO t (who, n) VALUES ('a', 1)").lastrowid == 2 * ROWS + 1
    assert db.execute("UPDATE t SET n=0 WHERE who='m0'").rowcount == ROWS
    db.rollback()
    assert db.execute("SELECT n FROM t WHERE who='a'").fetchone() is None
    with pytest.raises(sqlite3.OperationalError):
        db.execute("SELECT * FROM nothing")


def test_no_connection_is_shared_between_threads_without_it():
    for folder in ("server", "edge"):
        for p in (ROOT / folder).rglob("*.py"):
            if p.name != "shared_db.py":
                assert "check_same_thread" not in p.read_text(
                    encoding="utf-8"
                ), f"{p}: use edge.shared_db.open_db"


def test_twenty_visitors_opening_pages_at_once_get_no_error(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(phone, "tunnel_url", lambda: None)
    app = app_mod.create_app(tmp_path / "node.db", tmp_path / "registry.db", stream=False)
    mids = list(app.state.live.c.machines)[:4]
    paths = (
        "/api/passport/{m}",
        "/api/messages/{m}",
        "/api/ingest/{m}",
        "/api/ingest/live/{m}",
        "/api/history/{m}",
    )
    urls = [re.sub("{m}", m, p) for p in paths for m in mids] * 6
    # one client each: a TestClient raises the server's own error, so a failing page fails the test
    local = threading.local()

    def visit(url: str) -> int:
        if not hasattr(local, "client"):
            local.client = TestClient(app, headers={"X-Forwarded-For": "203.0.113.9"})
        return local.client.get(url).status_code

    alone = [visit(u) for u in urls]
    assert alone.count(200) > len(urls) / 2  # the others say "no recorder on this machine"
    with ThreadPoolExecutor(20) as pool:
        assert list(pool.map(visit, urls)) == alone
