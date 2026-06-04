from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.models.domain import DashboardSnapshot


class SnapshotRepository:
    def __init__(self, database_path: Optional[str] = None) -> None:
        self.database_path = Path(database_path or settings.database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS trader_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    generated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            connection.commit()

    def save_snapshot(self, snapshot: DashboardSnapshot) -> None:
        payload = snapshot.model_dump_json()
        with self._connect() as connection:
            connection.execute("DELETE FROM trader_snapshots")
            connection.execute(
                "INSERT INTO trader_snapshots (generated_at, payload) VALUES (?, ?)",
                (snapshot.generated_at.isoformat(), payload),
            )
            connection.commit()

    def load_snapshot(self) -> Optional[DashboardSnapshot]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM trader_snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return DashboardSnapshot.model_validate(json.loads(row["payload"]))

    def reset(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM trader_snapshots")
            connection.commit()
