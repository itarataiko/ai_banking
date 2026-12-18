"""Where the repository's data lives. Set AI_BANKING_ROOT when running outside the repo."""

import os
from pathlib import Path

ROOT = Path(os.environ.get("AI_BANKING_ROOT", Path(__file__).resolve().parents[2]))
DATA_DIR = ROOT / "data"
POLICIES_DIR = DATA_DIR / "policies"
GOLDEN_DIR = ROOT / "evals" / "golden"
MIGRATIONS_DIR = ROOT / "db" / "migrations"
