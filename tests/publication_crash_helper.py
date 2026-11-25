"""Real-process crash driver for report publication boundary tests."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from driftdungeon.report_publication import publish


def main() -> int:
    crash_after, output_name = sys.argv[1:3]
    output_dir = Path(output_name)
    with tempfile.TemporaryDirectory(prefix="report-render-") as temporary:
        staged = Path(temporary)
        html_path = staged / "report.html"
        json_path = staged / "report.json"
        html_path.write_text("new html\n", encoding="utf-8")
        json_path.write_text('{"generation": "new"}\n', encoding="utf-8")
        publish(html_path, json_path, output_dir, _crash_after=crash_after)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
