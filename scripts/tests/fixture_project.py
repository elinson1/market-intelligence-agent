"""A temporary copy of the project with made-up market data, for the tests.

make_project() copies the scripts, settings, specs and each market's config.yaml to a new
temporary folder and adds the invented news files, digests and history from
scripts/tests/fixtures/. Tests that use it work on a fresh clone and never read or change
the real markets/ and logs/ folders. The folder is deleted when the test ends.
"""
import atexit
import shutil
import tempfile
from pathlib import Path

REAL_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def make_project(prefix="market_agent_test_"):
    """Returns the root of a new temporary project."""
    root = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    shutil.copytree(REAL_ROOT / "scripts", root / "scripts",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    shutil.copytree(REAL_ROOT / "specs", root / "specs")
    (root / ".claude").mkdir()
    shutil.copy2(REAL_ROOT / ".claude" / "settings.json", root / ".claude" / "settings.json")
    shutil.copy2(REAL_ROOT / "CLAUDE.md", root / "CLAUDE.md")
    (root / "logs").mkdir()
    shutil.copytree(FIXTURES / "markets", root / "markets")
    for market in (root / "markets").iterdir():
        shutil.copy2(REAL_ROOT / "markets" / market.name / "config.yaml", market / "config.yaml")
    return root
