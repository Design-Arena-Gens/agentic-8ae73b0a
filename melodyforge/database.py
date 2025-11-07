import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Dict, Optional


class Database:
    """SQLite-backed storage for user metadata and history."""

    def __init__(self, path: str = "users.db") -> None:
        self._path = path
        self._lock = threading.Lock()
        self._init_db()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self._path, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    current_mode TEXT NOT NULL DEFAULT 'basic',
                    preferences TEXT NOT NULL DEFAULT '{}',
                    interaction_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    track_title TEXT NOT NULL,
                    source_url TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    query TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                );
                """
            )

    def ensure_user(self, user_id: int) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (user_id)
                    VALUES (?)
                    ON CONFLICT(user_id) DO NOTHING;
                    """,
                    (user_id,),
                )

    def get_user(self, user_id: int) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, current_mode, preferences, interaction_count FROM users WHERE user_id = ?;",
                (user_id,),
            ).fetchone()
            if row is None:
                return None
            preferences = {}
            try:
                preferences = json.loads(row["preferences"])
            except json.JSONDecodeError:
                preferences = {}
            return {
                "user_id": row["user_id"],
                "current_mode": row["current_mode"],
                "preferences": preferences,
                "interaction_count": row["interaction_count"],
            }

    def set_mode(self, user_id: int, mode: str) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE users
                    SET current_mode = ?, updated_at = ?
                    WHERE user_id = ?;
                    """,
                    (mode, datetime.utcnow().isoformat(), user_id),
                )

    def increment_interaction(self, user_id: int) -> int:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE users
                    SET interaction_count = interaction_count + 1,
                        updated_at = ?
                    WHERE user_id = ?;
                    """,
                    (datetime.utcnow().isoformat(), user_id),
                )
                value = conn.execute(
                    "SELECT interaction_count FROM users WHERE user_id = ?;",
                    (user_id,),
                ).fetchone()
                return int(value["interaction_count"]) if value else 0

    def store_query(self, user_id: int, query: str, mode: str) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO history (user_id, query, mode)
                    VALUES (?, ?, ?);
                    """,
                    (user_id, query, mode),
                )

    def add_download(self, user_id: int, track_title: str, source_url: Optional[str]) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO downloads (user_id, track_title, source_url)
                    VALUES (?, ?, ?);
                    """,
                    (user_id, track_title, source_url),
                )

    def update_preferences(self, user_id: int, artist: str, track_title: str) -> Dict:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT preferences FROM users WHERE user_id = ?;",
                    (user_id,),
                ).fetchone()
                preferences = {}
                if row:
                    try:
                        preferences = json.loads(row["preferences"])
                    except json.JSONDecodeError:
                        preferences = {}
                pref = preferences or {}
                artists = pref.setdefault("favorite_artists", {})
                tracks = pref.setdefault("favorite_tracks", {})
                recent = pref.setdefault("recent_queries", [])

                artists[artist] = artists.get(artist, 0) + 1
                track_key = f"{artist} - {track_title}"
                tracks[track_key] = tracks.get(track_key, 0) + 1
                recent.append(track_key)
                if len(recent) > 20:
                    recent[:] = recent[-20:]

                conn.execute(
                    """
                    UPDATE users
                    SET preferences = ?, updated_at = ?
                    WHERE user_id = ?;
                    """,
                    (json.dumps(pref), datetime.utcnow().isoformat(), user_id),
                )
                return pref

