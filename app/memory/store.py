import json
import sqlite3
import time
import uuid
from pathlib import Path


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Store:
    """Small synchronous transactions; never hold one across an await."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.migrate()

    def migrate(self):
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            raise RuntimeError("Database schema is newer than this application")
        if version == 0:
            self.db.executescript("""
            BEGIN;
            CREATE TABLE tasks (
              id TEXT PRIMARY KEY, owner TEXT NOT NULL, instruction TEXT NOT NULL,
              state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
              payload TEXT NOT NULL, result TEXT NOT NULL DEFAULT '',
              run_key TEXT UNIQUE, tokens INTEGER NOT NULL DEFAULT 0,
              elapsed REAL NOT NULL DEFAULT 0);
            CREATE TABLE steps (
              task_id TEXT NOT NULL REFERENCES tasks(id), n INTEGER NOT NULL,
              tool TEXT NOT NULL, args TEXT NOT NULL, state TEXT NOT NULL,
              result TEXT, private INTEGER NOT NULL DEFAULT 0,
              shared INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(task_id,n));
            CREATE TABLE approvals (
              id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
              kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL,
              created REAL NOT NULL);
            CREATE TABLE memory (
              owner TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL,
              value TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY(owner,kind,key));
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE usage (
              day TEXT NOT NULL, provider TEXT NOT NULL, requests INTEGER NOT NULL,
              reserved INTEGER NOT NULL, actual INTEGER NOT NULL,
              PRIMARY KEY(day,provider));
            CREATE TABLE audit (
              id INTEGER PRIMARY KEY, at REAL NOT NULL, owner TEXT NOT NULL,
              event TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE schedules (
              id TEXT PRIMARY KEY, owner TEXT NOT NULL, spec TEXT NOT NULL,
              next_run REAL NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE applications (
              owner TEXT NOT NULL, job_key TEXT NOT NULL, recipient TEXT NOT NULL,
              status TEXT NOT NULL, message_id TEXT, updated REAL NOT NULL,
              PRIMARY KEY(owner,job_key));
            CREATE TABLE grants (
              id TEXT PRIMARY KEY, owner TEXT NOT NULL, recipient TEXT NOT NULL,
              expires REAL NOT NULL, remaining INTEGER NOT NULL);
            CREATE INDEX task_state ON tasks(state,created);
            CREATE INDEX approval_task ON approvals(task_id,state);
            PRAGMA user_version=1;
            COMMIT;
            """)

    def query(self, sql, params=()):
        return [dict(row) for row in self.db.execute(sql, params).fetchall()]

    def one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, sql, params=()):
        with self.db:
            return self.db.execute(sql, params).rowcount

    def setting(self, key, default=None):
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key, value):
        self.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, dumps(value)))

    def audit(self, owner, event, detail):
        # Metadata only. Never persist request headers, keys or exception strings.
        self.execute("INSERT INTO audit(at,owner,event,detail) VALUES (?,?,?,?)",
                     (time.time(), owner, event, dumps(detail)))

    def create_task(self, owner, request, run_key=None):
        task_id = uuid.uuid4().hex
        now = time.time()
        self.execute("INSERT INTO tasks(id,owner,instruction,state,created,updated,payload,run_key) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     (task_id, owner, request.instruction, "queued", now, now,
                      request.model_dump_json(), run_key))
        self.audit(owner, "task_created", {"task": task_id})
        return task_id

    def task(self, task_id, owner=None):
        row = self.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if not row or (owner is not None and row["owner"] != owner):
            raise KeyError("Task not found")
        return row

    def state(self, task_id, state, result=""):
        self.execute("UPDATE tasks SET state=?, result=?, updated=? WHERE id=?",
                     (state, result, time.time(), task_id))

    def remember(self, owner, kind, key, value):
        self.execute("INSERT OR REPLACE INTO memory VALUES (?,?,?,?,?)",
                     (owner, kind, key, value, time.time()))

    def recall(self, owner, query="", limit=10):
        return self.query("SELECT kind,key,value FROM memory WHERE owner=? AND "
                          "(instr(lower(value),lower(?))>0 OR instr(lower(key),lower(?))>0) "
                          "ORDER BY updated DESC LIMIT ?", (owner, query, query, min(limit, 50)))

    def close(self):
        self.db.close()
