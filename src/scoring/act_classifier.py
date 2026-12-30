"""
EU AI Act classifier for AIAudit.

Follows the order in which the Act itself decides what applies to a system:

1. Scope (Art. 2)
2. Prohibited practices (Art. 5)
3. High-risk classification (Art. 6, Annex I and Annex III, with the
   Art. 6(3) exemption and its profiling override)
4. Transparency obligations (Art. 50)
5. General-purpose AI model obligations (Art. 53 and 55), which sit alongside
   the system's own category
6. Otherwise minimal risk

Every question, option, obligation and date comes from rules/eu_ai_act.json.
The browser version in docs/assets/engine.js reads the same file and
tests/test_act_classifier.py checks the two agree.

This is a screening aid, not legal advice.
"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

RULES_PATH = Path(__file__).resolve().parents[2] / "rules" / "eu_ai_act.json"

DEFAULT_ANSWERS: Dict[str, Any] = {
    "role": "provider",
    "eu_nexus": True,
    "exclusions": [],
    "prohibited": [],
    "annex_i": False,
    "annex_iii": [],
    "profiling": False,
    "exemption": [],
    "transparency": [],
    "gpai": "no",
    "public_or_credit": False,
}


@lru_cache(maxsize=1)
def load_rules(path: Optional[str] = None) -> Dict[str, Any]:
    """Load the rules file (cached)."""
    with open(path or RULES_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _question(rules: Dict[str, Any], question_id: str) -> Dict[str, Any]:
    return next(q for q in rules["questions"] if q["id"] == question_id)


def _options(rules: Dict[str, Any], question_id: str) -> Dict[str, Dict[str, Any]]:
    return {o["id"]: o for o in _question(rules, question_id).get("options", [])}


def normalise_answers(rules: Dict[str, Any], answers: Dict[str, Any]) -> Dict[str, Any]:
    """Fill in defaults and reject ids the rules file does not define."""
    unknown = set(answers) - set(DEFAULT_ANSWERS)
    if unknown:
        raise ValueError(f"Unknown answer keys: {sorted(unknown)}")

    merged = {**DEFAULT_ANSWERS, **answers}
    for question in rules["questions"]:
        qid, value = question["id"], merged[question["id"]]
        if question["type"] == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"'{qid}' must be true or false")
            continue
        valid = {o["id"] for o in question["options"]}
        chosen = [value] if question["type"] == "single" else list(value)
        bad = [c for c in chosen if c not in valid]
        if bad:
            raise ValueError(f"'{qid}' has unknown option(s): {bad}")
    return merged


def classify(answers: Dict[str, Any], today: Optional[str] = None,
             rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Classify an AI system under the EU AI Act.

    Args:
        answers: Answers keyed by question id. Missing keys take the defaults
            in DEFAULT_ANSWERS.
        today: ISO date used to decide which obligations already apply.
            Defaults to the current date.
        rules: Rules dictionary. Defaults to rules/eu_ai_act.json.

    Returns:
        Dict with the tier, the reasoning trail and the obligations.
    """
    rules = rules or load_rules()
    a = normalise_answers(rules, answers)
    today = today or date.today().isoformat()
    dates = rules["dates"]

    is_provider = a["role"] in ("provider", "both")
    is_deployer = a["role"] in ("deployer", "both")
    trail: List[Dict[str, Any]] = []
    obligations: List[Dict[str, Any]] = []

    def step(name: str, finding: str, article: str, hit: bool) -> None:
        trail.append({"step": name, "finding": finding, "article": article, "hit": hit})

    def add(items: List[Dict[str, Any]], group: str, owner: str, default_date: Optional[str]) -> None:
        for item in items:
            applies_from = dates[item["date"]] if "date" in item else default_date
            obligations.append({
                "id": item["id"],
                "title": item["title"],
                "article": item["article"],
                "summary": item["summary"],
                "group": group,
                "owner": owner,
                "yours": owner == "all" or (owner == "provider" and is_provider)
                         or (owner == "deployer" and is_deployer),
                "applies_from": applies_from,
                "in_force": applies_from is not None and applies_from <= today,
                "evidence": bool(item.get("evidence")),
                "optional": bool(item.get("optional")),
            })

    def result(tier: str) -> Dict[str, Any]:
        return {
            "tier": tier,
            "label": rules["tiers"][tier]["label"],
            "summary": rules["tiers"][tier]["summary"],
            "role": a["role"],
            "gpai": a["gpai"] != "no" and tier != "out_of_scope",
            "trail": trail,
            "obligations": obligations,
            "as_of": today,
        }

    # 1. Scope
    exclusions = _options(rules, "exclusions")
    if not a["eu_nexus"]:
        step("Scope", "No link to the EU market or to people in the EU.", "Art. 2(1)", True)
        return result("out_of_scope")
    if a["exclusions"]:
        for key in a["exclusions"]:
            step("Scope", f"Excluded: {exclusions[key]['label']}.", exclusions[key]["article"], True)
        return result("out_of_scope")
    step("Scope", "The system is within the Act's territorial and material scope.", "Art. 2", False)

    add(rules["obligations"]["all"], "general", "all", None)

    # 5 (collected early so it is reported with every in-scope tier)
    def add_gpai() -> None:
        if a["gpai"] == "no":
            return
        add(rules["obligations"]["gpai"], "gpai", "provider", dates["gpai"])
        if a["gpai"] == "systemic":
            add(rules["obligations"]["gpai_systemic"], "gpai", "provider", dates["gpai"])
            step("General-purpose AI", "Provider of a general-purpose model with systemic risk.", "Art. 51 and 55", True)
        else:
            step("General-purpose AI", "Provider of a general-purpose model.", "Art. 53", True)

    # 2. Prohibited practices
    prohibited = _options(rules, "prohibited")
    if a["prohibited"]:
        for key in a["prohibited"]:
            step("Prohibited practices", prohibited[key]["label"] + ".", prohibited[key]["article"], True)
        add(rules["obligations"]["prohibited"], "prohibited", "all", dates["prohibited"])
        add_gpai()
        return result("prohibited")
    step("Prohibited practices", "None of the Article 5 practices apply.", "Art. 5", False)

    # 3. High-risk
    areas = _options(rules, "annex_iii")
    exemptions = _options(rules, "exemption")
    via_annex_i = a["annex_i"]
    via_annex_iii = False
    exempt = False

    if via_annex_i:
        step("High-risk", "Safety component of, or itself, a product under Annex I legislation that needs third-party conformity assessment.", "Art. 6(1)", True)
    if a["annex_iii"]:
        for key in a["annex_iii"]:
            step("High-risk", f"Intended for use in an Annex III area: {areas[key]['label']}.", areas[key]["article"], True)
        if a["profiling"]:
            via_annex_iii = True
            step("High-risk", "The system profiles natural persons, so the Article 6(3) exemption is not available.", "Art. 6(3)", True)
        elif a["exemption"]:
            exempt = True
            for key in a["exemption"]:
                step("High-risk", f"Exemption claimed: {exemptions[key]['label'].lower()}.", exemptions[key]["article"], False)
        else:
            via_annex_iii = True
            step("High-risk", "No Article 6(3) exemption applies.", "Art. 6(2)", True)
    if not via_annex_i and not a["annex_iii"]:
        step("High-risk", "Not covered by Annex I or Annex III.", "Art. 6", False)

    high_risk = via_annex_i or via_annex_iii
    if high_risk:
        hr_date = dates["high_risk_annex_iii"] if via_annex_iii else dates["high_risk_annex_i"]
        if is_provider:
            add(rules["obligations"]["provider_high_risk"], "high_risk", "provider", hr_date)
        if is_deployer:
            add(rules["obligations"]["deployer_high_risk"], "high_risk", "deployer", hr_date)
            if a["public_or_credit"]:
                add(rules["obligations"]["deployer_fria"], "high_risk", "deployer", hr_date)
    elif exempt and is_provider:
        add(rules["obligations"]["exempt_annex_iii"], "high_risk", "provider", dates["high_risk_annex_iii"])

    # 4. Transparency
    triggers = _options(rules, "transparency")
    for key in a["transparency"]:
        item = rules["obligations"]["transparency"][key]
        step("Transparency", triggers[key]["label"] + ".", triggers[key]["article"], True)
        add([item], "transparency", item["role"], dates["transparency"])
    if not a["transparency"]:
        step("Transparency", "No Article 50 trigger applies.", "Art. 50", False)

    add_gpai()

    if high_risk:
        return result("high_risk")
    if a["transparency"]:
        return result("transparency")

    add(rules["obligations"]["minimal"], "voluntary", "all", None)
    return result("minimal")


def readiness(obligations: List[Dict[str, Any]], status: Dict[str, str]) -> Dict[str, Any]:
    """
    Score how much of the evidence for your obligations is in place.

    Args:
        obligations: The "obligations" list returned by classify().
        status: Map of obligation id to "done", "partial" or "missing".
            Anything not listed counts as missing.

    Returns:
        Dict with the score (0-100, or None if nothing needs evidence) and counts.
    """
    points = {"done": 1.0, "partial": 0.5, "missing": 0.0}
    items = [o for o in obligations if o["evidence"] and o["yours"]]
    if not items:
        return {"score": None, "total": 0, "done": 0, "partial": 0, "missing": 0, "gaps": []}

    states = [status.get(o["id"], "missing") for o in items]
    bad = [s for s in states if s not in points]
    if bad:
        raise ValueError(f"Unknown status value(s): {sorted(set(bad))}")

    return {
        "score": round(100 * sum(points[s] for s in states) / len(items)),
        "total": len(items),
        "done": states.count("done"),
        "partial": states.count("partial"),
        "missing": states.count("missing"),
        "gaps": [o["id"] for o, s in zip(items, states) if s != "done"],
    }
