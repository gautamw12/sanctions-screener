"""Run with:  python -m pytest -q"""
import sqlite3

import pytest

from screener.load import ListName
from screener.match import Screener, composite, token_alignment
from screener.normalize import normalize
from screener.workflow import Workflow, WorkflowError


def test_legal_suffixes_are_removed_for_companies_only():
    assert normalize("Evro Polis Ltd.", True) == normalize("EVRO POLIS LIMITED", True) == "EVRO POLIS"
    assert normalize("Acme GmbH", True) == normalize("ACME LLC", True)
    assert normalize("Limited Liability Company Baltinfokom", True) == "BALTINFOKOM"
    assert "SA" in normalize("Sa, Kim", False)          # a person's name is left alone


def test_typo_inside_legal_form_is_still_stripped():
    assert normalize("JOINT STOCK CMOPANY NTV", True) == normalize("JOINT STOCK COMPANY NTV", True)


def test_transliteration_variants_fold_together():
    assert normalize("Mohammed Hussein", False) == normalize("MUHAMMAD HUSAYN", False)
    assert normalize("Sergei", False) == normalize("Sergey", False)


def test_word_order_and_spacing_score_100():
    assert composite("IVANOV VLADIMIR", "VLADIMIR IVANOV")[0] == 100
    assert composite("AERO CARIBBEAN", "AEROCARIBBEAN")[0] == 100


def test_missing_middle_name_scores_high_but_one_shared_word_does_not():
    assert token_alignment("IVANOV VLADIMIR", "IVANOV VLADIMIR VALERIEVICH") == pytest.approx(93.0)
    assert token_alignment("ALI", "ALI HASAN MUHAMMAD") == 0


def _screener():
    mk = lambda uid, name, kind, etype: ListName("TEST", uid, name, name, kind, etype, "PRG")
    return Screener([mk("1", "IVANOV, Vladimir Valeryevich", "primary", "individual"),
                     mk("2", "EVRO POLIS LTD.", "primary", "entity"),
                     mk("2", "EUROPOLIS", "aka", "entity")])


def test_screen_returns_one_hit_per_entity_best_first():
    hits = _screener().screen(["Evro Polis Limited", "Vladimir Ivanov", "Northfield Foods Inc"])
    assert [h.name.uid for h in hits[0]] == ["2"] and hits[0][0].score == 100
    assert hits[1][0].name.uid == "1" and hits[1][0].score >= 90
    assert hits[2] == []


def _workflow(tmp_path):
    wf = Workflow(tmp_path / "t.db")
    hits = _screener().screen(["Evro Polis Limited"])
    wf.create_alerts("b1", [dict(id="q1", name="Evro Polis Limited", type="entity")], hits, 85)
    return wf


def test_disposition_rules(tmp_path):
    wf = _workflow(tmp_path)
    with pytest.raises(WorkflowError):                    # code belongs to another decision
        wf.disposition("A-000001", "FALSE_POSITIVE", "TM-EXACT", "asha")
    with pytest.raises(WorkflowError):                    # note is mandatory
        wf.disposition("A-000001", "TRUE_MATCH", "TM-EXACT", "asha")
    assert wf.disposition("A-000001", "TRUE_MATCH", "TM-EXACT", "asha", "Reg. no. matches") == "PENDING_APPROVAL"
    with pytest.raises(WorkflowError):                    # four-eyes
        wf.approve("A-000001", "Asha")
    assert wf.approve("A-000001", "ben") == "CONFIRMED_TRUE_MATCH"


def test_audit_chain_detects_tampering(tmp_path):
    wf = _workflow(tmp_path)
    wf.disposition("A-000001", "FALSE_POSITIVE", "FP-GEO", "asha")
    assert wf.verify_audit()[0]
    wf.db.execute("UPDATE audit_log SET details = replace(details, 'FP-GEO', 'FP-ID')")
    assert not wf.verify_audit()[0]
