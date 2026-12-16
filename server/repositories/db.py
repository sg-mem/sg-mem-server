"""运行时数据库：sqlite 连接、schema 迁移与事务助手。

运行数据（用户/空间/成员/密钥/审计）入库，记忆正文继续以 Markdown 落盘。
单进程 + WAL 足够；每次操作开一个连接，用完即关。
"""

from __future__ import annotations

import datetime
import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator


DB_NAME = "runtime.db"
SCHEMA_VERSION = 12

# 单进程内串行化写事务，避免自动重启窗口/多线程下 BEGIN IMMEDIATE 互相等待。
_WRITE_LOCK = threading.RLock()

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id               TEXT PRIMARY KEY,
  name             TEXT NOT NULL UNIQUE,
  role             TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin','user')),
  password_hash    TEXT NOT NULL,
  status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  last_login_at    TEXT
);

CREATE TABLE IF NOT EXISTS spaces (
  id             TEXT PRIMARY KEY,
  name           TEXT NOT NULL,
  owner_user_id  TEXT NOT NULL REFERENCES users(id),
  status         TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active','archived','migrating','trashed')),
  storage_mode   TEXT NOT NULL DEFAULT 'managed'
                 CHECK (storage_mode IN ('managed','custom')),
  storage_path   TEXT NOT NULL,
  settings_json  TEXT NOT NULL DEFAULT '{}',
  trashed_at     TEXT,
  trashed_from   TEXT,
  trashed_to     TEXT,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_spaces_owner ON spaces(owner_user_id, status);
CREATE INDEX IF NOT EXISTS idx_spaces_trashed ON spaces(trashed_at);

CREATE TABLE IF NOT EXISTS space_members (
  space_id      TEXT NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
  user_id       TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role          TEXT NOT NULL CHECK (role IN ('owner','admin','writer','reader')),
  memory_access TEXT NOT NULL DEFAULT 'self' CHECK (memory_access IN ('self','all')),
  joined_at     TEXT NOT NULL,
  invited_by    TEXT,
  PRIMARY KEY (space_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_members_user ON space_members(user_id);

CREATE TABLE IF NOT EXISTS api_keys (
  id               TEXT PRIMARY KEY,
  name             TEXT NOT NULL,
  owner_user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  key_hash         TEXT NOT NULL UNIQUE,
  key_hint         TEXT NOT NULL DEFAULT '',
  status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','revoked')),
  created_at       TEXT NOT NULL,
  last_used_at     TEXT,
  expires_at       TEXT,
  revoked_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_keys_owner ON api_keys(owner_user_id, status);

CREATE TABLE IF NOT EXISTS api_key_grants (
  key_id     TEXT NOT NULL REFERENCES api_keys(id) ON DELETE CASCADE,
  space_id   TEXT NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
  permission TEXT NOT NULL CHECK (permission IN ('read','write')),
  created_at TEXT NOT NULL,
  PRIMARY KEY (key_id, space_id)
);
CREATE INDEX IF NOT EXISTS idx_grants_space ON api_key_grants(space_id);

CREATE TABLE IF NOT EXISTS audit_events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            TEXT NOT NULL,
  actor_kind    TEXT NOT NULL,
  actor_user_id TEXT,
  api_key_id    TEXT,
  space_id      TEXT,
  action        TEXT NOT NULL,
  target        TEXT,
  detail_json   TEXT,
  request_id    TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_events(ts);
CREATE INDEX IF NOT EXISTS idx_audit_space ON audit_events(space_id, ts)
"""
SCHEMA_V3 = """
CREATE TABLE IF NOT EXISTS llm_calls (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            TEXT NOT NULL,
  scope         TEXT,
  space_id      TEXT,
  model         TEXT,
  endpoint      TEXT,
  status        TEXT NOT NULL CHECK (status IN ('ok','error')),
  http_status   INTEGER,
  duration_ms   INTEGER NOT NULL DEFAULT 0,
  prompt_chars  INTEGER,
  output_chars  INTEGER,
  params_json   TEXT,
  error         TEXT
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_ts ON llm_calls(ts);
CREATE INDEX IF NOT EXISTS idx_llm_calls_space ON llm_calls(space_id, ts);

CREATE TABLE IF NOT EXISTS embed_calls (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            TEXT NOT NULL,
  scope         TEXT,
  space_id      TEXT,
  kind          TEXT,
  model         TEXT,
  status        TEXT NOT NULL CHECK (status IN ('ok','error')),
  duration_ms   INTEGER NOT NULL DEFAULT 0,
  inputs        INTEGER,
  chars         INTEGER,
  dims          INTEGER,
  error         TEXT
);
CREATE INDEX IF NOT EXISTS idx_embed_calls_ts ON embed_calls(ts);
CREATE INDEX IF NOT EXISTS idx_embed_calls_space ON embed_calls(space_id, ts)
"""


SCHEMA_V9 = """
CREATE TABLE IF NOT EXISTS skill_usage (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ts              TEXT NOT NULL,
  space_id        TEXT NOT NULL,
  layer           TEXT NOT NULL DEFAULT 'space' CHECK (layer IN ('self','space')),
  skill_name      TEXT NOT NULL,
  skill_owner_id  TEXT NOT NULL DEFAULT '',
  version         INTEGER NOT NULL,
  event           TEXT NOT NULL CHECK (event IN ('recall','read')),
  user_id         TEXT,
  api_key_id      TEXT,
  surface         TEXT
);
CREATE INDEX IF NOT EXISTS idx_skill_usage_skill
  ON skill_usage(space_id, layer, skill_name, ts);
CREATE INDEX IF NOT EXISTS idx_skill_usage_ts ON skill_usage(ts)
"""


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def db_path(data_root: str) -> str:
    return os.path.join(data_root, DB_NAME)


def connect(data_root: str) -> sqlite3.Connection:
    """打开一个连接：Row 工厂 + WAL + 外键 + 忙等待。"""
    path = db_path(data_root)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def connection(data_root: str) -> Iterator[sqlite3.Connection]:
    conn = connect(data_root)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_tx(data_root: str) -> Iterator[sqlite3.Connection]:
    """写事务：BEGIN IMMEDIATE，异常回滚，进程内串行。"""
    with _WRITE_LOCK:
        conn = connect(data_root)
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def schema_version(data_root: str) -> int:
    if not os.path.isfile(db_path(data_root)):
        return 0
    with connection(data_root) as conn:
        try:
            value = get_meta(conn, "schema_version")
        except sqlite3.DatabaseError:
            return 0
    return int(value or 0)


SCHEMA_V4 = """
CREATE TABLE IF NOT EXISTS agent_sessions (
  id         TEXT PRIMARY KEY,
  space_id   TEXT NOT NULL,
  user_id    TEXT NOT NULL,
  title      TEXT NOT NULL DEFAULT '新对话',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_sessions_lookup
  ON agent_sessions(space_id, user_id, updated_at);

CREATE TABLE IF NOT EXISTS agent_messages (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id     TEXT NOT NULL,
  role           TEXT NOT NULL CHECK (role IN ('user','assistant')),
  content        TEXT NOT NULL DEFAULT '',
  reasoning      TEXT,
  steps_json     TEXT,
  citations_json TEXT,
  evidence_json  TEXT,
  note           TEXT,
  interrupted    INTEGER NOT NULL DEFAULT 0,
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, id)
"""


def init_db(data_root: str) -> dict[str, Any]:
    """建库并按版本迁移；首次创建返回 ``{created: True}``。"""
    exists = os.path.isfile(db_path(data_root))
    current = schema_version(data_root) if exists else 0
    created = not exists
    if exists and current and current > SCHEMA_VERSION:
        raise SystemExit(
            f"runtime.db 的 schema 版本是 {current}，高于当前程序支持的 {SCHEMA_VERSION}；"
            "请使用匹配版本的服务，或从备份恢复。")
    with write_tx(data_root) as conn:
        if current < 1:
            for statement in _statements(SCHEMA_V1):
                conn.execute(statement)
            set_meta(conn, "schema_version", "1")
            current = 1
        if current < 2:
            conn.execute(
                "ALTER TABLE spaces ADD COLUMN provider_policy_json TEXT NOT NULL DEFAULT '{}'")
            set_meta(conn, "schema_version", "2")
            current = 2
        if current < 3:
            for statement in _statements(SCHEMA_V3):
                conn.execute(statement)
            set_meta(conn, "schema_version", "3")
            current = 3
        if current < 4:
            for statement in _statements(SCHEMA_V4):
                conn.execute(statement)
            set_meta(conn, "schema_version", "4")
            current = 4
        if current < 5:
            conn.execute("ALTER TABLE llm_calls ADD COLUMN request_json TEXT")
            conn.execute("ALTER TABLE llm_calls ADD COLUMN response_json TEXT")
            set_meta(conn, "schema_version", "5")
            current = 5
        if current < 6:
            conn.execute("ALTER TABLE llm_calls ADD COLUMN prompt_tokens INTEGER")
            conn.execute("ALTER TABLE llm_calls ADD COLUMN completion_tokens INTEGER")
            set_meta(conn, "schema_version", "6")
            current = 6
        if current < 7:
            conn.execute("ALTER TABLE agent_sessions ADD COLUMN lock_until INTEGER")
            set_meta(conn, "schema_version", "7")
            current = 7
        if current < 8:
            conn.execute("ALTER TABLE embed_calls ADD COLUMN request_json TEXT")
            conn.execute("ALTER TABLE embed_calls ADD COLUMN response_json TEXT")
            set_meta(conn, "schema_version", "8")
            current = 8
        if current < 9:
            for statement in _statements(SCHEMA_V9):
                conn.execute(statement)
            set_meta(conn, "schema_version", "9")
            current = 9
        if current < 10:
            conn.execute("ALTER TABLE users ADD COLUMN locale TEXT NOT NULL DEFAULT ''")
            set_meta(conn, "schema_version", "10")
            current = 10
        if current < 11:
            conn.execute("ALTER TABLE api_keys ADD COLUMN key_secret TEXT NOT NULL DEFAULT ''")
            set_meta(conn, "schema_version", "11")
            current = 11
        if current < 12:
            conn.execute("ALTER TABLE users ADD COLUMN nickname TEXT NOT NULL DEFAULT ''")
            conn.execute("UPDATE users SET nickname = name WHERE nickname = ''")
            set_meta(conn, "schema_version", "12")
            current = 12
    return {"created": created, "version": SCHEMA_VERSION, "path": db_path(data_root)}


def _statements(script: str) -> list[str]:
    return [chunk.strip() for chunk in script.split(";") if chunk.strip()]
