"""Excel review queue: export open alerts for analysts, import their decisions back."""
import csv
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .workflow import REASON_CODES, Workflow, WorkflowError

FONT = "Arial"
HEAD_FILL = PatternFill("solid", start_color="1F3864")
INPUT_FILL = PatternFill("solid", start_color="FFF2CC")
THIN = Side(style="thin", color="BFBFBF")
COLUMNS = [("Alert ID", 11), ("Status", 24), ("Score", 8), ("Band", 9), ("Screened name", 38),
           ("Screened type", 13), ("Matched list name", 42), ("Name kind", 10),
           ("Primary listed name", 42), ("List", 10), ("Entity ID", 12), ("Entity type", 12),
           ("Programme", 26), ("Match method", 13), ("Disposition", 17), ("Reason code", 13),
           ("Analyst", 14), ("Note", 46), ("Approver", 14)]
INPUT_COLS = (15, 16, 17, 18)             # Disposition, Reason code, Analyst, Note


def _header(ws, row, labels):
    for col, label in enumerate(labels, 1):
        c = ws.cell(row=row, column=col, value=label)
        c.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
        c.fill = HEAD_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)


def _style_block(ws, first_row, last_row, last_col):
    for row in ws.iter_rows(min_row=first_row, max_row=last_row, max_col=last_col):
        for c in row:
            if not c.font or c.font.name != FONT:
                c.font = Font(name=FONT, size=10)
            c.border = Border(bottom=THIN)


def export_queue(wf: Workflow, path: Path, threshold: float, list_info: str, metrics_dir: Path | None = None) -> int:
    alerts = wf.alerts()
    wb = Workbook()
    ws = wb.active
    ws.title = "Review Queue"
    _header(ws, 1, [c[0] for c in COLUMNS])
    for i, (_, width) in enumerate(COLUMNS, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    for r, a in enumerate(alerts, 2):
        values = [a["alert_id"], a["status"], a["score"], f'=IF(C{r}>=95,"High",IF(C{r}>=88,"Medium","Low"))',
                  a["query_name"], a["query_type"], a["matched_name"], a["name_kind"], a["primary_name"],
                  a["list_source"], a["entity_uid"], a["entity_type"], a["program"], a["method"],
                  a["decision"], a["reason_code"], a["analyst"], a["note"], a["approver"]]
        for col, v in enumerate(values, 1):
            c = ws.cell(row=r, column=col, value=v)
            c.font = Font(name=FONT, size=10)
            c.border = Border(bottom=THIN)
            if col in INPUT_COLS:
                c.fill = INPUT_FILL
            if col == 18:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=r, column=3).number_format = "0.0"
    last = max(len(alerts) + 1, 2)
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"
    ws.row_dimensions[1].height = 30
    dv1 = DataValidation(type="list", formula1='"TRUE_MATCH,FALSE_POSITIVE,ESCALATE"', allow_blank=True,
                         showErrorMessage=True, errorTitle="Disposition", error="Pick a value from the list.")
    n_codes = sum(len(v) for v in REASON_CODES.values())
    dv2 = DataValidation(type="list", formula1=f"='Reason Codes'!$B$2:$B${n_codes + 1}", allow_blank=True,
                         showErrorMessage=True, errorTitle="Reason code", error="Pick a code from the Reason Codes sheet.")
    ws.add_data_validation(dv1)
    ws.add_data_validation(dv2)
    dv1.add(f"O2:O{last}")
    dv2.add(f"P2:P{last}")
    red, amber, green = (PatternFill("solid", start_color=c) for c in ("F8CBAD", "FFE699", "C6E0B4"))
    ws.conditional_formatting.add(f"D2:D{last}", CellIsRule(operator="equal", formula=['"High"'], fill=red))
    ws.conditional_formatting.add(f"D2:D{last}", CellIsRule(operator="equal", formula=['"Medium"'], fill=amber))
    ws.conditional_formatting.add(f"B2:B{last}", FormulaRule(formula=['$B2="OPEN"'], font=Font(name=FONT, bold=True, color="C00000")))
    ws.conditional_formatting.add(f"B2:B{last}", FormulaRule(formula=['LEFT($B2,6)="CLOSED"'], fill=green))

    # ---- Summary ---------------------------------------------------------
    sm = wb.create_sheet("Summary")
    sm["A1"] = "Sanctions screening review queue"
    sm["A1"].font = Font(name=FONT, bold=True, size=14)
    info = [("Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")),
            ("List data", list_info), ("Alert threshold (score)", threshold),
            ("Alerts in queue", f"=COUNTA('Review Queue'!A2:A{last})")]
    for i, (k, v) in enumerate(info, 3):
        sm.cell(row=i, column=1, value=k)
        sm.cell(row=i, column=2, value=v)
    _header(sm, 9, ["Status", "Alerts"])
    statuses = ["OPEN", "CLOSED_FALSE_POSITIVE", "ESCALATED", "PENDING_APPROVAL", "CONFIRMED_TRUE_MATCH"]
    for i, st in enumerate(statuses, 10):
        sm.cell(row=i, column=1, value=st)
        sm.cell(row=i, column=2, value=f"=COUNTIF('Review Queue'!$B$2:$B${last},A{i})")
    sm.cell(row=15, column=1, value="Total").font = Font(name=FONT, bold=True, size=10)
    sm.cell(row=15, column=2, value="=SUM(B10:B14)")
    _header(sm, 18, ["Score band", "Alerts", "Still open"])
    for i, band in enumerate(["High", "Medium", "Low"], 19):
        sm.cell(row=i, column=1, value=band)
        sm.cell(row=i, column=2, value=f"=COUNTIF('Review Queue'!$D$2:$D${last},A{i})")
        sm.cell(row=i, column=3, value=f"=COUNTIFS('Review Queue'!$D$2:$D${last},A{i},'Review Queue'!$B$2:$B${last},\"OPEN\")")
    sm["A23"] = "Bands: High = score 95+, Medium = 88 to under 95, Low = below 88 (formula in Review Queue column D)."
    sm["A23"].font = Font(name=FONT, italic=True, size=9, color="595959")
    sm.column_dimensions["A"].width = 30
    sm.column_dimensions["B"].width = 44
    sm.column_dimensions["C"].width = 12
    _style_block(sm, 3, 21, 3)
    for r in range(3, 7):
        sm.cell(row=r, column=2).alignment = Alignment(horizontal="left")

    # ---- Metrics (copied from the evaluation run) ------------------------
    mt = wb.create_sheet("Metrics")
    mt["A1"] = "Accuracy on the 500-name test set, by alert threshold"
    mt["A1"].font = Font(name=FONT, bold=True, size=12)
    mt["A2"] = "Source: output/metrics_by_threshold.csv, produced by `python -m screener evaluate`. Static values."
    mt["A2"].font = Font(name=FONT, italic=True, size=9, color="595959")
    row = 4
    for fname, title in (("metrics_by_threshold.csv", None), ("rate_by_perturbation.csv",
                         "Share of names alerting, by how the test name was made (recall for match types, false-positive rate for clean types)")):
        f = (metrics_dir or Path(".")) / fname
        if not f.exists():
            continue
        if title:
            mt.cell(row=row, column=1, value=title).font = Font(name=FONT, bold=True, size=10)
            row += 1
        with open(f, newline="") as fh:
            data = list(csv.reader(fh))
        _header(mt, row, [h.replace("_", " ") for h in data[0]])
        for line in data[1:]:
            row += 1
            for col, v in enumerate(line, 1):
                try:
                    num = float(v)
                    c = mt.cell(row=row, column=col, value=int(num) if num.is_integer() and num > 1 else num)
                    if 0 <= num <= 1 and not (fname.startswith("metrics") and col in (1, 2, 3, 4, 5, 10)):
                        c.number_format = "0.0%"
                except ValueError:
                    mt.cell(row=row, column=col, value=v)
        _style_block(mt, 4, row, 12)
        row += 3
    mt.column_dimensions["A"].width = 30
    for col in "BCDEFGHIJKL":
        mt.column_dimensions[col].width = 12

    # ---- Reason codes ----------------------------------------------------
    rc = wb.create_sheet("Reason Codes")
    _header(rc, 1, ["Disposition", "Reason code", "Meaning"])
    r = 2
    for decision, codes in REASON_CODES.items():
        for code, meaning in codes.items():
            rc.append([decision, code, meaning])
            r += 1
    _style_block(rc, 2, r - 1, 3)
    for col, w in zip("ABC", (18, 14, 70)):
        rc.column_dimensions[col].width = w

    # ---- About -----------------------------------------------------------
    ab = wb.create_sheet("About")
    lines = ["How to use this workbook",
             "1. Work the Review Queue from the top: alerts are sorted by score, highest first.",
             "2. Fill only the yellow cells: Disposition, Reason code, Analyst, Note.",
             "3. Disposition is TRUE_MATCH, FALSE_POSITIVE or ESCALATE. The reason code must belong to that disposition (see Reason Codes).",
             "4. A note is required for TRUE_MATCH and ESCALATE. A TRUE_MATCH stays PENDING_APPROVAL until a second person approves it.",
             "5. Save, then load decisions back with:  python -m screener import-dispositions <this file>",
             "   Invalid rows are rejected with a reason; valid rows are written to the audit log.",
             "Rows that already carry a disposition show what a completed row looks like.",
             "Score is 0 to 100. Match method shows which comparison produced it: token_sort (word order), compact (spacing), token_align (missing words)."]
    for i, text in enumerate(lines, 1):
        ab.cell(row=i, column=1, value=text).font = Font(name=FONT, bold=(i == 1), size=12 if i == 1 else 10)
    ab.column_dimensions["A"].width = 130
    wb.save(path)
    wf.log_event("system", "QUEUE_EXPORTED", {"file": Path(path).name, "alerts": len(alerts)})
    return len(alerts)


def import_dispositions(wf: Workflow, path: Path, default_analyst: str = "") -> tuple[int, list[str]]:
    """Apply decisions typed into the workbook. Returns (applied, rejected messages)."""
    ws = load_workbook(path)["Review Queue"]
    applied, rejected = 0, []
    for row in ws.iter_rows(min_row=2, values_only=True):
        alert_id, decision, reason, analyst, note = row[0], row[14], row[15], row[16], row[17]
        if not alert_id or not decision:
            continue
        current = wf.get(alert_id)
        if (current["decision"], current["reason_code"], current["note"] or "") == (decision, reason, note or ""):
            continue                                      # nothing changed
        try:
            wf.disposition(alert_id, str(decision), str(reason or ""), str(analyst or default_analyst), str(note or ""))
            applied += 1
        except WorkflowError as exc:
            rejected.append(f"{alert_id}: {exc}")
    return applied, rejected
