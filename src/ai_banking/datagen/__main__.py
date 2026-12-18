"""python -m ai_banking.datagen --seed 42 --out build [--golden evals/golden]"""

import argparse
import json
from pathlib import Path

from ai_banking.datagen.build import build
from ai_banking.paths import GOLDEN_DIR, ROOT


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate BankB's synthetic data.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=ROOT / "build")
    parser.add_argument("--golden", type=Path, default=GOLDEN_DIR)
    args = parser.parse_args(argv)
    manifest = build(args.seed, args.out, args.golden)
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
