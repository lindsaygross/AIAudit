"""
Pure-Python scorer for the exported model (model.json).

Reproduces the scikit-learn pipeline with nothing but the standard library,
which keeps the exported weights honest: the same arithmetic runs in the
browser (docs/assets/engine.js) and the tests compare all three.
"""

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Union

TOKEN = re.compile(r"\b\w\w+\b")


def load_json_model(path: Union[str, Path]) -> Dict[str, Any]:
    """Load model.json and build the lookup tables."""
    with open(path, "r", encoding="utf-8") as f:
        model = json.load(f)
    model["_index"] = {term: i for i, term in enumerate(model["terms"])}
    model["_stop"] = set(model["stop_words"])
    return model


def gap_probability(model: Dict[str, Any], text: str) -> float:
    """Probability that the text shows a compliance gap (the "high" label)."""
    tokens = [t for t in TOKEN.findall(text.lower()) if t not in model["_stop"]]
    counts: Dict[int, int] = {}
    low, high = model["ngram_range"]
    for n in range(low, high + 1):
        for j in range(len(tokens) - n + 1):
            i = model["_index"].get(" ".join(tokens[j:j + n]))
            if i is not None:
                counts[i] = counts.get(i, 0) + 1

    weights = {
        i: (1 + math.log(c) if model["sublinear_tf"] else c) * model["idf"][i]
        for i, c in counts.items()
    }
    norm = math.sqrt(sum(w * w for w in weights.values())) or 1.0
    z = model["intercept"] + sum(w / norm * model["coef"][i] for i, w in weights.items())
    p_positive = 1 / (1 + math.exp(-z))
    return 1 - p_positive if model["positive_class"] == "low" else p_positive
