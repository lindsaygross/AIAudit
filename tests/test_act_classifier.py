"""Tests for the EU AI Act classifier and its browser twin."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from src.scoring.act_classifier import classify, load_rules, readiness
from src.models.json_model import gap_probability, load_json_model

ROOT = Path(__file__).resolve().parents[1]
TODAY = "2026-12-30"

CASES = {
    "spam_filter": {},
    "outside_eu": {"eu_nexus": False},
    "military": {"exclusions": ["military"]},
    "social_scoring": {"prohibited": ["social_scoring"], "annex_iii": ["essential_services"]},
    "cv_screening_provider": {"annex_iii": ["employment"], "profiling": True},
    "cv_screening_deployer": {"role": "deployer", "annex_iii": ["employment"], "profiling": True},
    "credit_deployer_fria": {"role": "deployer", "annex_iii": ["essential_services"], "public_or_credit": True},
    "exempt_preparatory": {"annex_iii": ["education"], "exemption": ["preparatory"]},
    "exempt_but_profiling": {"annex_iii": ["education"], "exemption": ["preparatory"], "profiling": True},
    "medical_device": {"annex_i": True},
    "annex_i_and_iii": {"role": "both", "annex_i": True, "annex_iii": ["biometrics"]},
    "chatbot": {"transparency": ["interacts", "generates"]},
    "deepfake_deployer": {"role": "deployer", "transparency": ["deepfake"]},
    "gpai": {"gpai": "yes", "transparency": ["generates"]},
    "gpai_systemic": {"gpai": "systemic"},
    "high_risk_chatbot": {"annex_iii": ["migration"], "transparency": ["interacts"]},
}


def ids(result):
    return [o["id"] for o in result["obligations"]]


def test_default_is_minimal_risk():
    result = classify({}, TODAY)
    assert result["tier"] == "minimal"
    assert ids(result) == ["literacy", "voluntary_codes"]


def test_out_of_scope_has_no_obligations():
    for name in ("outside_eu", "military"):
        result = classify(CASES[name], TODAY)
        assert result["tier"] == "out_of_scope"
        assert result["obligations"] == []


def test_prohibited_wins_over_high_risk():
    result = classify(CASES["social_scoring"], TODAY)
    assert result["tier"] == "prohibited"
    assert "risk_management" not in ids(result)


def test_annex_iii_is_high_risk_with_provider_obligations():
    result = classify(CASES["cv_screening_provider"], TODAY)
    assert result["tier"] == "high_risk"
    assert {"risk_management", "data_governance", "human_oversight", "conformity"} <= set(ids(result))
    assert "use_as_instructed" not in ids(result)


def test_deployer_gets_article_26_not_article_9():
    result = classify(CASES["cv_screening_deployer"], TODAY)
    assert "use_as_instructed" in ids(result)
    assert "risk_management" not in ids(result)
    assert "fria" not in ids(result)


def test_fria_for_credit_scoring_deployers():
    assert "fria" in ids(classify(CASES["credit_deployer_fria"], TODAY))


def test_article_6_3_exemption_and_profiling_override():
    exempt = classify(CASES["exempt_preparatory"], TODAY)
    assert exempt["tier"] == "minimal"
    assert "document_exemption" in ids(exempt)
    assert classify(CASES["exempt_but_profiling"], TODAY)["tier"] == "high_risk"


def test_high_risk_dates_follow_the_2026_amendment():
    annex_iii = classify(CASES["cv_screening_provider"], TODAY)
    annex_i = classify(CASES["medical_device"], TODAY)
    both = classify(CASES["annex_i_and_iii"], TODAY)
    date_of = lambda r: next(o for o in r["obligations"] if o["id"] == "risk_management")["applies_from"]
    assert date_of(annex_iii) == "2027-12-02"
    assert date_of(annex_i) == "2028-08-02"
    assert date_of(both) == "2027-12-02"  # the earlier date governs


def test_in_force_depends_on_the_date():
    early = classify(CASES["chatbot"], "2026-08-01")
    late = classify(CASES["chatbot"], "2026-08-02")
    flag = lambda r: next(o for o in r["obligations"] if o["id"] == "disclose_ai")["in_force"]
    assert flag(early) is False and flag(late) is True


def test_transparency_tier_and_owner():
    assert classify(CASES["chatbot"], TODAY)["tier"] == "transparency"
    deepfake = classify(CASES["deepfake_deployer"], TODAY)
    assert next(o for o in deepfake["obligations"] if o["id"] == "label_deepfake")["yours"] is True
    as_provider = classify({"transparency": ["deepfake"]}, TODAY)
    assert next(o for o in as_provider["obligations"] if o["id"] == "label_deepfake")["yours"] is False


def test_transparency_adds_to_high_risk():
    result = classify(CASES["high_risk_chatbot"], TODAY)
    assert result["tier"] == "high_risk" and "disclose_ai" in ids(result)


def test_gpai_obligations_sit_alongside_the_tier():
    plain = classify(CASES["gpai"], TODAY)
    systemic = classify(CASES["gpai_systemic"], TODAY)
    assert plain["gpai"] and "gpai_copyright" in ids(plain) and "gpai_evaluation" not in ids(plain)
    assert "gpai_evaluation" in ids(systemic)


def test_unknown_answers_are_rejected():
    with pytest.raises(ValueError):
        classify({"annex_iii": ["astrology"]})
    with pytest.raises(ValueError):
        classify({"sector": "finance"})


def test_readiness_score():
    result = classify(CASES["cv_screening_provider"], TODAY)
    empty = readiness(result["obligations"], {})
    assert empty["score"] == 0 and empty["total"] == 11
    some = readiness(result["obligations"], {"risk_management": "done", "data_governance": "partial"})
    assert some["score"] == round(100 * 1.5 / 11)
    assert readiness(classify({}, TODAY)["obligations"], {})["score"] is None


def test_rules_use_final_article_numbers():
    text = json.dumps(load_rules())
    assert "Art. 52" not in text and "Art. 69" not in text
    assert "Art. 50" in text and "Art. 95" in text


def test_site_copy_of_rules_is_current():
    site_copy = ROOT / "docs" / "data" / "eu_ai_act.json"
    assert site_copy.read_text() == (ROOT / "rules" / "eu_ai_act.json").read_text(), \
        "run python scripts/build_site.py"


# ---- the browser engine must agree with Python ----

node = shutil.which("node")
needs_node = pytest.mark.skipif(node is None, reason="node is not installed")


def run_node(script: str) -> str:
    return subprocess.run([node, "-e", script], cwd=ROOT, check=True, capture_output=True, text=True).stdout


@needs_node
def test_javascript_classifier_matches_python():
    script = """
      const E = require('./docs/assets/engine.js');
      const rules = require('./rules/eu_ai_act.json');
      const cases = %s;
      const out = {};
      for (const [k, a] of Object.entries(cases)) out[k] = E.classify(rules, a, '%s');
      console.log(JSON.stringify(out));
    """ % (json.dumps(CASES), TODAY)
    from_js = json.loads(run_node(script))
    for name, answers in CASES.items():
        assert from_js[name] == classify(answers, TODAY), name


@needs_node
def test_javascript_model_matches_python():
    model_path = ROOT / "docs" / "data" / "model.json"
    if not model_path.exists():
        pytest.skip("docs/data/model.json not built")
    texts = [
        "The provider did not document a risk management process and no testing was performed.",
        "Risk management is iterative. Residual risks are documented, tested and reviewed by the oversight board each quarter.",
        "Logs are retained for six months. Human reviewers can override every automated decision.",
        "",
    ]
    script = """
      const E = require('./docs/assets/engine.js');
      const model = require('./docs/data/model.json');
      console.log(JSON.stringify(%s.map(t => E.scoreText(model, t).p_gap)));
    """ % json.dumps(texts)
    from_js = json.loads(run_node(script))
    model = load_json_model(model_path)
    for text, js_value in zip(texts, from_js):
        assert js_value == pytest.approx(gap_probability(model, text), abs=1e-9)


def test_json_model_matches_sklearn_pipeline():
    joblib_path = ROOT / "artifacts" / "model.joblib"
    json_path = ROOT / "artifacts" / "model.json"
    if not (joblib_path.exists() and json_path.exists()):
        pytest.skip("train the model first")
    import joblib
    pipeline = joblib.load(joblib_path)
    model = load_json_model(json_path)
    text = "Training data was not examined for bias. Human oversight is assigned to trained staff, and logs are kept."
    expected = pipeline.predict_proba([text])[0][0]  # column 0 is "high"
    assert gap_probability(model, text) == pytest.approx(expected, abs=1e-3)
