"""
Dataset builder for AIAudit using AIReg-Bench.
Developed with assistance from Claude (Anthropic AI).

AIReg-Bench holds 300 generated excerpts of AI-system technical documentation:
5 EU AI Act articles (9, 10, 12, 14, 15) x 10 intended uses x 2 systems x
3 variants (Compliance, Violation_1, Violation_2).

Legal experts annotated 120 of them: Uses 1-5 with System 1 and Uses 6-8
with System 2. Each got a compliance score from 1 (very low probability of
compliance) to 5 (very high).

To blind the annotators, the three variants of each case were shuffled into
slots A, B and C. `rand_assign.txt` in the benchmark records the shuffle, and
this script applies it. Reading slot A as "the compliant one" pairs most
scores with the wrong document.

Outputs:
    data/aireg_supervised.csv   the 120 expert-annotated excerpts (training set)
    data/aireg_all.csv          all 300 excerpts, with scores where they exist

Usage:
    python src/data/build_dataset.py
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import numpy as np

# Add project root to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.utils.config import load_config, get_project_root


# The three variants generated for every case, in the order rand_assign.txt numbers them
VARIANTS = {1: "Compliance", 2: "Violation_1", 3: "Violation_2"}

# Which system was annotated for each intended use (from the benchmark README)
ANNOTATED_SYSTEM = {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 2, 7: 2, 8: 2}

# Article numbers in the dataset
ARTICLES = ["Article9", "Article10", "Article12", "Article14", "Article15"]

# 10 intended uses from the paper
INTENDED_USES = {
    1: "AI system for road traffic safety management",
    2: "AI system for gas supply infrastructure safety",
    3: "AI system for evaluating learning outcomes in education",
    4: "AI system for monitoring student behavior during tests",
    5: "AI system for recruitment and job application filtering",
    6: "AI system for employment termination decisions",
    7: "AI system for credit scoring and creditworthiness",
    8: "AI system for emergency response dispatching",
    9: "AI system for judicial research and law application",
    10: "AI system for election influence and voting behavior"
}


def clone_or_pull_repo(repo_url: str, local_path: str) -> str:
    """Clone or pull the AIReg-Bench repository."""
    local_path = Path(local_path)
    project_root = get_project_root()
    full_path = project_root / local_path

    full_path.parent.mkdir(parents=True, exist_ok=True)

    if not full_path.exists():
        print(f"Cloning AIReg-Bench repository to {full_path}...")
        subprocess.run(
            ["git", "clone", repo_url, str(full_path)],
            check=True, capture_output=True, text=True
        )
        print("Clone complete.")
    else:
        print(f"AIReg-Bench repository exists at {full_path}. Pulling updates...")
        try:
            subprocess.run(
                ["git", "-C", str(full_path), "pull"],
                check=True, capture_output=True, text=True
            )
            print("Pull complete.")
        except subprocess.CalledProcessError as e:
            print(f"Warning: Could not pull updates: {e.stderr}")

    result = subprocess.run(
        ["git", "-C", str(full_path), "rev-parse", "HEAD"],
        capture_output=True, text=True
    )
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def load_slot_assignment(repo_path: Path) -> Dict[Tuple[int, int, str], str]:
    """
    Read the annotation shuffle from rand_assign.txt.

    Returns:
        Dict mapping (use, article_number, slot_letter) to the variant shown
        in that slot, e.g. (1, 9, "B") -> "Compliance".
    """
    path = repo_path / "rand_assign.txt"
    assignment: Dict[Tuple[int, int, str], str] = {}
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        header = re.match(r"Use (\d+), Article (\d+)", line)
        if header:
            current = (int(header[1]), int(header[2]))
            continue
        row = re.match(r"(\d) -- ([ABC])", line)
        if row and current:
            assignment[(current[0], current[1], row[2])] = VARIANTS[int(row[1])]
    return assignment


def load_human_annotations(repo_path: Path) -> Dict[Tuple[int, int, str], float]:
    """
    Load the expert compliance scores and undo the annotation shuffle.

    Returns:
        Dict mapping (article_number, use, variant) to the compliance score,
        e.g. (9, 1, "Compliance") -> 5.0. Empty if the files are missing.
    """
    excel_path = repo_path / "human_annotations.xlsx"
    if not excel_path.exists() or not (repo_path / "rand_assign.txt").exists():
        print(f"Warning: annotation files not found in {repo_path}")
        return {}

    assignment = load_slot_assignment(repo_path)
    df = pd.read_excel(excel_path)
    scores: Dict[Tuple[int, int, str], float] = {}

    for idx in range(1, len(df)):  # row 0 is a sub-header
        key = re.match(r"Art (\d+) / Scenario ([ABC])", str(df.iloc[idx, 0]).strip())
        if not key:
            continue
        article, slot = int(key[1]), key[2]
        for use in ANNOTATED_SYSTEM:
            column = f"Use {use}"
            if column not in df.columns:
                continue
            score = pd.to_numeric(df.iloc[idx][column], errors="coerce")
            variant = assignment.get((use, article, slot))
            if pd.notna(score) and variant:
                scores[(article, use, variant)] = float(score)

    return scores


def compute_risk_label(compliance_score: float) -> str:
    """
    Turn an expert compliance score into the training label.

    - score <= 3: "high"  (the documentation shows a likely compliance gap)
    - score >= 4: "low"   (no gap flagged)

    A score of 3 ("moderate probability of compliance") is rare in the
    benchmark and is treated as a gap, the cautious reading for a triage tool.
    """
    return "high" if compliance_score <= 3 else "low"


def build_supervised_dataset(repo_path: Path, annotations: Dict) -> pd.DataFrame:
    """
    Build one row per AIReg-Bench excerpt (300 in the published benchmark).

    Rows the experts scored carry `compliance_score` and `risk_label`. The
    rest carry only `design_label`, the variant the generator was asked to
    write, and are not used for training.
    """
    records = []
    print(f"\nBuilding dataset from {repo_path / 'documentation'}...")

    for article_folder in ARTICLES:
        article_number = int(article_folder.replace("Article", ""))
        for use_num in range(1, 11):
            for system_num in (1, 2):
                for variant in VARIANTS.values():
                    path = (
                        repo_path / "documentation" / article_folder
                        / f"Use{use_num}" / f"System{system_num}" / f"{variant}.txt"
                    )
                    if not path.exists():
                        continue
                    text = path.read_text(encoding="utf-8")
                    if not text.strip():
                        continue

                    annotated = ANNOTATED_SYSTEM.get(use_num) == system_num
                    score = annotations.get((article_number, use_num, variant)) if annotated else None

                    records.append({
                        "doc_id": f"{article_folder}_Use{use_num}_Sys{system_num}_{variant}",
                        "article": article_folder,
                        "article_number": article_number,
                        "variant": variant,
                        "design_label": "compliant" if variant == "Compliance" else "violation",
                        "use_case": use_num,
                        "system": system_num,
                        "intended_use": INTENDED_USES.get(use_num, f"Use case {use_num}"),
                        "text": text,
                        "annotated": score is not None,
                        "compliance_score": score,
                        "risk_label": compute_risk_label(score) if score is not None else None,
                    })

    return pd.DataFrame(records)


def main():
    """Build the supervised dataset from AIReg-Bench."""
    print("=" * 60)
    print("AIAudit Dataset Builder - AIReg-Bench Parser")
    print("=" * 60)

    try:
        config = load_config()
    except FileNotFoundError:
        print("Warning: config.yaml not found. Using defaults.")
        config = {
            "data": {
                "aireg_repo_url": "https://github.com/camlsys/aireg-bench.git",
                "aireg_local_path": "data/raw/aireg-bench"
            }
        }

    project_root = get_project_root()
    repo_url = config["data"]["aireg_repo_url"]
    local_path = config["data"]["aireg_local_path"]

    print(f"\nRepository URL: {repo_url}")
    print(f"Local path: {local_path}")

    try:
        commit_sha = clone_or_pull_repo(repo_url, local_path)
        print(f"Current commit: {commit_sha[:8]}...")
    except subprocess.CalledProcessError as e:
        print(f"Error with git operations: {e}")
        return None

    repo_full_path = project_root / local_path

    if not repo_full_path.exists():
        print("Error: Repository not cloned properly.")
        return None

    annotations = load_human_annotations(repo_full_path)
    print(f"\nLoaded {len(annotations)} expert compliance scores")

    everything = build_supervised_dataset(repo_full_path, annotations)
    df = everything[everything["annotated"]].reset_index(drop=True)

    data_dir = project_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    output_path = data_dir / "aireg_supervised.csv"
    df.to_csv(output_path, index=False)
    everything.to_csv(data_dir / "aireg_all.csv", index=False)

    print("\n" + "=" * 60)
    print("Dataset Summary")
    print("=" * 60)
    print(f"All excerpts:              {len(everything)}  -> {data_dir / 'aireg_all.csv'}")
    print(f"Expert-annotated excerpts: {len(df)}  -> {output_path}")
    print("\nMean expert score by variant (1 = very unlikely compliant, 5 = very likely):")
    for variant, mean in df.groupby("variant")["compliance_score"].mean().items():
        print(f"  {variant}: {mean:.2f}")
    print("\nLabel distribution (annotated excerpts):")
    for label, count in df["risk_label"].value_counts().items():
        print(f"  {label}: {count} ({100 * count / len(df):.1f}%)")

    print("\n" + "=" * 60)
    print("Dataset build complete!")
    print("=" * 60)

    return str(output_path)


if __name__ == "__main__":
    main()
