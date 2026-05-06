"""Apply numbered SQL migrations from db/migrations/ in order.

Tracks applied migrations in a `schema_migrations` table so re-runs are
idempotent. Each migration file owns its own BEGIN/COMMIT, so we open the
connection in autocommit mode and let each file form its own transaction.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import psycopg

from shared.db import get_conn

logger = logging.getLogger("migrate")

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "db" / "migrations"

ENSURE_TRACKING_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  filename   TEXT        PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def discover_migrations() -> list[Path]:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"no .sql files in {MIGRATIONS_DIR}")
    return files


def already_applied(conn: psycopg.Connection) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations")
        return {row[0] for row in cur.fetchall()}


def apply_one(conn: psycopg.Connection, path: Path) -> None:
    sql = path.read_text()
    with conn.cursor() as cur:
        cur.execute(sql)
        cur.execute(
            "INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,)
        )
    logger.info("applied %s", path.name)


def mark_applied(conn: psycopg.Connection, filenames: list[str]) -> int:
    # One-shot bootstrap for environments where migrations were applied out
    # of band (e.g., via the Supabase SQL editor before this runner existed).
    # Records filenames in schema_migrations without executing the SQL.
    known = {p.name for p in discover_migrations()}
    unknown = [f for f in filenames if f not in known]
    if unknown:
        raise ValueError(f"unknown migration file(s): {', '.join(unknown)}")
    with conn.cursor() as cur:
        for f in filenames:
            cur.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s) "
                "ON CONFLICT DO NOTHING",
                (f,),
            )
            logger.info("marked applied: %s", f)
    return len(filenames)


def main(dry_run: bool, to_mark: list[str] | None = None) -> int:
    conn = get_conn()
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(ENSURE_TRACKING_TABLE)

        if to_mark:
            return mark_applied(conn, to_mark)

        applied = already_applied(conn)
        files = discover_migrations()
        pending = [p for p in files if p.name not in applied]

        if not pending:
            logger.info("nothing to apply (%d already recorded)", len(applied))
            return 0

        logger.info("pending: %s", ", ".join(p.name for p in pending))
        if dry_run:
            logger.info("dry-run: not applying")
            return 0

        for path in pending:
            apply_one(conn, path)
        return len(pending)
    finally:
        conn.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    parser = argparse.ArgumentParser(description="Apply pending DB migrations.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List pending migrations without applying.",
    )
    parser.add_argument(
        "--mark-applied",
        nargs="+",
        metavar="FILENAME",
        help="Record these migration filenames as already applied without "
             "executing their SQL. For bootstrapping environments where "
             "migrations were applied out of band.",
    )
    args = parser.parse_args()
    n = main(args.dry_run, args.mark_applied)
    logger.info("done: %d migrations processed", n)
    sys.exit(0)
