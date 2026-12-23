"""One SQLite connection, safe to share between threads.

The server answers every request on its own thread, and they all use the same few connections. Python lets two threads
step through one connection at the same time, and then a page fails ("bad parameter or other API misuse") or, worse,
quietly gets too few rows. open_db() gives a connection on which one statement at a time runs and is read to its end
before the next one starts. A caller gets finished rows, never a half-read cursor.

This covers single statements. Several that belong together (read, decide, write) still need the caller's own lock, as
before. This lock is only held inside a statement, so it cannot deadlock with those.
"""

import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any


class Result:
    """What a statement gave, already read: the parts of sqlite3.Cursor that this project uses."""

    def __init__(self, cur: sqlite3.Cursor) -> None:
        self._rows = iter(cur.fetchall())
        self.lastrowid, self.rowcount, self.description = cur.lastrowid, cur.rowcount, cur.description

    def fetchone(self) -> Any:
        return next(self._rows, None)

    def fetchall(self) -> list[Any]:
        return list(self._rows)

    def __iter__(self) -> Iterator[Any]:
        return self._rows

    def __next__(self) -> Any:
        return next(self._rows)


class Connection(sqlite3.Connection):
    def __init__(self, *args: Any, **kw: Any) -> None:
        self._one = threading.RLock()
        super().__init__(*args, **kw)

    def execute(self, sql: str, params: Any = (), /) -> Result:  # type: ignore[override]
        with self._one:
            return Result(super().execute(sql, params))

    def executemany(self, sql: str, rows: Any, /) -> Result:  # type: ignore[override]
        rows = list(rows)  # a generator may read this same connection
        with self._one:
            return Result(super().executemany(sql, rows))

    def executescript(self, sql: str, /) -> Result:  # type: ignore[override]
        with self._one:
            return Result(super().executescript(sql))

    def commit(self) -> None:
        with self._one:
            super().commit()

    def rollback(self) -> None:
        with self._one:
            super().rollback()

    def close(self) -> None:
        with self._one:
            super().close()


def open_db(path: str | Path) -> Connection:
    """Open (or create) a database that any thread may use. Rows come back as sqlite3.Row."""
    db = sqlite3.connect(str(path), check_same_thread=False, factory=Connection)
    db.row_factory = sqlite3.Row
    return db
