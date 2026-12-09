import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bot"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="didbaan-test-"))
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:test")
os.environ.setdefault("SHEET_ID", "test")
os.environ.setdefault("ALLOWED_USER_IDS", "1")
os.environ.pop("GEMINI_API_KEY", None)

import jdatetime  # noqa: E402
import pytest  # noqa: E402

import demo  # noqa: E402


@pytest.fixture(scope="session")
def snap():
    return demo.snapshot()


@pytest.fixture(scope="session")
def today():
    return jdatetime.date(*demo.TODAY)
