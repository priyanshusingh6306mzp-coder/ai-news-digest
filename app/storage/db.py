from collections.abc import Sequence
import contextlib
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from pydantic import TypeAdapter

from app.config import DB_PATH
from app.extraction_pipeline import ExtractedStory
from app.models import RunStats
from app.rank import CATEGORY_WEIGHT
from app.schemas import StoryItem

_STORY_ITEM_ADAPTER = TypeAdapter(StoryItem)

_RUN_COLS = "run_id, created_at, stats_json, status, mode, model, stop_reason, extraction_failures, clusters_skipped"
_MIGRATIONS = {
    "mode": "TEXT NOT NULL DEFAULT 'mock'",
    "model": "TEXT NOT NULL DEFAULT 'mock'",
    "stop_reason": "TEXT NOT NULL DEFAULT ''",
    "extraction_failures": "INTEGER NOT NULL DEFAULT 0",
    "clusters_skipped": "INTEGER NOT NULL DEFAULT 0",
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    stats_json TEXT NOT NULL,
    status TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'mock',
    model TEXT NOT NULL DEFAULT 'mock',
    stop_reason TEXT NOT NULL DEFAULT '',
    extraction_failures INTEGER NOT NULL DEFAULT 0,
    clusters_skipped INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS digest_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    cluster_id TEXT NOT NULL,
    section TEXT NOT NULL,
    rank_score REAL NOT NULL,
    needs_review INTEGER NOT NULL,
    item_json TEXT NOT NULL,
    UNIQUE(run_id, cluster_id)
);
"""


class DigestStore:
    """SQLite persistence for pipeline runs and verified digest items."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(self._connect()) as conn:
            with conn:
                conn.executescript(_SCHEMA_SQL)
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
                for col, ddl in _MIGRATIONS.items():
                    if col not in cols:
                        conn.execute(f"ALTER TABLE runs ADD COLUMN {col} {ddl}")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def save_run(
        self, run_id: str, stats: RunStats, items: Sequence[ExtractedStory],
        created_at: datetime | None = None, mode: str = "mock", model: str = "mock",
    ) -> str:
        ts = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        stop_reason = stats.stop_reason or ("budget_exhausted" if stats.budget_exhausted else "")
        stopped_early = stats.budget_exhausted or bool(stop_reason) or stats.clusters_skipped > 0
        # Completed only when every attempted cluster succeeded and no guard halted the loop.
        status = "completed" if (stats.extraction_failures == 0 and not stopped_early) else "partial"
        with contextlib.closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    "INSERT INTO runs (run_id, created_at, stats_json, status, mode, model, "
                    "stop_reason, extraction_failures, clusters_skipped) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(run_id) DO UPDATE SET created_at=excluded.created_at, stats_json=excluded.stats_json, "
                    "status=excluded.status, mode=excluded.mode, model=excluded.model, stop_reason=excluded.stop_reason, "
                    "extraction_failures=excluded.extraction_failures, clusters_skipped=excluded.clusters_skipped",
                    (run_id, ts, stats.model_dump_json(), status, mode, model,
                     stop_reason, stats.extraction_failures, stats.clusters_skipped),
                )
                for story in items:
                    conn.execute(
                        "INSERT OR REPLACE INTO digest_items "
                        "(run_id, cluster_id, section, rank_score, needs_review, item_json) VALUES (?, ?, ?, ?, ?, ?)",
                        (run_id, story.cluster_id, story.item.section, story.score,
                         int(story.item.needs_review), story.item.model_dump_json()),
                    )
        return run_id

    def _row_meta(self, row: sqlite3.Row) -> dict:
        return {
            "run_id": row["run_id"],
            "created_at": datetime.fromisoformat(row["created_at"]).astimezone(timezone.utc),
            "status": row["status"], "mode": row["mode"], "model": row["model"],
            "stop_reason": row["stop_reason"],
            "extraction_failures": row["extraction_failures"],
            "clusters_skipped": row["clusters_skipped"],
            "stats": RunStats.model_validate_json(row["stats_json"]),
        }

    def _load_run(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
        item_rows = conn.execute(
            "SELECT rank_score, item_json FROM digest_items WHERE run_id = ? ORDER BY rank_score DESC, cluster_id ASC",
            (row["run_id"],),
        ).fetchall()
        grouped: dict[str, list[StoryItem]] = {section: [] for section in CATEGORY_WEIGHT}
        scores: dict[str, list[float]] = {section: [] for section in CATEGORY_WEIGHT}
        for item_row in item_rows:
            parsed = _STORY_ITEM_ADAPTER.validate_json(item_row["item_json"])
            grouped.setdefault(parsed.section, []).append(parsed)
            scores.setdefault(parsed.section, []).append(float(item_row["rank_score"]))
        return {**self._row_meta(row), "items": grouped, "scores": scores}

    def get_run(self, run_id: str) -> dict | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(f"SELECT {_RUN_COLS} FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            return self._load_run(conn, row) if row is not None else None

    def get_latest_run(self) -> dict | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(f"SELECT {_RUN_COLS} FROM runs ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
            return self._load_run(conn, row) if row is not None else None

    def list_runs(self, limit: int = 10) -> list[dict]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT {_RUN_COLS} FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,),
            ).fetchall()
            return [self._row_meta(row) for row in rows]
