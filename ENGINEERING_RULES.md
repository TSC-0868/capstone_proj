# Road AI Project — Core Engineering & Anti-Slop Rules

All modules, experiments, and evaluations in this project MUST strictly obey the following rules:

## 1. Narrow, Structured AI Tasks Only
- Use AI strictly for classification or matching tasks.
- Outputs MUST conform to a strict structured schema:
  ```json
  {
    "osmid": "string",
    "label": "arterial_4lane" | "collector_2lane" | "service_2lane" | "narrow_1lane" | "uncertain",
    "confidence": 0.0,
    "anomaly_flags": ["string"],
    "route_to_human": true
  }
  ```
- Do NOT generate free-form prose, explanations, or narrative descriptions as primary outputs.

## 2. Deterministic Code for All Math, Geometry, and Pre-Filtering
- Use deterministic code (never AI) for all measurements and calculations: distances (`EPSG:32647`), routes, counts, coordinates, 3D mesh extrusion, and BOQ aggregations.
- Filter out invalid inputs (non-motorized paths, overlaid `busway` transit lines, point features, or out-of-bounds geometries) using deterministic code before calling any classification model.

## 3. Calibrated Human-in-the-Loop Gate
- Route only low-confidence / `uncertain` or anomaly-flagged cases to human review.
- Never trust raw model confidence scores blindly. Calibrate and validate the confidence threshold ($\tau$) against empirical validation data to minimize high-confidence false positives/negatives.

## 4. Measurable Workload Reduction (No Abstention Gaming)
- Do not inflate accuracy by over-predicting `uncertain`.
- Always report the **Coverage vs. Error Rate** trade-off and total human-plus-AI cost/latency. The system must automate a meaningful share of cases while staying within acceptable error bounds.

## 5. Ground Truth & Non-AI Baseline Comparison
- Every classification component MUST be evaluated against labeled ground truth and a non-AI baseline (e.g., raw OSM `highway` tag heuristic rules).
- If the classifier does not outperform the non-AI baseline significantly—or only gains marginal accuracy at disproportionate cost/latency—do NOT claim it adds value.

## 6. Spatial & Environmental Split Integrity
- Never use random train/test splits that leak nearby road segments or adjacent frames across splits.
- Partition evaluation datasets by distinct geographic areas/roads (spatial split: CMU North-West Zone vs. South-East Zone in `EPSG:32647`) and stratify results by road environment conditions.

## 7. Reproducibility & Determinism
- Pin exact model versions, prompt/tool definitions, and output schemas.
- Set parameters to deterministic settings (`temperature = 0`, fixed random seed `SEED = 42`) so identical inputs yield identical labels.

## 8. Mandatory Failure & Error Analysis
- Never cherry-pick successful examples.
- Every evaluation report MUST include failure cases, confusion/error breakdowns, and root causes where OSM data or the classifier failed.
