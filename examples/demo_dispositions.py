"""Record a few sample decisions so the queue and audit log are not empty.

The screened names are the synthetic test set, so each note states how the
test record was made rather than inventing customer facts.
Run from the project root:  python examples/demo_dispositions.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from screener.workflow import Workflow, WorkflowError  # noqa: E402

wf = Workflow(ROOT / "output" / "screening.db")
pick = lambda where: wf.db.execute(f"SELECT * FROM alerts WHERE status='OPEN' AND {where} ORDER BY score DESC LIMIT 1").fetchone()

fp = pick("query_id IN (SELECT query_id FROM alerts GROUP BY query_id HAVING COUNT(*) >= 3) AND method='token_align' AND score < 95")
tm = pick("score = 100 AND entity_type = 'entity' AND name_kind = 'primary'")
esc = pick("method = 'token_align' AND entity_type = 'individual' AND score BETWEEN 88 AND 94 AND alert_id != '%s'" % fp["alert_id"])

# 1. A rejected attempt: the reason code belongs to a different decision.
try:
    wf.disposition(fp["alert_id"], "FALSE_POSITIVE", "TM-EXACT", "analyst1")
except WorkflowError as exc:
    print("rejected as expected:", exc)

print(fp["alert_id"], wf.disposition(fp["alert_id"], "FALSE_POSITIVE", "FP-NAME", "analyst1",
      f"Sample decision. Screened '{fp['query_name']}' against '{fp['matched_name']}': words overlap but the full names differ."))
print(tm["alert_id"], wf.disposition(tm["alert_id"], "TRUE_MATCH", "TM-EXACT", "analyst1",
      f"Sample decision. Test record was derived from this SDN entry ('{tm['matched_name']}')."))
print(tm["alert_id"], wf.approve(tm["alert_id"], "reviewer1"))
print(esc["alert_id"], wf.disposition(esc["alert_id"], "ESCALATE", "ESC-INFO", "analyst1",
      "Sample decision. Partial name match only; date of birth and nationality needed to confirm or clear."))
ok, msg = wf.verify_audit()
print("audit:", msg)
