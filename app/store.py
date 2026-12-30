import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

from app.models import Deployment, DeploymentCreate

SCHEMA = """
CREATE TABLE IF NOT EXISTS deployments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_name TEXT NOT NULL,
    image TEXT NOT NULL,
    environment TEXT NOT NULL,
    replicas INTEGER NOT NULL,
    port INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'requested',
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
-- Only one rollout at a time for each app and environment.
CREATE UNIQUE INDEX IF NOT EXISTS one_active_rollout
    ON deployments (app_name, environment)
    WHERE status IN ('requested', 'deploying');
"""


class Busy(Exception):
    pass


class Store:
    def __init__(self, path: str):
        self.path = path
        with self._connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:  # commits, or rolls back on error
                yield db
        finally:
            db.close()

    def create(self, payload: DeploymentCreate) -> Deployment:
        data = payload.model_dump()
        data["created_at"] = datetime.now(UTC).isoformat()
        try:
            with self._connect() as db:
                cursor = db.execute(
                    "INSERT INTO deployments "
                    "(app_name, image, environment, replicas, port, created_at) VALUES "
                    "(:app_name, :image, :environment, :replicas, :port, :created_at)",
                    data,
                )
        except sqlite3.IntegrityError as error:
            raise Busy from error
        return self.get(cursor.lastrowid)

    def get(self, deployment_id: int) -> Deployment | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM deployments WHERE id = ?", (deployment_id,)).fetchone()
        return Deployment(**dict(row)) if row else None

    def list(self, limit: int = 50) -> list[Deployment]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM deployments ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [Deployment(**dict(row)) for row in rows]

    def set_status(self, deployment_id: int, status: str, message: str = "") -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE deployments SET status = ?, message = ? WHERE id = ?",
                (status, message, deployment_id),
            )

    def fail_interrupted(self) -> None:
        """A restart kills running rollouts, so don't leave them stuck forever."""
        with self._connect() as db:
            db.execute(
                "UPDATE deployments SET status = 'failed', "
                "message = 'interrupted by a restart, check the cluster' "
                "WHERE status IN ('requested', 'deploying')"
            )

    def counts(self) -> dict[str, int]:
        with self._connect() as db:
            rows = db.execute("SELECT status, COUNT(*) FROM deployments GROUP BY status")
            return dict(rows.fetchall())
