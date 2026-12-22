"""Local single-writer catalog. Snapshots and references survive logical moves."""

import sqlite3, json, time, uuid, threading, os
from pathlib import Path
from .bnci import sha256


def uid():
    return uuid.uuid4().hex


def encode(x):
    return json.dumps(x, allow_nan=False, ensure_ascii=False)


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Registry:
    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path / "catalog.sqlite", check_same_thread=False)
        self.db.executescript("""
  PRAGMA journal_mode=WAL;
  PRAGMA foreign_keys=ON;
  CREATE TABLE IF NOT EXISTS objects(id TEXT PRIMARY KEY, kind TEXT, body TEXT);
  CREATE TABLE IF NOT EXISTS history(id TEXT REFERENCES objects, at REAL, delta TEXT);
  CREATE TABLE IF NOT EXISTS links(src TEXT REFERENCES objects,dst TEXT REFERENCES objects,PRIMARY KEY(src,dst));
  CREATE INDEX IF NOT EXISTS incoming ON links(dst);
  CREATE INDEX IF NOT EXISTS by_kind ON objects(kind);
  CREATE INDEX IF NOT EXISTS revisions ON history(id);
  PRAGMA user_version=1;
  """)

    def all(self, kind=None):
        with self.lock:
            rows = (
                self.db.execute("SELECT body FROM objects ORDER BY rowid")
                if kind is None
                else self.db.execute(
                    "SELECT body FROM objects WHERE kind=? ORDER BY rowid", (kind,)
                )
            )
            return [json.loads(r[0]) for r in rows]

    def overview(self):
        with self.lock:
            return [
                json.loads(r[0])
                for r in self.db.execute(
                    "SELECT body FROM objects WHERE kind!='loss' ORDER BY rowid"
                )
            ]

    def get(self, i, kind=None):
        with self.lock:
            r = self.db.execute("SELECT body FROM objects WHERE id=?", (i,)).fetchone()
            require(r, "记录不存在")
            x = json.loads(r[0])
            require(not kind or x["kind"] == kind, "记录类型不符")
            return x

    def put(self, kind, refs=(), _id=None, **kw):
        with self.lock, self.db:
            x = dict(kw, id=_id or uid(), created=time.time(), kind=kind)
            self.db.execute(
                "INSERT INTO objects VALUES(?,?,?)", (x["id"], kind, encode(x))
            )
            self.link(x["id"], refs)
            self.db.execute(
                "INSERT INTO history VALUES(?,?,?)", (x["id"], x["created"], encode(x))
            )
            return x

    def link(self, i, refs):
        self.db.executemany(
            "INSERT OR IGNORE INTO links VALUES(?,?)", [(i, r) for r in refs if r]
        )

    def update(self, i, refs=(), **kw):
        with self.lock, self.db:
            x = self.get(i)
            x.update(kw, modified=time.time())
            self.db.execute("UPDATE objects SET body=? WHERE id=?", (encode(x), i))
            self.link(i, refs)
            self.db.execute(
                "INSERT INTO history VALUES(?,?,?)", (i, x["modified"], encode(kw))
            )
            return x

    def inspect(self, i):
        with self.lock:
            return dict(
                record=self.get(i),
                usedBy=[
                    r[0]
                    for r in self.db.execute("SELECT src FROM links WHERE dst=?", (i,))
                ],
                history=[
                    (t, json.loads(d))
                    for t, d in self.db.execute(
                        "SELECT at,delta FROM history WHERE id=? ORDER BY rowid", (i,)
                    )
                ],
            )

    def file(self, x):
        p = self.path / x["id"]
        require(
            p.is_file() and not p.is_symlink() and sha256(p) == x["sha"],
            "文件缺失或摘要不符",
        )
        return p

    def blob(self, kind, writer, refs=(), **kw):
        p = self.path / uid()
        try:
            writer(p)
            sha = sha256(p)
            identity = uid()
            final = self.path / identity
            os.replace(p, final)
            try:
                return self.put(
                    kind, refs, _id=identity, sha=sha, size=final.stat().st_size, **kw
                )
            except Exception:
                final.unlink(missing_ok=True)
                raise
        finally:
            p.unlink(missing_ok=True)

    def remove(self, i):
        with self.lock:
            x = self.get(i)
            require(
                x["kind"] in ("artifact", "checkpoint") and not x.get("deleted"),
                "不可清理",
            )
            users = self.inspect(i)["usedBy"]
            require(
                all(
                    self.get(u).get("deleted") or self.get(u)["kind"] == "module"
                    for u in users
                ),
                "被引用 " + str(users),
            )
            self.update(i, deleted=True)
            (self.path / i).unlink(missing_ok=True)
