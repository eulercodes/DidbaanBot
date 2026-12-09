"""Draw the README pictures from the built-in demo data (no real data involved): python scripts/make_screenshots.py"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "tests")]
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="didbaan-shots-"))

import jdatetime  # noqa: E402

import charts  # noqa: E402
import demo  # noqa: E402
import forecast  # noqa: E402

out = ROOT / "assets" / "screenshots"
out.mkdir(parents=True, exist_ok=True)
snap = demo.snapshot()
fc = forecast.build(snap, jdatetime.date(*demo.TODAY))
(out / "dashboard.png").write_bytes(charts.dashboard(snap, "1405-09"))
(out / "forecast.png").write_bytes(charts.forecast("all", fc))
(out / "spending.png").write_bytes(charts.single("spending", snap, "1405-09"))
print("wrote", ", ".join(sorted(p.name for p in out.glob("*.png"))))
