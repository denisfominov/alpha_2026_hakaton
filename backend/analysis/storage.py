import json
import sqlite3
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone

from pydantic import BaseModel

from backend.analysis.match import HALF_LIFE_HOURS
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
    error TEXT,
    cost REAL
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
CREATE TABLE IF NOT EXISTS insight_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    insight_id TEXT NOT NULL,
    company_uid TEXT NOT NULL,
    role TEXT,
    kind TEXT NOT NULL,
    comment TEXT,
    source_url TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS insight_feedback_insight ON insight_feedback (insight_id);
CREATE INDEX IF NOT EXISTS insight_feedback_company ON insight_feedback (company_uid, kind);
CREATE TABLE IF NOT EXISTS insight_requests (
    id TEXT PRIMARY KEY,
    insight_id TEXT NOT NULL,
    company_uid TEXT NOT NULL,
    role TEXT,
    kind TEXT NOT NULL,
    comment TEXT,
    preferred_time TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS insight_requests_company ON insight_requests (company_uid, created_at);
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
    if "cost" not in {row["name"] for row in conn.execute("PRAGMA table_info(llm_calls)")}:
        conn.execute("ALTER TABLE llm_calls ADD COLUMN cost REAL")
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
                     "completion_tokens, cost, ok, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (trace_id, values["role"], values["model"], values["prompt"], values["purpose"],
                      values["started_at"], values["ms"], values["prompt_tokens"], values["completion_tokens"],
                      values["cost"], int(values["ok"]), values["error"]))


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
        "SELECT role, model, prompt, purpose, started_at, ms, prompt_tokens, completion_tokens, cost, ok, error "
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


def _current_score(row, now):
    age_hours = max((now - datetime.fromisoformat(row["created_at"])).total_seconds() / 3600, 0)
    return round((row["score"] or 0) * 0.5 ** (age_hours / HALF_LIFE_HOURS), 4)


def company_feed(conn, company_uid, limit=20, offset=0, status="ready"):
    rows = conn.execute("SELECT * FROM insights WHERE company_uid = ? AND status = ? ORDER BY created_at DESC",
                        (company_uid, status)).fetchall()
    now = datetime.now(timezone.utc)
    feed = [{**_insight_row(row), "score": _current_score(row, now)} for row in rows]
    return sorted(feed, key=lambda row: -row["score"])[offset:offset + limit]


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


def add_feedback(conn, insight_id, company_uid, kind, role=None, comment=None, source_url=None):
    with conn:
        cursor = conn.execute("INSERT INTO insight_feedback (insight_id, company_uid, role, kind, comment, source_url, "
                              "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (insight_id, company_uid, role, kind, comment, source_url, _now()))
    return cursor.lastrowid


def feedback_counts(conn, insight_id):
    rows = conn.execute("SELECT kind, COUNT(*) AS n FROM insight_feedback WHERE insight_id = ? GROUP BY kind",
                        (insight_id,)).fetchall()
    return {row["kind"]: row["n"] for row in rows}


def hidden_insights(conn, company_uid, role=None):
    rows = conn.execute("SELECT insight_id, kind FROM insight_feedback WHERE company_uid = ? "
                        "AND kind IN ('hide', 'unhide') AND (role IS NULL OR role IS ?) ORDER BY id",
                        (company_uid, role)).fetchall()
    state = {}
    for row in rows:
        state[row["insight_id"]] = row["kind"] == "hide"
    return {insight_id for insight_id, hidden in state.items() if hidden}


def feedback_events(conn, since=None):
    rows = conn.execute("SELECT f.insight_id, f.company_uid, f.role, f.kind, f.created_at, i.impact "
                        "FROM insight_feedback f LEFT JOIN insights i ON i.id = f.insight_id "
                        "WHERE f.created_at >= ? ORDER BY f.id", (since or "",)).fetchall()
    return [dict(row) for row in rows]


def question_counts(conn, since=None):
    rows = conn.execute("SELECT insight_id, COUNT(*) AS n FROM insight_questions WHERE created_at >= ? "
                        "GROUP BY insight_id", (since or "",)).fetchall()
    return {row["insight_id"]: row["n"] for row in rows}


def add_request(conn, insight_id, company_uid, kind, role=None, comment=None, preferred_time=None):
    request_id, created_at = uuid.uuid4().hex, _now()
    with conn:
        conn.execute("INSERT INTO insight_requests (id, insight_id, company_uid, role, kind, comment, preferred_time, "
                     "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (request_id, insight_id, company_uid, role, kind, comment, preferred_time, created_at))
    return {"id": request_id, "insight_id": insight_id, "kind": kind, "status": "new", "created_at": created_at}


def company_requests(conn, company_uid, limit=50):
    rows = conn.execute("SELECT * FROM insight_requests WHERE company_uid = ? ORDER BY created_at DESC LIMIT ?",
                        (company_uid, limit)).fetchall()
    return [dict(row) for row in rows]


def request_counts(conn, since=None):
    rows = conn.execute("SELECT kind, COUNT(*) AS n, COUNT(DISTINCT insight_id) AS insights FROM insight_requests "
                        "WHERE created_at >= ? GROUP BY kind", (since or "",)).fetchall()
    return {row["kind"]: {"requests": row["n"], "insights": row["insights"]} for row in rows}


def insight_status_counts(conn, since=None):
    rows = conn.execute("SELECT status, COUNT(*) AS n FROM insights WHERE created_at >= ? GROUP BY status",
                        (since or "",)).fetchall()
    return {row["status"]: row["n"] for row in rows}


def step_counts(conn, names, since=None):
    marks = ", ".join("?" * len(names))
    rows = conn.execute(f"SELECT name, COUNT(DISTINCT trace_id) AS n FROM trace_steps WHERE name IN ({marks}) "
                        f"AND started_at >= ? GROUP BY name", (*names, since or "")).fetchall()
    return {row["name"]: row["n"] for row in rows}


def usage(conn, since=None):
    rows = conn.execute("SELECT model, COUNT(*) AS calls, SUM(1 - ok) AS failed, "
                        "SUM(COALESCE(prompt_tokens, 0)) AS prompt_tokens, "
                        "SUM(COALESCE(completion_tokens, 0)) AS completion_tokens, "
                        "ROUND(SUM(COALESCE(cost, 0)), 4) AS cost_rub "
                        "FROM llm_calls WHERE started_at >= ? GROUP BY model", (since or "",)).fetchall()
    return [dict(row) for row in rows]


def spent_today(conn):
    since = datetime.now(timezone.utc).date().isoformat()
    return conn.execute("SELECT COALESCE(SUM(cost), 0) FROM llm_calls WHERE started_at >= ?", (since,)).fetchone()[0]
