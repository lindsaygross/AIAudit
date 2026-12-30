# AIAudit

A screening tool for the EU AI Act. Answer the questions the Act asks, see which category an AI system falls into, which obligations follow, and when each one starts to apply. A small text model also reads technical documentation and flags likely compliance gaps.

**Live page: https://lindsaygross.me/AIAudit/**

Authors: Lindsay Gross and Shreya Mendi. Built for AIPI 510 at Duke University in November 2025, updated December 2026.

This is a student project and a screening aid. It is not legal advice.

## What it does

**1. Classifies a system the way the Act does.** The Act decides what applies in a fixed order, and the classifier follows it:

| Step | Question | Source |
|---|---|---|
| Scope | Is there a link to the EU, and does an exclusion apply? | Art. 2 |
| Prohibited practices | Does it do any of the banned things? | Art. 5 |
| High-risk | Is it a safety component of a regulated product, or used in one of eight listed areas? Does the exemption apply? Does it profile people? | Art. 6, Annex I, Annex III |
| Transparency | Does it talk to people, generate content, or make deepfakes? | Art. 50 |
| General-purpose models | Do you put a general-purpose model on the market? | Art. 53, 55 |

The result is one of five categories (out of scope, prohibited, high-risk, transparency obligations, minimal risk), the reasoning that led there, and a list of obligations. Providers and deployers get different lists: Articles 9 to 17 fall on whoever builds the system, Article 26 on whoever uses it.

**2. Tracks evidence.** For each obligation you mark evidence as in place, partial or missing, and get a readiness percentage.

**3. Reads documentation.** Paste an excerpt of technical documentation and a TF-IDF and logistic regression model estimates how likely it is to show a gap against Articles 9, 10, 12, 14 or 15.

## What changed in the December 2026 update

The first version was written in November 2025. Three things were wrong or out of date.

**The training labels were scrambled.** AIReg-Bench shuffled its documents before legal experts scored them, so that annotators could not spot a pattern. The original dataset builder never undid the shuffle. It attached each expert score to whichever document happened to be listed first, so most scores landed on the wrong text and the model learned noise. The builder now reads the benchmark's `rand_assign.txt` and restores the pairing. With the pairing fixed, documents written to comply average 4.7 out of 5 from the experts and documents written with a violation average 1.7, as you would expect.

**The law moved.** The tool cited the 2021 proposal. In the adopted text, Regulation (EU) 2024/1689, the transparency article is 50 (not 52) and codes of conduct are in Article 95 (not 69). The Act has 113 articles. In July 2026 an amending regulation, (EU) 2026/1744, postponed the high-risk deadlines to 2 December 2027 for Annex III systems and 2 August 2028 for regulated products.

**The risk score was not how the Act works.** The original blended sector, user type and data type into one number with thresholds. The Act has no such score. A system is high-risk because of what it is used for, and a prohibited practice is prohibited however good the documentation is. The classifier now follows the Act's structure. The old blended score is still served at `/assess_intake` for the Streamlit app, as a heuristic.

Also new: the page runs entirely in the browser, the model is evaluated on kinds of systems it has not seen, and the training script runs on current pandas.

## How it is built

```
rules/eu_ai_act.json          every question, obligation and date
        |
        +--> src/scoring/act_classifier.py    Python engine  --> FastAPI  /classify
        +--> docs/assets/engine.js            browser engine --> the live page

AIReg-Bench --> src/data/build_dataset.py --> src/models/train.py
                                                   |
                                                   +--> artifacts/model.joblib   (API)
                                                   +--> artifacts/model.json     (browser)
```

The rules live in one JSON file. The Python engine and the JavaScript engine both read it, and `tests/test_act_classifier.py` runs 16 cases through both and fails if any output differs. Updating a date or adding an obligation is an edit to the JSON file, followed by `python scripts/build_site.py` to refresh the copy the page loads.

The trained model is exported as plain weights. `src/models/json_model.py` scores text from that file with only the standard library, the browser does the same arithmetic, and the tests compare both against the scikit-learn pipeline.

## The model

| | |
|---|---|
| Data | 120 excerpts scored by legal experts in [AIReg-Bench](https://github.com/camlsys/aireg-bench), CC BY 4.0 |
| Label | Gap likely (expert score 1 to 3) or no gap flagged (4 to 5) |
| Model | TF-IDF, unigrams and bigrams, 5,000 terms, logistic regression |
| Evaluation | Leave one use case out: all excerpts about one kind of system are held out together, 8 folds |
| Accuracy | 95% (always answering "gap" scores 63%) |
| Macro F1 | 0.95 |
| ROC AUC | 0.94 |
| Second check | On the 180 excerpts the experts did not score, it matches the variant the generator was asked to write 98% of the time |

Read these numbers with care:

- The excerpts are synthetic. A language model wrote them, with or without a planted violation, and experts scored the result. Real documentation is messier.
- The model reads wording. Its strongest signals are hedges such as "does not", "absence" and "despite" on one side and assurances such as "ensures" and "continuously" on the other. Confident prose is not compliance.
- All training systems are Annex III high-risk systems described from the provider's side. It has nothing to say about other documents.
- 120 documents is small. The held-out result is 114 right out of 120.
- The regularisation strength was chosen on the same held-out folds, by log loss. Accuracy barely moved across the values tried (93% to 95%).

## Run it

```bash
git clone https://github.com/lindsaygross/AIAudit.git
```

```bash
cd AIAudit && python -m venv venv && source venv/bin/activate && pip install -r requirements.txt
```

Build the dataset (clones AIReg-Bench) and train:

```bash
python src/data/build_dataset.py
```

```bash
python -m src.models.train --config config.yaml
```

Refresh the files the page loads:

```bash
python scripts/build_site.py
```

Run the tests. The cross-language checks need Node and are skipped without it:

```bash
pytest -q tests
```

Open the page locally:

```bash
python -m http.server 8000 --directory docs
```

Start the API:

```bash
uvicorn src.api.main:app --port 8000
```

`bash dev_start.sh` runs the dataset, training and API steps in one go.

## API

| Endpoint | What it returns |
|---|---|
| `POST /classify` | Category, reasoning trail, obligations with dates, readiness score |
| `GET /rules` | The rules file |
| `POST /predict` | Gap likelihood for a piece of documentation |
| `POST /assess_and_remediate` | Gap likelihood plus remediation suggestions from `templates/article_remediations.yml` |
| `POST /assess_intake` | The original blended heuristic score |
| `GET /health` | Service status |

```bash
curl -s localhost:8000/classify -H 'content-type: application/json' -d '{"answers": {"role": "deployer", "annex_iii": ["employment"], "profiling": true}}'
```

In `/predict`, the label `high` means a gap is likely and `low` means none was flagged. It describes the text. It is not the Act's risk category for the system, which comes from `/classify`.

Interactive docs are at `/docs` when the API is running.

## Hosting

The page in `docs/` is static and is published by GitHub Pages through `.github/workflows/pages.yml` on every push to `main` that touches it. In the repository settings, Pages must have its source set to GitHub Actions.

The first version was also deployed as a Streamlit app and a Cloud Run API. Those deployments predate this update and are not maintained. `app/`, `Dockerfile` and `deploy_cloudrun.sh` remain for anyone who wants to run them. `streamlit run app/app.py` works against a local API. If you redeploy the API, rebuild the dataset and retrain first so it does not serve the old model.

MLflow logging is off by default. Set `logging.use_mlflow: true` in `config.yaml` to log runs to `./mlruns`.

## Limits

- It does not evaluate the exceptions inside Article 5, such as the law-enforcement carve-outs for biometric identification.
- Whether a use matches an Annex III entry is a judgment the tool leaves to you.
- It does not cover law that applies alongside the Act, such as GDPR or product-safety rules.
- Details of the 2026 amendment, including the two additions to Article 5 and the new dates, were taken from published legal summaries. Check the Official Journal before relying on them. `rules/eu_ai_act.json` records the review date.
- The Commission's guidelines on high-risk classification were still in draft at the last review.

## Project layout

```
rules/eu_ai_act.json           questions, obligations, dates
src/scoring/act_classifier.py  classifier (Python)
src/scoring/risk_engine.py     original heuristic score
src/data/build_dataset.py      AIReg-Bench to CSV, with the shuffle undone
src/models/train.py            training and evaluation
src/models/json_model.py       dependency-free scorer for the exported model
src/remediation/               remediation templates and keyword mapping
src/api/main.py                FastAPI app
docs/                          the live page (HTML, CSS, JS, data)
scripts/build_site.py          copies rules and model into docs/data
tests/                         64 tests
app/                           Streamlit front ends from the first version
```

## Sources

- [Regulation (EU) 2024/1689](https://eur-lex.europa.eu/eli/reg/2024/1689/oj), the AI Act, on EUR-Lex
- [European Commission: regulatory framework for AI](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai)
- [AI Act Service Desk](https://ai-act-service-desk.ec.europa.eu/en)
- Marino et al., [AIReg-Bench: Benchmarking Language Models That Assess AI Regulation Compliance](https://arxiv.org/abs/2510.01474), 2025

## Acknowledgments

Built for AIPI 510 at Duke University. The training data is AIReg-Bench from the Cambridge Machine Learning Systems Lab. Claude (Anthropic) assisted with implementation and documentation.

MIT License. See [LICENSE](LICENSE).
