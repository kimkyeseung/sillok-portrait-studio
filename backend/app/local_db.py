"""
Local SQLite store — everything that does NOT belong in the production Supabase DB:
generation queue/state, candidate metadata, and the tier/gender overrides that the
spec assumed would live in Supabase but don't exist there (see plan doc section 2).

Never touches the sillok Supabase project. Safe to delete this file at any time —
it only caches local app state; Supabase is always the source of truth for person data.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS figure_state (
    person_id       TEXT PRIMARY KEY,   -- persons.id (uuid) from Supabase
    status          TEXT NOT NULL DEFAULT 'not_started'
                    CHECK (status IN ('not_started', 'has_candidates', 'confirmed')),
    tier_override   TEXT CHECK (tier_override IN ('S', 'A', 'B')),
    gender_override TEXT CHECK (gender_override IN ('male', 'female', 'unknown')),
    previous_thumbnail_url TEXT,  -- persons.thumbnail as it was right before our last publish, for undo_publish
    previous_is_ai_generated INTEGER,  -- persons.is_ai_generated as it was right before our last publish
    has_published INTEGER NOT NULL DEFAULT 0,  -- set only by publish() — disambiguates "never published" from "published and the previous thumbnail genuinely was NULL"
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS candidates (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id       TEXT NOT NULL,
    seed            INTEGER NOT NULL,
    steps           INTEGER NOT NULL,
    width           INTEGER NOT NULL,
    height          INTEGER NOT NULL,
    style_preset    TEXT NOT NULL,
    prompt          TEXT NOT NULL,
    negative_prompt TEXT,
    model_id        TEXT NOT NULL,
    file_path       TEXT NOT NULL,       -- ./output/{person_id}/{seed}.png
    generation_seconds REAL,
    peak_memory_mb     REAL,
    is_confirmed    INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (person_id, seed)
);

CREATE TABLE IF NOT EXISTS batch_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id       TEXT NOT NULL UNIQUE,
    priority_rank   INTEGER NOT NULL,     -- lower = runs first; seeded from tier heuristic, user-reorderable
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'running', 'done', 'skipped', 'error')),
    error_message   TEXT,
    added_at        TEXT NOT NULL DEFAULT (datetime('now')),
    started_at      TEXT,
    finished_at     TEXT
);

-- 짤 모드 (app/memes.py, app/api_memes.py). Local only — never published anywhere.
CREATE TABLE IF NOT EXISTS memes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id       TEXT,                -- optional Sillok figure starring in the meme
    scene           TEXT NOT NULL,       -- user's free-form situation description
    style_preset    TEXT NOT NULL,
    aspect          TEXT NOT NULL,
    prompt          TEXT NOT NULL,       -- what was actually sent to the engine (possibly hand-edited)
    seed            INTEGER NOT NULL,
    steps           INTEGER NOT NULL,
    width           INTEGER NOT NULL,
    height          INTEGER NOT NULL,
    model_id        TEXT NOT NULL,
    file_path       TEXT NOT NULL,       -- ./output/_memes/{id}.png (raw, no captions)
    generation_seconds REAL,
    top_text        TEXT NOT NULL DEFAULT '',
    bottom_text     TEXT NOT NULL DEFAULT '',
    caption_layout  TEXT NOT NULL DEFAULT 'classic',
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def _connect() -> sqlite3.Connection:
    path: Path = settings.queue_db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(SCHEMA)
        # CREATE TABLE IF NOT EXISTS only applies on first creation — a column added to
        # SCHEMA later (previous_thumbnail_url) needs its own migration for DBs that
        # already existed before this change.
        existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(figure_state)")}
        if "previous_thumbnail_url" not in existing_cols:
            conn.execute("ALTER TABLE figure_state ADD COLUMN previous_thumbnail_url TEXT")
        if "previous_is_ai_generated" not in existing_cols:
            conn.execute("ALTER TABLE figure_state ADD COLUMN previous_is_ai_generated INTEGER")
        if "has_published" not in existing_cols:
            conn.execute("ALTER TABLE figure_state ADD COLUMN has_published INTEGER NOT NULL DEFAULT 0")


@contextmanager
def get_conn():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
