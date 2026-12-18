"""Alert store, disposition rules and a tamper-evident audit log (SQLite).

Rules enforced here, not left to the analyst:
  * a decision is TRUE_MATCH, FALSE_POSITIVE or ESCALATE
  * the reason code must belong to that decision
  * TRUE_MATCH and ESCALATE need a written note
  * a TRUE_MATCH is only confirmed after a second person approves it (four-eyes)
  * every action is appended to audit_log; each entry stores the hash of the
    previous entry, so editing or deleting history breaks the chain
"""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

REASON_CODES = {
    "FALSE_POSITIVE": {
        "FP-NAME": "Name differs materially once the full name is compared",
        "FP-DOB": "Date of birth / incorporation does not match the listed party",
        "FP-GEO": "Country, nationality or address does not match",
        "FP-TYPE": "Party type differs (individual vs company)",
        "FP-ID": "Identifier differs (passport, tax or registration number)",
    },
    "TRUE_MATCH": {
        "TM-EXACT": "Name and secondary identifiers match the listed party",
        "TM-ALIAS": "Matches a listed alias and secondary identifiers",
        "TM-ID": "A unique identifier matches the listed party",
    },
    "ESCALATE": {
        "ESC-INFO": "Not enough customer data to confirm or clear",
        "ESC-PARTIAL": "Some identifiers match, others conflict",
        "ESC-OWN": "Possible ownership or control link to a listed party",
        "ESC-POLICY": "Needs a compliance officer decision",
    },
}
STATUS_AFTER = {"FALSE_POSITIVE": "CLOSED_FALSE_POSITIVE", "TRUE_MATCH": "PENDING_APPROVAL",
                "ESCALATE": "ESCALATED"}
NOTE_REQUIRED = {"TRUE_MATCH", "ESCALATE"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
  alert_id TEXT PRIMARY KEY, batch TEXT, query_id TEXT, query_name TEXT, query_type TEXT,
  list_source TEXT, entity_uid TEXT, matched_name TEXT, name_kind TEXT, primary_name TEXT,
  entity_type TEXT, program TEXT, score REAL, method TEXT, status TEXT DEFAULT 'OPEN',
  decision TEXT, reason_code TEXT, analyst TEXT, note TEXT, approver TEXT,
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT, actor TEXT, action TEXT,
  alert_id TEXT, details TEXT, prev_hash TEXT, hash TEXT);
"""


class WorkflowError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(ts, actor, action, alert_id, details, prev_hash) -> str:
    payload = "|".join([ts, actor, action, alert_id or "", details, prev_hash])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Workflow:
    def __init__(self, db_path: Path):
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ---- audit log -------------------------------------------------------
    def _log(self, actor: str, action: str, alert_id: str | None, details: dict) -> None:
        last = self.db.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        prev = last["hash"] if last else "GENESIS"
        ts, body = _now(), json.dumps(details, sort_keys=True)
        self.db.execute("INSERT INTO audit_log (ts_utc, actor, action, alert_id, details, prev_hash, hash) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (ts, actor, action, alert_id, body, prev, _digest(ts, actor, action, alert_id, body, prev)))

    def verify_audit(self) -> tuple[bool, str]:
        prev = "GENESIS"
        for r in self.db.execute("SELECT * FROM audit_log ORDER BY seq"):
            expect = _digest(r["ts_utc"], r["actor"], r["action"], r["alert_id"], r["details"], prev)
            if r["prev_hash"] != prev or r["hash"] != expect:
                return False, f"chain broken at entry {r['seq']}"
            prev = r["hash"]
        n = self.db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        return True, f"{n} entries, chain intact"

    def audit_rows(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()

    # ---- alerts ----------------------------------------------------------
    def create_alerts(self, batch: str, queries: list[dict], hits: list[list], threshold: float,
                      actor: str = "system") -> int:
        """One alert per (screened name, listed entity) scoring >= threshold."""
        start = self.db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        made = 0
        for q, hs in zip(queries, hits):
            for h in hs:
                if h.score < threshold:
                    continue
                made += 1
                alert_id, n = f"A-{start + made:06d}", h.name
                self.db.execute(
                    "INSERT INTO alerts (alert_id, batch, query_id, query_name, query_type, list_source, "
                    "entity_uid, matched_name, name_kind, primary_name, entity_type, program, score, method, "
                    "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (alert_id, batch, q.get("id", ""), q["name"], q.get("type", ""), n.source, n.uid, n.name,
                     n.kind, n.primary, n.etype, n.program, h.score, h.method, _now(), _now()))
                self._log(actor, "ALERT_CREATED", alert_id,
                          {"query": q["name"], "entity": n.uid, "score": h.score, "threshold": threshold})
        self._log(actor, "BATCH_SCREENED", None,
                  {"batch": batch, "names": len(queries), "alerts": made, "threshold": threshold})
        self.db.commit()
        return made

    def get(self, alert_id: str) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()
        if not row:
            raise WorkflowError(f"unknown alert {alert_id}")
        return row

    def alerts(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM alerts ORDER BY score DESC, alert_id").fetchall()

    def disposition(self, alert_id: str, decision: str, reason_code: str, analyst: str, note: str = "") -> str:
        decision, reason_code, note = decision.upper().strip(), reason_code.upper().strip(), (note or "").strip()
        alert = self.get(alert_id)
        if decision not in REASON_CODES:
            raise WorkflowError(f"decision must be one of {sorted(REASON_CODES)}")
        if reason_code not in REASON_CODES[decision]:
            raise WorkflowError(f"reason code {reason_code} is not valid for {decision}; "
                                f"use one of {sorted(REASON_CODES[decision])}")
        if not analyst.strip():
            raise WorkflowError("analyst is required")
        if decision in NOTE_REQUIRED and not note:
            raise WorkflowError(f"a note is required for {decision}")
        if alert["status"] == "CONFIRMED_TRUE_MATCH":
            raise WorkflowError("alert is a confirmed true match and cannot be changed")
        status = STATUS_AFTER[decision]
        self.db.execute("UPDATE alerts SET status=?, decision=?, reason_code=?, analyst=?, note=?, approver=NULL, "
                        "updated_at=? WHERE alert_id=?",
                        (status, decision, reason_code, analyst, note, _now(), alert_id))
        action = "DISPOSITION_CHANGED" if alert["decision"] else "DISPOSITION_SET"
        self._log(analyst, action, alert_id,
                  {"decision": decision, "reason_code": reason_code, "note": note, "status": status,
                   "previous_decision": alert["decision"], "previous_status": alert["status"]})
        self.db.commit()
        return status

    def approve(self, alert_id: str, approver: str) -> str:
        alert = self.get(alert_id)
        if alert["status"] != "PENDING_APPROVAL":
            raise WorkflowError("only a TRUE_MATCH awaiting approval can be approved")
        if approver.strip().lower() == (alert["analyst"] or "").strip().lower():
            raise WorkflowError("four-eyes control: the approver must differ from the analyst")
        self.db.execute("UPDATE alerts SET status='CONFIRMED_TRUE_MATCH', approver=?, updated_at=? WHERE alert_id=?",
                        (approver, _now(), alert_id))
        self._log(approver, "TRUE_MATCH_APPROVED", alert_id, {"analyst": alert["analyst"]})
        self.db.commit()
        return "CONFIRMED_TRUE_MATCH"

    def log_event(self, actor: str, action: str, details: dict) -> None:
        self._log(actor, action, None, details)
        self.db.commit()
