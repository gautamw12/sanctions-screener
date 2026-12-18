"""Command line.  python -m screener <command> --help"""
import argparse
import csv
import json
import time
from datetime import datetime
from pathlib import Path

from . import download as dl
from . import evaluate as ev
from . import testset
from .export_xlsx import export_queue, import_dispositions
from .load import load_lists
from .match import Screener
from .workflow import Workflow, WorkflowError

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "output"


def _screener(args):
    names = load_lists(DATA, with_un=args.with_un)
    print(f"loaded {len(names):,} names for {len({n.uid for n in names}):,} listed parties")
    return names, Screener(names)


def _list_info(names) -> str:
    stamp = datetime.fromtimestamp((DATA / "ofac" / "sdn.csv").stat().st_mtime).strftime("%Y-%m-%d")
    return f"OFAC SDN downloaded {stamp}; {len({n.uid for n in names}):,} parties, {len(names):,} names"


def main() -> None:
    p = argparse.ArgumentParser(prog="screener", description=__doc__)
    p.add_argument("--db", default=str(OUT / "screening.db"))
    p.add_argument("--with-un", action="store_true", help="also screen against the UN consolidated list")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("download", help="download the OFAC and UN lists")
    b = sub.add_parser("build-testset", help="write the 500-name labelled test set")
    b.add_argument("--seed", type=int, default=42)
    b.add_argument("--out", default=str(OUT / "testset.csv"))
    e = sub.add_parser("evaluate", help="precision / recall / FPR by threshold")
    e.add_argument("--testset", default=str(OUT / "testset.csv"))
    s = sub.add_parser("screen", help="screen a CSV of names and raise alerts")
    s.add_argument("input", help="CSV with a name column (query_name or name); optional id and type columns")
    s.add_argument("--threshold", type=float, default=85)
    s.add_argument("--batch", default="")
    q = sub.add_parser("queue-export", help="write the Excel review queue")
    q.add_argument("--out", default=str(OUT / "review_queue.xlsx"))
    q.add_argument("--threshold", type=float, default=85)
    d = sub.add_parser("disposition", help="record a decision on one alert")
    d.add_argument("alert_id")
    d.add_argument("decision", choices=["TRUE_MATCH", "FALSE_POSITIVE", "ESCALATE"])
    d.add_argument("reason_code")
    d.add_argument("--analyst", required=True)
    d.add_argument("--note", default="")
    a = sub.add_parser("approve", help="second-person approval of a TRUE_MATCH")
    a.add_argument("alert_id")
    a.add_argument("--approver", required=True)
    i = sub.add_parser("import-dispositions", help="load decisions typed into the Excel queue")
    i.add_argument("workbook")
    i.add_argument("--analyst", default="")
    sub.add_parser("audit-verify", help="check the audit log hash chain")
    x = sub.add_parser("audit-export", help="write the audit log to CSV")
    x.add_argument("--out", default=str(OUT / "audit_log.csv"))
    args = p.parse_args()
    OUT.mkdir(exist_ok=True)

    if args.cmd == "download":
        return dl.download(DATA)
    if args.cmd == "build-testset":
        rows = testset.build(load_lists(DATA), args.seed)
        testset.save(rows, Path(args.out))
        return print(f"wrote {len(rows)} names to {args.out}")
    if args.cmd == "evaluate":
        _, scr = _screener(args)
        rows = testset.read(Path(args.testset))
        t0 = time.time()
        table, by_kind = ev.evaluate(rows, scr.screen([r["query_name"] for r in rows]))
        # the default test set writes to output/; any other goes to its own subfolder
        dest = OUT if Path(args.testset).name == "testset.csv" else OUT / Path(args.testset).stem
        ev.save(table, by_kind, dest)
        print(f"screened {len(rows)} names in {time.time() - t0:.1f}s\n" + ev.as_text(table))
        return print(f"\nwrote metrics_by_threshold.csv and rate_by_perturbation.csv to {dest}")

    wf = Workflow(Path(args.db))
    try:
        if args.cmd == "screen":
            names, scr = _screener(args)
            with open(args.input, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            col = "query_name" if "query_name" in rows[0] else "name"
            queries = [dict(id=r.get("test_id") or r.get("id", ""), name=r[col],
                            type=r.get("query_type") or r.get("type", "")) for r in rows]
            batch = args.batch or Path(args.input).stem
            made = wf.create_alerts(batch, queries, scr.screen([x["name"] for x in queries]), args.threshold)
            print(f"{len(queries)} names screened at threshold {args.threshold:g}: {made} alerts raised (batch {batch})")
        elif args.cmd == "queue-export":
            n = export_queue(wf, Path(args.out), args.threshold, _list_info(load_lists(DATA, with_un=args.with_un)), OUT)
            print(f"wrote {n} alerts to {args.out}")
        elif args.cmd == "disposition":
            print(args.alert_id, "->", wf.disposition(args.alert_id, args.decision, args.reason_code, args.analyst, args.note))
        elif args.cmd == "approve":
            print(args.alert_id, "->", wf.approve(args.alert_id, args.approver))
        elif args.cmd == "import-dispositions":
            applied, rejected = import_dispositions(wf, Path(args.workbook), args.analyst)
            print(f"{applied} decisions applied, {len(rejected)} rejected")
            for msg in rejected:
                print("  rejected", msg)
        elif args.cmd == "audit-verify":
            ok, msg = wf.verify_audit()
            print(("OK: " if ok else "FAILED: ") + msg)
            raise SystemExit(0 if ok else 1)
        elif args.cmd == "audit-export":
            rows = wf.audit_rows()
            with open(args.out, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["seq", "ts_utc", "actor", "action", "alert_id", "details", "prev_hash", "hash"])
                w.writerows([tuple(r) for r in rows])
            print(f"wrote {len(rows)} audit entries to {args.out}")
    except WorkflowError as exc:
        raise SystemExit(f"rejected: {exc}")


if __name__ == "__main__":
    main()
