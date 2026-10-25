import json
import sqlite3
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone

from pydantic import BaseModel

from backend.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS event_analyses (
    news_id TEXT PRIMARY KEY,
    prompt TEXT,
    model TEXT,
    created_at TEXT NOT NULL,
    analysis TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS traces (
    id TEXT PRIMARY KEY,
    company_uid TEXT,
    news_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    error TEXT
);
CREATE INDEX IF NOT EXISTS traces_pair ON traces (company_uid, news_id);
CREATE TABLE IF NOT EXISTS trace_steps (
    trace_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    input TEXT,
    output TEXT,
    started_at TEXT NOT NULL,
    ms INTEGER,
    error TEXT,
    PRIMARY KEY (trace_id, seq)
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT,
    role TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt TEXT,
    purpose TEXT,
    started_at TEXT NOT NULL,
    ms INTEGER NOT NULL,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    ok INTEGER NOT NULL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS llm_calls_trace ON llm_calls (trace_id);
CREATE TABLE IF NOT EXISTS insights (
    id TEXT PRIMARY KEY,
    company_uid TEXT NOT NULL,
    news_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    score REAL,
    relevance REAL,
    impact TEXT,
    status TEXT NOT NULL,
    trace_id TEXT,
    insight TEXT NOT NULL,
    UNIQUE (company_uid, news_id)
);
CREATE INDEX IF NOT EXISTS insights_company ON insights (company_uid, status, created_at);
CREATE TABLE IF NOT EXISTS insight_questions (
    id TEXT PRIMARY KEY,
    insight_id TEXT NOT NULL,
    question TEXT NOT NULL,
    role TEXT,
    created_at TEXT NOT NULL,
    trace_id TEXT,
    answer TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS insight_questions_insight ON insight_questions (insight_id, created_at);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dump(value):
    if value is None:
        return None
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=False, default=str)


def _load(value):
    return None if value is None else json.loads(value)


def connect(path=None):
    conn = sqlite3.connect(path or get_settings().insights_db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def get_event_analysis(conn, news_id):
    row = conn.execute("SELECT * FROM event_analyses WHERE news_id = ?", (news_id,)).fetchone()
    return None if row is None else {**dict(row), "analysis": _load(row["analysis"])}


def save_event_analysis(conn, news_id, analysis, prompt=None, model=None):
    with conn:
        conn.execute("INSERT OR REPLACE INTO event_analyses (news_id, prompt, model, created_at, analysis) "
                     "VALUES (?, ?, ?, ?, ?)", (news_id, prompt, model, _now(), _dump(analysis)))


def record_llm_call(conn, call, trace_id=None):
    values = asdict(call)
    with conn:
        conn.execute("INSERT INTO llm_calls (trace_id, role, model, prompt, purpose, started_at, ms, prompt_tokens, "
                     "completion_tokens, ok, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (trace_id, values["role"], values["model"], values["prompt"], values["purpose"],
                      values["started_at"], values["ms"], values["prompt_tokens"], values["completion_tokens"],
                      int(values["ok"]), values["error"]))


class Trace:
    def __init__(self, conn, company_uid=None, news_id=None):
        self.conn = conn
        self.id = uuid.uuid4().hex
        self.seq = 0
        with conn:
            conn.execute("INSERT INTO traces (id, company_uid, news_id, started_at) VALUES (?, ?, ?, ?)",
                         (self.id, company_uid, news_id, _now()))

    def step(self, kind, name, input=None, output=None, ms=None, error=None):
        self.seq += 1
        with self.conn:
            self.conn.execute("INSERT INTO trace_steps (trace_id, seq, kind, name, input, output, started_at, ms, "
                              "error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (self.id, self.seq, kind, name, _dump(input), _dump(output), _now(), ms, error))

    def run(self, kind, name, func, input=None):
        started = time.monotonic()
        try:
            output = func()
        except Exception as e:
            self.step(kind, name, input=input, ms=int((time.monotonic() - started) * 1000), error=str(e)[:500])
            raise
        self.step(kind, name, input=input, output=output, ms=int((time.monotonic() - started) * 1000))
        return output

    def llm_hook(self):
        return lambda call: record_llm_call(self.conn, call, self.id)

    def finish(self, status="done", error=None):
        with self.conn:
            self.conn.execute("UPDATE traces SET finished_at = ?, status = ?, error = ? WHERE id = ?",
                              (_now(), status, error, self.id))


def get_trace(conn, trace_id):
    row = conn.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
    if row is None:
        return None
    steps = [{**dict(r), "input": _load(r["input"]), "output": _load(r["output"])} for r in conn.execute(
        "SELECT kind, name, input, output, started_at, ms, error FROM trace_steps WHERE trace_id = ? ORDER BY seq",
        (trace_id,))]
    calls = [{**dict(r), "ok": bool(r["ok"])} for r in conn.execute(
        "SELECT role, model, prompt, purpose, started_at, ms, prompt_tokens, completion_tokens, ok, error "
        "FROM llm_calls WHERE trace_id = ? ORDER BY id", (trace_id,))]
    return {**dict(row), "steps": steps, "llm_calls": calls}


def trace_output(conn, trace_id, name):
    row = conn.execute("SELECT output FROM trace_steps WHERE trace_id = ? AND name = ? ORDER BY seq LIMIT 1",
                       (trace_id, name)).fetchone()
    return None if row is None else _load(row["output"])


def save_insight(conn, insight, score=None, status="ready"):
    with conn:
        row = conn.execute("SELECT id FROM insights WHERE company_uid = ? AND news_id = ?",
                           (insight.company_uid, insight.news_ids[0])).fetchone()
        insight_id = row["id"] if row else uuid.uuid4().hex
        conn.execute("INSERT OR REPLACE INTO insights (id, company_uid, news_id, created_at, score, relevance, impact, "
                     "status, trace_id, insight) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (insight_id, insight.company_uid, insight.news_ids[0], _now(), score, insight.relevance,
                      insight.impact.value, status, insight.trace_id, _dump(insight)))
    return insight_id


def _insight_row(row):
    return {**{k: row[k] for k in row.keys() if k != "insight"}, "insight": _load(row["insight"])}


def get_insight(conn, insight_id):
    row = conn.execute("SELECT * FROM insights WHERE id = ?", (insight_id,)).fetchone()
    return None if row is None else _insight_row(row)


def find_insight(conn, company_uid, news_id):
    row = conn.execute("SELECT * FROM insights WHERE company_uid = ? AND news_id = ?",
                       (company_uid, news_id)).fetchone()
    return None if row is None else _insight_row(row)


def company_feed(conn, company_uid, limit=20, offset=0, status="ready"):
    rows = conn.execute("SELECT * FROM insights WHERE company_uid = ? AND status = ? "
                        "ORDER BY score DESC, created_at DESC LIMIT ? OFFSET ?",
                        (company_uid, status, limit, offset)).fetchall()
    return [_insight_row(row) for row in rows]


def save_answer(conn, insight_id, question, answer, role=None, trace_id=None):
    answer_id = uuid.uuid4().hex
    created_at = _now()
    with conn:
        conn.execute("INSERT INTO insight_questions (id, insight_id, question, role, created_at, trace_id, answer) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (answer_id, insight_id, question, role, created_at, trace_id, _dump(answer)))
    return answer_id, created_at


def insight_questions(conn, insight_id, limit=50):
    rows = conn.execute("SELECT * FROM insight_questions WHERE insight_id = ? ORDER BY created_at, rowid LIMIT ?",
                        (insight_id, limit)).fetchall()
    return [{**{k: row[k] for k in row.keys() if k != "answer"}, "answer": _load(row["answer"])} for row in rows]


def usage(conn, since=None):
    rows = conn.execute("SELECT model, COUNT(*) AS calls, SUM(1 - ok) AS failed, "
                        "SUM(COALESCE(prompt_tokens, 0)) AS prompt_tokens, "
                        "SUM(COALESCE(completion_tokens, 0)) AS completion_tokens "
                        "FROM llm_calls WHERE started_at >= ? GROUP BY model", (since or "",)).fetchall()
    return [dict(row) for row in rows]
