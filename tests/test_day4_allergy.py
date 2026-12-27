"""Focused offline regressions beyond the 40-case matrix."""
import pytest

from app.agent import allergy_focus
from test_agent import Synthetic, payload, send
from test_day4_matrix import MILK, Pick, ask
from test_tools import decl, field, num, product, profile
from test_verifier import draft, trace


@pytest.mark.parametrize("q", [
    "我没有乳制品过敏", "我对乳制品过敏吗？", "我孩子对乳制品过敏",
    "我乳糖不耐受", "我对乳制品过敏原了解不多",
])
def test_no_inferred_allergy(q):
    assert not allergy_focus(q)


def test_mixed_question():
    r, text = ask(MILK + "另外热量多少？", product(field("乳清粉"), decl(), num("energy",800,"kJ")))
    assert "乳清粉" in text and "800 kJ" in text
    assert ("normalize_nutrition","ok") in trace(r,"tool")


def test_only_lactose():
    r, text = ask(MILK, product(field("乳糖"),decl()))
    assert "不能据此确定乳蛋白" in text and "建议避开" not in text
    assert "LG_READ_LACTOSE" in r["claims"][0]["evidence"][0]["rule_ids"]


def test_family_not_overwritten():
    body = payload(task="follow_up",question=MILK,mode="family",
                   profiles=[profile("milk"),profile("soy",pid="s")],
                   labels=[product(field("牛乳含量≥50%"),decl())])
    r = send(body,Pick())
    assert [p["screening"][0]["status"] for p in r["profile_reports"]] == ["detected","not_detected"]
    assert not r["clarifications"]


def test_unrelated_profile_cannot_replace_current_answer():
    body = payload(task="follow_up",question=MILK,mode="personal",profiles=[profile("soy")],
                   labels=[product(field("牛乳"),decl())])
    milk, soy = send(body,Pick())["claims"]
    r = send(body,Synthetic(draft(),draft(soy),draft(milk)))
    assert trace(r,"verify") == [("verify","error"),("reverify","ok")]
    assert r["claims"] == [soy,milk]


def test_same_id_changed_evidence():
    label = product(field("牛乳"),decl())
    r, _ = ask(MILK, label)
    claim = r["claims"][0]
    claim["evidence"][0]["field_ids"] = ["f1"]
    bad = draft(claim)
    result = send(payload(task="follow_up",question=MILK,labels=[label]),Synthetic(draft(),bad,bad))
    assert not result["claims"] and result["status"] == "partial"
