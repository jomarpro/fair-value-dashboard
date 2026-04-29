from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg


@dataclass
class Run:
    run_id: int
    rows: int = 0

    def set_rows(self, n: int) -> None:
        self.rows = n


@contextmanager
def scraper_run(conn: psycopg.Connection, scraper: str) -> Generator[Run, None, None]:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO scraper_runs (scraper, status) VALUES (%s, 'running') RETURNING run_id",
            (scraper,),
        )
        row = cur.fetchone()
        assert row is not None
        run_id = row[0]
    conn.commit()

    run = Run(run_id=run_id)
    try:
        yield run
    except Exception as exc:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE scraper_runs SET finished_at = now(), status = 'failed', error = %s "
                "WHERE run_id = %s",
                (str(exc), run_id),
            )
        conn.commit()
        raise
    else:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE scraper_runs SET finished_at = now(), status = 'success', "
                "rows_written = %s WHERE run_id = %s",
                (run.rows, run_id),
            )
        conn.commit()
