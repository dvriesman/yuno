# Kubo Market — Payment Routing Analyzer & Simulation Engine

A prototype that helps Kubo Market's payments team understand and improve how
transactions are routed across processors, **without touching production**.

It delivers the two core requirements:

- **CR1 — Routing Performance Analyzer:** ingest historical transactions and
  report authorization rates by segment, the best processor per
  country × payment-method, and a **missed-opportunity** revenue analysis.
- **CR2 — Routing Simulation Engine:** apply a hypothetical routing
  configuration to historical data and compare simulated vs. actual auth rate
  and approved volume — a sandbox to catch a bad change *before* shipping it
  (the kind that once cost Kenya 11% of its approvals).
- **Stretch Goal 1 — Routing Recommendation Engine:** automatically generate an
  *optimal* routing config (best processor per country × payment method) and
  quantify the expected improvement from adopting it.

All three are exposed as a small Flask JSON API and share one auth-rate
primitive, so analysis, simulation, and recommendation can never disagree on
what a "rate" means.

---

## How to run

Requires Python 3.11+.

```bash
# 1. install
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. (re)generate the synthetic test dataset + example routing config
python sample_data.py
#   -> writes sample_transactions.json and configs/example_config.json

# 3. run the test suite
pytest -q

# 4. start the API
flask --app routing_analyzer.app run
#   (or: python -m routing_analyzer.app)  -> http://127.0.0.1:5000
```

---

## Using the service

### `GET /health`
Liveness check → `{"status": "ok"}`.

### `POST /analyze` — CR1
Request body:
```json
{
  "transactions": [ { "country": "...", "payment_method": "...",
                      "processor": "...", "amount": 0, "status": "approved",
                      "timestamp": "2026-04-01T12:00:00Z" }, ... ],
  "min_sample": 30,        // optional, default 30
  "count_pending": false   // optional, default false
}
```
Response (abridged):
```json
{
  "summary": { "total_transactions": 960, "overall_auth_rate": 0.8502, ... },
  "segment_breakdown": {
    "by_country": [...], "by_payment_method": [...], "by_processor": [...],
    "by_country_method_processor": [...]
  },
  "best_processor_per_segment": [
    { "country": "Kenya", "payment_method": "Mobile Money",
      "best_processor": "Kola Pay", "best_auth_rate": 0.9821,
      "low_confidence": false, "ranking": [...] }, ...
  ],
  "missed_opportunity": {
    "total_recovered_revenue": 11728.45,
    "biggest_opportunities": [ { "country": "Kenya", ... ,
      "recovered_revenue": 5139.69 }, ... ],
    "segments": [...]
  }
}
```

### `POST /simulate` — CR2
Request body:
```json
{
  "transactions": [ ... ],
  "routing_config": {
    "name": "Optimize NG cards + KE mobile money",
    "rules": [
      { "if": {"country": "Nigeria", "payment_method": "Card"},
        "route_to": "PanAfrica Gateway", "fallback": ["Processor A"] },
      { "if": {"country": "Kenya", "payment_method": "Mobile Money"},
        "route_to": "Kola Pay", "fallback": ["Processor A"] }
    ],
    "default_processor": null
  },
  "count_pending": false
}
```
Rules are evaluated **in order, first match wins**. Condition keys:
`country`, `payment_method`, `processor`, `amount_lt`, `amount_gte`.
`fallback` is an ordered list of processors tried if the primary declines.
`default_processor` (optional) catches transactions no rule matched; if omitted,
unmatched transactions stay on the processor they actually used.

Response: `actual` vs `simulated` aggregates, the `delta`, a `verdict`
(`improvement` / `degradation` / `neutral`), a `per_segment` breakdown, and
`caveats` (e.g. cold-start coverage).

### `POST /recommend` — Stretch Goal 1
Request body:
```json
{
  "transactions": [ ... ],
  "min_sample": 30,        // optional, default 30
  "count_pending": false,  // optional, default false
  "include_fallback": true // optional, default true (adds next-best as fallback)
}
```
Generates an optimal routing config from history and quantifies the expected gain.
Response (abridged):
```json
{
  "recommended_config": { "name": "Auto-recommended (min_sample=30)",
    "rules": [ {"if": {"country": "Nigeria", "payment_method": "Card"},
                "route_to": "PanAfrica Gateway", "fallback": ["Processor A"]}, ... ] },
  "recommendations": [ { "country": "Nigeria", "payment_method": "Card",
      "recommended_processor": "PanAfrica Gateway", "recommended_auth_rate": 0.8966,
      "based_on_attempts": 29, "low_confidence": true }, ... ],
  "expected_improvement": { "actual": {...}, "simulated": {...},
      "delta": {...}, "verdict": "improvement", "per_segment": [...] },
  "low_confidence_segments": [ ... ]
}
```
The `recommended_config` is the **same schema** `/simulate` accepts, so you can
inspect it, hand-edit it, and re-simulate before adopting.

### Example requests

```bash
# CR1 — analyze the sample data
curl -s -X POST http://127.0.0.1:5000/analyze \
  -H 'Content-Type: application/json' \
  -d @sample_transactions.json | python -m json.tool

# CR2 — simulate the example routing config against the sample data
python - <<'PY' | curl -s -X POST http://127.0.0.1:5000/simulate \
  -H 'Content-Type: application/json' -d @- | python -m json.tool
import json
txns = json.load(open("sample_transactions.json"))["transactions"]
cfg  = json.load(open("configs/example_config.json"))
print(json.dumps({"transactions": txns, "routing_config": cfg}))
PY

# Stretch Goal 1 — auto-generate an optimal config and quantify the gain
curl -s -X POST http://127.0.0.1:5000/recommend \
  -H 'Content-Type: application/json' \
  -d @sample_transactions.json | python -m json.tool
```

---

## Simulation demo (before / after)

Running `configs/example_config.json` against `sample_transactions.json`
(960 transactions, ~82% approved). The config moves Nigeria cards off the weak
default (Flare Pay → PanAfrica Gateway, fallback Processor A) and routes Kenya &
Ghana mobile money to the specialist (Kola Pay).

| Metric                 | Actual (historical) | Simulated (config) | Change       |
|------------------------|--------------------:|-------------------:|-------------:|
| Authorization rate     | 85.02%              | 88.50%             | **+3.48 pp** |
| Approved transactions  | 789                 | ~849.6 (expected)  | **+60.6**    |
| Approved volume        | $243,375            | $294,940           | **+$51,564** |
| Cold-start txns        | —                   | 0                  | —            |

**Verdict: improvement.** The biggest wins come from the targeted segments:

| Segment                       | Actual | Simulated | Change        |
|-------------------------------|-------:|----------:|--------------:|
| Nigeria · Card                | 76.2%  | 97.4%     | **+21.3 pp**  |
| Kenya · Mobile Money          | 90.5%  | 99.8%     | **+9.3 pp**   |
| Ghana · Mobile Money          | 88.3%  | 85.7%     | **−2.6 pp** ⚠ |

Note the **Ghana** row: forcing *all* its mobile-money volume onto Kola Pay (with
no fallback) is slightly *worse* than the existing blend. This is exactly the
value of the simulator — it surfaces a per-segment regression hiding inside an
overall-positive change, so the team can refine the rule (e.g. add a fallback)
before deploying. (Your exact figures will match these as long as the dataset is
generated with the shipped seed.)

---

## Recommendation demo (Stretch Goal 1)

Calling `/recommend` on the sample data generates a config that routes **every**
country × payment-method segment to its best eligible processor (with the
next-best as fallback). Because it optimizes all 13 segments rather than the 3 in
the hand-written demo above, it does better:

| Metric                 | Actual (historical) | Recommended config | Change       |
|------------------------|--------------------:|-------------------:|-------------:|
| Authorization rate     | 85.02%              | 89.65%             | **+4.63 pp** |
| Approved transactions  | 789                 | ~860.6 (expected)  | **+71.6**    |
| Approved volume        | $243,375            | $291,389           | **+$48,013** |

The response also flags **low-confidence segments** — here, 6 of 13 segments
(e.g. Côte d'Ivoire · Card, n=19) fall below the 30-transaction floor, so their
recommendation is data-driven but explicitly marked as thin evidence. The output
config is the same schema `/simulate` accepts, so the team can review it, tweak
any low-confidence segment by hand, and re-simulate before adopting.

---

## What I built & key architectural decisions

- **One shared auth-rate primitive** (`routing_analyzer/rates.py::auth_rate_by`).
  Every breakdown, the best-processor logic, the missed-opportunity math, and the
  simulator's probability model all compute rates through this one function, so
  CR1, CR2, and the recommender are consistent by construction.
- **The recommender composes CR1 + CR2 rather than duplicating them.** It takes
  the analyzer's best-processor-per-segment picks, emits them as a normal routing
  config, then runs that config through the simulator to quantify the expected
  improvement. So a recommendation is auditable, hand-editable, and re-simulatable
  — and it inherits the same min-sample guardrail and cold-start handling.
- **Pending excluded from the denominator by default.** A `pending` transaction
  is undecided; counting it as a failure would unfairly penalize async methods
  like bank transfers. Configurable via `count_pending`.
- **Minimum-sample guardrail (default 30, configurable).** A processor must clear
  the floor to be crowned "best" for a segment; otherwise the segment is flagged
  `low_confidence`. This directly guards against the Kenya-style mistake of
  trusting a tiny, noisy sample.
- **Counterfactual model for simulation.** We never observe how a transaction
  *would* have done on a processor it wasn't sent to, so we estimate approval
  probability as the **historical auth rate of the target processor in that
  segment** (`country × payment_method`). Fallback chains compose as
  `P = p1 + (1−p1)·p2 + …`. Segments with no history for a target processor are
  flagged `cold_start` and fall back to the segment's blended rate — and the
  caller is told how many transactions relied on that estimate.
- **Forgiving validation.** Bad rows are collected as `warnings` (or a `400` with
  `details` when nothing is usable) rather than crashing the whole request.
- **Revenue model:** `recovered = (best_rate − actual_rate) × attempts × avg_amount`
  per segment — a transparent, explainable uplift estimate.

### Project layout
```
routing_analyzer/
  rates.py        # shared auth_rate_by primitive
  schema.py       # transaction + routing-config validation/normalization
  analyzer.py     # CR1: segmentation, best processor, missed opportunity
  simulator.py    # CR2: apply config, counterfactual estimate, before/after
  recommender.py  # Stretch Goal 1: optimal config + expected improvement
  app.py          # Flask API: /analyze, /simulate, /recommend, /health
sample_data.py    # deterministic synthetic dataset generator
configs/example_config.json
tests/            # 25 tests across analyzer, simulator, recommender, and API
```

### Test dataset
`sample_data.py` generates 960 transactions over ~2 months across 6 countries,
3 payment methods (with realistic per-country availability — e.g. no mobile money
in South Africa, bank transfer concentrated in South Africa + Nigeria), and 4
processors (Processor A, Flare Pay, PanAfrica Gateway, Kola Pay). Auth rates vary
deliberately by segment (the documented ~92% ZA vs ~68% NG card gap; Kola Pay
strong on Kenyan mobile money), and the *actual* routing is intentionally
sub-optimal so there is real opportunity to find. Includes edge cases (sub-dollar
and >$5,000 amounts; timestamps across all hours). Overall ~82% approved.

---

## What I'd improve with more time

- **Statistical significance on deltas.** Report confidence intervals / a
  significance test on auth-rate differences so "best processor" and simulated
  improvements come with a margin of error, not just a point estimate.
- **Cost-aware routing.** Incorporate per-processor fees so optimization balances
  auth rate against processing cost, not auth rate alone.
- **Robust revenue model.** `avg_amount` is sensitive to large outliers; a
  median or per-transaction (decline-amount-based) recovery model would be
  steadier.
- **CSV ingestion** and file-upload support alongside the JSON body.
- **Persistence & history** (store datasets/configs, compare runs over time) and
  a small UI to visualize segments and before/after diffs.
- **Richer rules** (time-of-day, amount bands as first-class tiers, weighted
  splits / A-B routing).
```
