"""Print a Markdown summary of a metrics.json file, for the GitHub Actions job summary."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(path: str) -> int:
    m = json.loads(Path(path).read_text())
    rows = [
        ("ROC AUC", "roc_auc"),
        ("Average precision", "average_precision"),
        ("Brier score", "brier"),
        ("Log loss", "log_loss"),
    ]
    print("## Readmission model: held-out test set\n")
    print("| Metric | Gradient boosting (calibrated) | Logistic regression baseline |")
    print("| --- | --- | --- |")
    for label, key in rows:
        print(f"| {label} | {m['test'][key]} | {m['baseline']['test'][key]} |")
    print(
        f"\nCV ROC AUC on the fit split: gradient boosting {m['model']['cv_roc_auc']}, "
        f"baseline {m['baseline']['cv_roc_auc']}."
    )
    s, c = m["splits"], m["cohort"]
    print(
        f"\nCohort: {c['rows_cohort']} encounters from {c['patients_cohort']} patients "
        f"({c['rows_raw']} raw). Test set: {s['test_rows']} encounters, "
        f"{s['test_positive_rate']:.1%} readmitted within 30 days."
    )
    t = m.get("test_at_threshold")
    if t:
        print(
            f"\nAt a {t['threshold']:.1%} cut-off (chosen on the calibration split): flags "
            f"{t['flagged_rate']:.1%} of encounters, precision {t['precision']:.1%}, "
            f"recall {t['recall']:.1%}."
        )
    leaky = m.get("leaky_vs_safe")
    if leaky:
        print(
            f"\nLeaky pipeline ROC AUC {leaky['roc_auc']} against {leaky['safe_roc_auc']} for the "
            f"safe one ({leaky['gap']:+.3f}); {leaky['test_rows_with_patient_in_train']:,} of its "
            f"{leaky['test_rows']:,} test encounters belong to patients it trained on."
        )
    top = m.get("top_features")
    if top:
        print("\nColumns that move the prediction most (mean absolute SHAP, log-odds):\n")
        for i, f in enumerate(top[:10], start=1):
            print(f"{i}. `{f['column']}` {f['mean_abs_shap']}")
    codes = m.get("discharge_codes")
    if codes:
        print("\n| Discharge code | Destination | Encounters | Readmitted within 30 days |")
        print("| --- | --- | --- | --- |")
        for r in codes:
            rate = "n/a" if r["readmission_rate"] is None else f"{r['readmission_rate']:.1%}"
            print(f"| {r['code']} | {r['name']} | {r['encounters']:,} | {rate} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
