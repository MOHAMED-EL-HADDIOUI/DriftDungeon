"""Example pipeline: deliberately naive local-date daily revenue aggregation.

The input timestamps are treated as local wall-clock timestamps. The timezone
fault changes their UTC instants while preserving a valid ISO timestamp; a
robust pipeline should normalize to UTC before choosing a revenue date.
"""

import json
import sys
from pathlib import Path

import duckdb
import polars as pl


def main(input_path: str, output_path: str) -> None:
    frame = pl.read_ndjson(input_path)
    # DuckDB performs the analytical aggregation; Polars owns tabular file IO.
    # Parameters avoid optional pandas/pyarrow conversion dependencies.
    connection = duckdb.connect()
    connection.execute("CREATE TEMPORARY TABLE events (event_time VARCHAR, amount DOUBLE)")
    connection.executemany(
        "INSERT INTO events VALUES (?, ?)",
        list(zip(frame["event_time"].to_list(), frame["amount"].to_list(), strict=True)),
    )
    result = connection.execute(
        """
        SELECT substr(event_time, 1, 10) AS day, SUM(amount) AS revenue
        FROM events
        GROUP BY day
        ORDER BY day
        """
    ).fetchall()
    output = {"daily_revenue": {day: revenue for day, revenue in result}, "row_count": len(frame)}
    Path(output_path).write_text(json.dumps(output, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: pipeline.py INPUT.jsonl OUTPUT.json")
    main(sys.argv[1], sys.argv[2])
