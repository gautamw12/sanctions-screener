"""Precision, recall and false-positive rate at a range of match thresholds.

Definitions (one decision per screened name):
  true positive   a "match" name alerts AND the alert includes the right entity
  false negative  a "match" name that does not alert on the right entity
  false positive  a "clean" name that alerts on anything
  true negative   a "clean" name that does not alert
"""
import csv
from collections import defaultdict
from pathlib import Path

THRESHOLDS = [70, 75, 80, 82, 85, 88, 90, 92, 95, 98, 100]


def evaluate(rows: list[dict], hits: list[list]) -> tuple[list[dict], dict]:
    table, by_kind = [], defaultdict(dict)
    for t in THRESHOLDS:
        tp = fn = fp = tn = alerts = 0
        kind_hit, kind_n = defaultdict(int), defaultdict(int)
        for row, hs in zip(rows, hits):
            over = [h for h in hs if h.score >= t]
            alerts += len(over)
            kind_n[row["perturbation"]] += 1
            if row["label"] == "match":
                found = any(h.name.uid == row["expected_uid"] for h in over)
                tp, fn = tp + found, fn + (not found)
                kind_hit[row["perturbation"]] += found
            else:
                fp, tn = fp + bool(over), tn + (not over)
                kind_hit[row["perturbation"]] += bool(over)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        table.append(dict(threshold=t, tp=tp, fn=fn, fp=fp, tn=tn,
                          precision=round(precision, 4), recall=round(recall, 4),
                          false_positive_rate=round(fp / (fp + tn), 4) if fp + tn else 0.0,
                          f1=round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0,
                          alert_rows=alerts))
        for k in kind_n:
            by_kind[k][t] = round(kind_hit[k] / kind_n[k], 4)
    return table, dict(by_kind)


def save(table: list[dict], by_kind: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "metrics_by_threshold.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)
    with open(out_dir / "rate_by_perturbation.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["perturbation"] + THRESHOLDS)
        for k, d in by_kind.items():
            w.writerow([k] + [d[t] for t in THRESHOLDS])


def as_text(table: list[dict]) -> str:
    lines = ["threshold  precision  recall     FPR    F1    TP   FN   FP   TN  alert rows"]
    for r in table:
        lines.append(f"{r['threshold']:>9}  {r['precision']:>9.1%}  {r['recall']:>6.1%}  "
                     f"{r['false_positive_rate']:>6.1%}  {r['f1']:.3f}  {r['tp']:>3}  {r['fn']:>3}  "
                     f"{r['fp']:>3}  {r['tn']:>3}  {r['alert_rows']:>10}")
    return "\n".join(lines)
