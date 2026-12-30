"""Independent holdout accounting and self-contained model report generation."""

import json

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from data_pipeline import ROOT
from train_models import BUDGETS, TEST, ranks


def drift_stats(reference, current):
    """Maximum empirical CDF distance, with ties treated as one threshold."""
    a, b = np.sort(reference), np.sort(current)
    if not len(a) or not len(b) or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("Drift requires two nonempty finite samples")
    values = np.union1d(a, b)
    delta = a.searchsorted(values, side="right")/len(a) - b.searchsorted(values, side="right")/len(b)
    distance = float(np.max(np.abs(delta)))
    return dict(reference_rows=len(a), current_rows=len(b), reference_mean=float(a.mean()),
                current_mean=float(b.mean()), ks=distance, review=distance >= 0.20)


def monitor(history, current, names, reference_scores, current_scores):
    """No outcome data is used for feature or score monitoring."""
    if len(current_scores) != len(current):
        raise ValueError("Score count differs from the current cohort")
    shifts = []
    for i, name in enumerate(names):
        shifts.append(dict(signal=name, reference="training",
                           **drift_stats([r.features[i] for r in history], [r.features[i] for r in current])))
    shifts.append(dict(signal="raw_score", reference="July time-forward",
                       **drift_stats(reference_scores, current_scores)))
    return shifts


def evaluate(history, test, scores, champion, validation):
    from optimize_models import SCHEMAS, quality

    seen = {r.subscriber for r in history}
    all_scores = dict(scores, workout_drop=np.array([-r.features[3] for r in test]))
    if any(len(p) != len(test) for p in all_scores.values()):
        raise ValueError("Score and subscriber counts differ")
    predictions, shifts, report, calibration = [], [], [], []
    by_model = {method: [] for method in all_scores}
    for day in TEST:
        idx = [i for i, r in enumerate(test) if r.day == day]
        rows = [test[i] for i in idx]
        if not rows or len({r.subscriber for r in rows}) != len(rows):
            raise ValueError(f"Missing or duplicated subscribers for {day}")
        signals = monitor(history, rows, SCHEMAS["extended"],
                          [r["probability"] for r in validation], scores[champion][idx])
        shifts.extend(dict(day=str(day), **signal) for signal in signals)
        for method, values in all_scores.items():
            # For a strictly increasing calibration, preserve raw tie breaks even at machine precision.
            rank_values = scores[champion] if method == "calibrated" else values
            order = ranks(rows, rank_values[idx])
            for i, r in zip(idx, rows):
                record = dict(day=str(day), subscriber_id=r.subscriber, model=method,
                              seen=int(r.subscriber in seen), score=float(values[i]),
                              rank=order[r.subscriber], label=r.label)
                predictions.append(record)
                by_model[method].append(record)

    for period in ["September", *map(str, TEST)]:
        for method, records in by_model.items():
            sample = [r for r in records if period == "September" or r["day"] == period]
            if method in (champion, "calibrated"):
                for low, high in zip([0, .10, .15, .20, .25], [.10, .15, .20, .25, 1.]):
                    band = [r for r in sample if low <= r["score"] and (r["score"] < high or high == 1.)]
                    calibration.append(dict(period=period, model=method, lower=low, upper=high,
                                            n=len(band), hits=sum(r["label"] for r in band),
                                            predicted=sum(r["score"] for r in band)/len(band) if band else None))
            for segment in ("all", "unseen"):
                group = [r for r in sample if segment == "all" or not r["seen"]]
                if not group:
                    continue
                y, p = [r["label"] for r in group], [r["score"] for r in group]
                if method == "workout_drop":
                    metrics = dict(brier=None, ece=None, mean_risk=None,
                                   auc=float(roc_auc_score(y, p)) if len(set(y)) == 2 else None,
                                   ap=float(average_precision_score(y, p)) if sum(y) else None)
                else:
                    metrics = quality(y, p)
                for budget in BUDGETS:
                    selected = [r for r in group if r["rank"] <= budget]
                    hits = sum(r["label"] for r in selected)
                    report.append(dict(period=period, segment=segment, model=method, budget=budget,
                                       rows=len(group), members=len({r["subscriber_id"] for r in group}),
                                       positives=sum(y), selected=len(selected), hits=hits,
                                       unique_hits=len({r["subscriber_id"] for r in selected if r["label"]}),
                                       precision=hits/len(selected) if selected else None,
                                       recall=hits/sum(y) if sum(y) else None,
                                       **metrics))
    return dict(scorecard=report, predictions=predictions, drift=shifts, calibration=calibration)


def render_report(stage, meta, tables):
    compact = {key: tables[key] for key in ("scorecard", "drift", "calibration", "search")}
    compact["folds"] = [r for r in tables["folds"] if r["candidate"] == meta["chosen"]]
    compact["manifest"] = meta
    payload = json.dumps(compact, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    template = (ROOT / "dashboard/lab.html").read_text(encoding="utf8")
    (stage / "report.html").write_text(template.replace("/*EXPERIMENT*/", payload), encoding="utf8")
    rows = [r for r in tables["scorecard"] if r["period"] == "September" and
            r["segment"] == "all" and r["budget"] == 25]
    lines = ["# Pennant model evaluation", "",
             f"Run `{meta['run_id']}` · Model `{meta['version']}` · Frozen {meta['freeze']}", "",
             f"July chose **{meta['chosen']}** using 25 contacts per Friday.",
             "The table counts subscriber-weeks on four September Fridays. People can recur.",
             "The calibrated row applies a July-only sigmoid to the chosen model.", "",
             "| Method | Hits | Contacts | Distinct churners found | Recall | Brier |",
             "|---|---:|---:|---:|---:|---:|"]
    for row in rows:
        brier = f"{row['brier']:.4f}" if row["brier"] is not None else "—"
        recall = f"{row['recall']:.1%}" if row["recall"] is not None else "—"
        lines.append(f"| {row['model']} | {row['hits']} | {row['selected']} | "
                     f"{row['unique_hits']} | {recall} | {brier} |")
    lines.extend(["", "See report.html for weekly budgets, previously unseen subscribers, calibration and drift.",
                  "Historical simulation only. September was previously examined in earlier phases.",
                  "No existing replay model was replaced."])
    (stage / "summary.md").write_text("\n".join(lines)+"\n", encoding="utf8")
