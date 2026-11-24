import json
import sqlite3
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class RequestState:
    """Server-side record of one request. Only confirmed state + facts go back to the model."""

    request_id: str
    original_input: dict
    created_at: str = field(default_factory=_now)
    confirmed: dict = field(default_factory=dict)
    missing_fields: list[str] = field(default_factory=list)
    facts: list[dict] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)
    status: str = "new"


class StateStore:
    """SQLite store. One row per request, the state itself kept as JSON."""

    def __init__(self, path: str | Path = "state.db"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS request_state ("
            "request_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL)"
        )
        self._db.commit()

    def save(self, state: RequestState) -> None:
        """Insert or overwrite the state of state.request_id."""
        data = json.dumps(asdict(state), ensure_ascii=False)
        with self._lock:
            self._db.execute(
                "INSERT INTO request_state (request_id, created_at, data) VALUES (?, ?, ?) "
                "ON CONFLICT(request_id) DO UPDATE SET data = excluded.data",
                (state.request_id, state.created_at, data),
            )
            self._db.commit()

    def get(self, request_id: str) -> RequestState:
        """Load a state. Raises KeyError for an unknown request_id."""
        with self._lock:
            row = self._db.execute(
                "SELECT data FROM request_state WHERE request_id = ?", (request_id,)
            ).fetchone()
        if row is None:
            raise KeyError(request_id)
        return RequestState(**json.loads(row[0]))

    def close(self) -> None:
        with self._lock:
            self._db.close()
