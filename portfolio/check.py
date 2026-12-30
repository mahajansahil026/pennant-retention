"""Recount the public case study against a new build and verify local links."""

import csv
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FRIDAY = "2026-09-18"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(data):
    run = data / "phase11" / (data / "phase11/latest.txt").read_text().strip()
    meta = json.loads((run / "manifest.json").read_text())
    check(meta["chosen"] == "logistic-extended-10" and meta["train_rows"] == 430,
          "The published selection or training count changed")
    people = {r["subscriber_id"]: r for r in rows(data / "raw/subscribers.csv")}
    check(len(people) == 260 and len(rows(data / "raw/workouts.csv")) == 1416, "Source size changed")
    snaps = rows(data / "weekly_snapshots.csv")
    check(len(snaps) == 3058 and sum(r["snapshot_date"] == FRIDAY for r in snaps) == 162,
          "Snapshot coverage changed")
    predictions = rows(run / "predictions.csv")
    methods = ["workout_drop", "logistic", "boosted", "phase5_logistic", "phase5_boosted"]
    ranks = {m: {} for m in methods}
    labels = {}
    for r in predictions:
        model = r["model"]
        if model not in ranks:
            continue
        day, member = key = (r["day"], r["subscriber_id"])
        end = people[member]["cancelled_on"]
        outcome = int(bool(end) and 1 <= (date.fromisoformat(end) - date.fromisoformat(day)).days <= 30)
        check(key not in ranks[model] and outcome == int(r["label"]), f"Duplicate or wrong label at {key}")
        labels[key] = outcome
        ranks[model][key] = int(r["rank"])
    weeks = Counter(day for day, _ in labels)
    check(sorted(weeks.values()) == [57, 58, 58, 61] and weeks[FRIDAY] == 58, "Weekly pools changed")
    check(len({member for _, member in labels}) == 79 and sum(labels.values()) == 39
          and len({m for (_, m), y in labels.items() if y}) == 17, "Evaluation denominators changed")
    for model, positions in ranks.items():
        check(positions.keys() == labels.keys(), f"Unmatched pool for {model}")
        for day, size in weeks.items():
            sequence = sorted(rank for (d, _), rank in positions.items() if d == day)
            check(sequence == list(range(1, size + 1)), f"Incorrect ranks for {model} on {day}")

    def hits(model, budget, week=None):
        return [m for (d, m), pos in ranks[model].items()
                if pos <= budget and labels[d, m] and (week is None or d == week)]

    scores = {}
    for k in (25, 50, 100):
        result = [hits(model, k) for model in methods[:3]]
        check(set(result[1]) == set(result[2]), f"Distinct model hits changed for {k}")
        scores[str(k)] = [sum(min(n, k) for n in weeks.values()), *map(len, result), len(set(result[1]))]
    check(scores["25"] == [100, 12, 29, 30, 15] and len(set(hits("workout_drop", 25))) == 7,
          "Case study needs review")
    check([len(hits(m, 25, FRIDAY)) for m in methods] == [2, 8, 9, 8, 8], "Walkthrough hits changed")
    case = (FRIDAY, "10150")
    check(labels[case] and ranks["phase5_boosted"][case] == 41 and ranks["workout_drop"][case] == 14,
          "Walkthrough example changed")
    page = (HERE / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<script type="application/json" id="scores">(.*?)</script>', page, re.S)
    check(match and json.loads(match[1]) == scores, "Offline budget chart differs from recalculated results")
    for path in [*ROOT.glob("*.md"), HERE / "index.html"]:
        source = path.read_text(encoding="utf-8")
        for link in re.findall(r'(?:\]\(|(?:href|src|poster)=")([^)"\s]+)', source):
            url = urlsplit(link)
            if url.scheme or not url.path:
                continue
            target = (path.parent / unquote(url.path)).resolve()
            check(target.is_relative_to(ROOT) and target.is_file(), f"Broken link in {path.name}: {link}")
    print("Portfolio verified against individual predictions, cancellation dates and local files.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data")
