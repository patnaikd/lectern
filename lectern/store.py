"""Reading history and the access token, kept in ~/.lectern (owner-only)."""
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit


def home():
    path = Path(os.environ.get("LECTERN_HOME") or Path.home() / ".lectern")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def token():
    path = home() / "token"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return path.read_text().strip()


FIELDS = ("url", "title", "block", "sentence", "anchor", "position", "total")


class History:
    def __init__(self, path=None):
        self.path = str(path or home() / "history.db")
        with self._db() as db, db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
                    block INTEGER NOT NULL, sentence INTEGER NOT NULL, anchor TEXT NOT NULL,
                    position INTEGER NOT NULL, total INTEGER NOT NULL,
                    created REAL NOT NULL, updated REAL NOT NULL)"""
            )
        os.chmod(self.path, 0o600)

    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return closing(db)

    def save(self, entry):
        """Insert or update by URL. Raises ValueError on bad input."""
        url = entry.get("url")
        if not isinstance(url, str) or len(url) > 4000 or not (
            urlsplit(url).scheme in ("http", "https") or url.startswith("file:///")
        ):
            raise ValueError("url must be http, https or a local file")
        values = {"url": url}
        for key, limit in (("title", 500), ("anchor", 2000)):
            values[key] = str(entry.get(key) or "")[:limit]
        for key in ("block", "sentence", "position", "total"):
            n = entry.get(key, 0)
            if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n < 10**9:
                raise ValueError(f"{key} must be a non-negative integer")
            values[key] = n
        now = time.time()
        with self._db() as db, db:
            db.execute(
                f"""INSERT INTO history ({", ".join(FIELDS)}, created, updated)
                    VALUES ({", ".join("?" * len(FIELDS))}, ?, ?)
                    ON CONFLICT(url) DO UPDATE SET
                    {", ".join(f"{k}=excluded.{k}" for k in FIELDS[1:])}, updated=excluded.updated""",
                [values[k] for k in FIELDS] + [now, now],
            )
            return db.execute("SELECT id FROM history WHERE url=?", (url,)).fetchone()["id"]

    def list(self):
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM history ORDER BY updated DESC")]

    def get(self, entry_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM history WHERE id=?", (entry_id,)).fetchone()
            return dict(row) if row else None

    def delete(self, entry_id):
        with self._db() as db, db:
            return db.execute("DELETE FROM history WHERE id=?", (entry_id,)).rowcount > 0
