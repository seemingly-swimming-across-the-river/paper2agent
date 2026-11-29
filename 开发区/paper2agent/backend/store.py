import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from backend.contracts.models import ArtifactRef, StageEvent, StageView, TaskView


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid4().hex


def dumps(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


class Store:
    def __init__(self, path):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS input_revisions(task TEXT, revision INTEGER, payload TEXT, PRIMARY KEY(task,revision));
            CREATE TABLE IF NOT EXISTS reviews(task TEXT PRIMARY KEY, body TEXT);
            CREATE TABLE IF NOT EXISTS decisions(task TEXT, idem TEXT, digest TEXT, response TEXT, PRIMARY KEY(task,idem));
            CREATE TABLE IF NOT EXISTS review_events(task TEXT, seq INTEGER, key TEXT, body TEXT, PRIMARY KEY(task,seq), UNIQUE(task,key));
            CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, account TEXT UNIQUE, email TEXT UNIQUE, password TEXT);
            CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user TEXT, expires REAL);
            CREATE TABLE IF NOT EXISTS d10_runs(owner TEXT NOT NULL, run_id TEXT PRIMARY KEY, idem TEXT NOT NULL, submitted INTEGER NOT NULL DEFAULT 0, UNIQUE(owner, idem));
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, owner TEXT, input TEXT, view TEXT, updated TEXT, idem TEXT, digest TEXT, submitted INTEGER DEFAULT 0, cancel_requested INTEGER DEFAULT 0, UNIQUE(owner,idem));
            CREATE TABLE IF NOT EXISTS events(task TEXT, seq INTEGER, key TEXT, body TEXT, PRIMARY KEY(task,seq), UNIQUE(task,key));
            CREATE TABLE IF NOT EXISTS artifacts(id TEXT PRIMARY KEY, owner TEXT, task TEXT, key TEXT, ref TEXT, data BLOB, UNIQUE(task,key));
            """)

    @contextmanager
    def tx(self):
        c = sqlite3.connect(self.path, timeout=15)
        c.row_factory = sqlite3.Row
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def get(self, tid, owner=None, c=None):
        if c is None:
            with self.tx() as cx:
                return self.get(tid, owner, cx)
        row = c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if row is None or (owner is not None and row["owner"] != owner):
            raise Missing()
        return dict(row)

    def create(self, owner, payload, key):
        raw = dumps(payload)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        with self.tx() as c:
            row = c.execute(
                "SELECT * FROM tasks WHERE owner=? AND idem=?", (owner, key)
            ).fetchone()
            if row:
                if row["digest"] != digest:
                    raise Conflict("同幂等键请求不同")
                return json.loads(row["view"])
            tid = uid()
            view = TaskView(
                task_id=tid,
                revision=1,
                title=payload["title"],
                status="queued",
                stages=[StageView(stage=s) for s in ("intake", "coding", "evaluation")],
            ).model_dump(mode="json")
            c.execute(
                "INSERT INTO tasks(id,owner,input,view,updated,idem,digest) VALUES(?,?,?,?,?,?,?)",
                (tid, owner, raw, dumps(view), now(), key, digest),
            )
            c.execute("INSERT INTO input_revisions VALUES(?,?,?)", (tid, 1, raw))
            return view

    def artifact(self, c, row, key, data, media):
        old = c.execute(
            "SELECT ref FROM artifacts WHERE task=? AND key=?", (row["id"], key)
        ).fetchone()
        if old:
            return json.loads(old[0])
        aid = uid()
        ref = ArtifactRef(
            artifact_id=aid,
            uri=f"/api/v1/artifacts/{aid}",
            sha256=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data),
            media_type=media,
        ).model_dump()
        c.execute(
            "INSERT INTO artifacts VALUES(?,?,?,?,?,?)",
            (aid, row["owner"], row["id"], key, dumps(ref), data),
        )
        return ref

    def save_event(self, c, row, view, stage, key, message, error=None):
        if c.execute(
            "SELECT 1 FROM events WHERE task=? AND key=?", (row["id"], key)
        ).fetchone():
            return
        seq = c.execute(
            "SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE task=?", (row["id"],)
        ).fetchone()[0]
        st = next(x for x in view["stages"] if x["stage"] == stage)
        event = StageEvent(
            task_id=row["id"],
            revision=view["revision"],
            event_id=seq,
            stage=stage,
            status=st["status"],
            timestamp=now(),
            message=message,
            error_code=error,
            artifact_refs=st["artifact_refs"],
        ).model_dump(mode="json")
        c.execute(
            "INSERT INTO events VALUES(?,?,?,?)", (row["id"], seq, key, dumps(event))
        )
        c.execute(
            "UPDATE tasks SET view=?,updated=? WHERE id=?",
            (dumps(view), now(), row["id"]),
        )

    def events(self, tid, after):
        with self.tx() as c:
            return [
                json.loads(r[0])
                for r in c.execute(
                    "SELECT body FROM events WHERE task=? AND seq>? ORDER BY seq",
                    (tid, after),
                )
            ]
