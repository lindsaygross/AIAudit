"""
Copy the files the static site needs into docs/data/.

    rules/eu_ai_act.json    -> docs/data/eu_ai_act.json
    artifacts/model.json    -> docs/data/model.json     (after training)
    artifacts/metrics.json  -> docs/data/metrics.json   (after training)

Run after editing the rules or retraining:
    python scripts/build_site.py
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "data"

COPIES = [
    (ROOT / "rules" / "eu_ai_act.json", "eu_ai_act.json"),
    (ROOT / "artifacts" / "model.json", "model.json"),
    (ROOT / "artifacts" / "metrics.json", "metrics.json"),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for source, name in COPIES:
        if source.exists():
            shutil.copyfile(source, OUT / name)
            print(f"copied {source.relative_to(ROOT)} -> docs/data/{name}")
        else:
            print(f"skipped {source.relative_to(ROOT)} (not found; run training first)")


if __name__ == "__main__":
    main()
