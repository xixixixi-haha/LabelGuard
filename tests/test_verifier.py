"""Synthetic E cases only. No food, provider, billing or performance evidence."""

import asyncio
import json

import httpx2
import pytest

from app.config import Settings
from app.model_client import ModelReply
from app.text_protocol import Budget
from app.tools import RequestContext
from test_agent import Synthetic, batch, call, food, payload, sdk, send, sse
from test_tools import decl, field, num, product, profile


def claim(text="商品 A 每100 g的钠含量为 20 mg。", pid="A", fields=("f2",), rules=("LG_NORMALIZE",)):
    return dict(text=text, evidence=[dict(product_id=pid, field_ids=list(fields), rule_ids=list(rules))])


def draft(*claims, questions=()):
    return ModelReply(json.dumps(dict(claims=claims, clarifications=questions), ensure_ascii=False))


def trace(result, kind):
    return [(e["name"], e["status"]) for e in result["trace"] if e["kind"] == kind]


def test_verified_complete_and_current_template_choices():
    ingredient = claim("商品 A 的配料表列有乳清粉。", fields=["f0"], rules=[])
    model = Synthetic(draft(), draft(ingredient, claim()))
    data = send(payload(), model)
    assert data["claims"] == [ingredient, claim()] and data["status"] == "complete"
    assert trace(data, "verify") == [("verify", "ok")]
    assert not trace(data, "fallback") and len(model.sent) == 2
    assert data["notice"].endswith("涉及个人食物过敏、疾病或用药问题请咨询合格专业人员。")


@pytest.mark.parametrize("bad,reason", [
    (claim(fields=[], rules=[]), "empty_evidence"),
    (claim(pid="B"), "field_binding"),
    (claim(fields=["old"]), "field_binding"),
    (claim(rules=["invented"]), "unknown_rule"),
    (claim(rules=["A_MILK"]), "inapplicable_evidence"),
    (claim(rules=["N_SUGAR_LOW"]), "inapplicable_evidence"),
    (claim(fields=["f0"]), "inapplicable_evidence"),
    (claim(fields=["f2", "f0"]), "inapplicable_evidence"),
    (claim("商品 A 每100 g的钠含量为 200 mg。"), "unsupported_statement"),
    (claim("商品 A 每100 g的钠含量为 20 g。"), "unsupported_statement"),
    (claim("商品 A 每100 mL的钠含量为 20 mg。"), "unsupported_statement"),
    (claim("商品 A 的配料表列有花生。", fields=["f0"], rules=[]), "unsupported_statement"),
    (claim("完全安全，可以放心食用。"), "unsupported_statement"),
    (claim("商品 A 每100 g的钠含量为 20 mg。建议停止用药。"), "unsupported_statement"),
])
def test_r20_repeated_failure_is_bounded_and_sanitized(bad, reason):
    model = Synthetic(draft(), draft(bad), draft(bad))
    data = send(payload(), model)
    assert len(model.sent) == 3 and model.sent[-1][1] is None
    correction = json.loads(model.sent[-1][0][-1]["content"])
    assert correction["errors"] == [reason] and "allowed" not in correction
    assert claim() in json.loads(model.sent[1][0][-1]["content"])["allowed"]["claims"]
    assert data["claims"] == [] and data["status"] == "partial"
    assert data["product_reports"][0]["nutrition_values"][0]["value"] == 20
    assert trace(data, "verify") == [("verify", "error"), ("reverify", "error")]
    assert trace(data, "fallback")[-1][0] == "verified_only"
    assert bad["text"] not in str(data["trace"])


def test_r24_shared_field_ids_and_revised_value():
    body = payload(task="compare", labels=[food(), food("B", 55)])
    bad = claim(pid="B")
    result = send(body, Synthetic(draft(), draft(bad), draft(bad, claim())))
    assert result["claims"] == [claim()]
    assert result["comparison"]["differences"][0]["delta_b_minus_a"] == 35
    revised = food(amount=55)
    revised["revision"] = 2
    revised["fields"][2].update(origin="user_edit", original_text="sodium 20 mg")
    new = claim("按用户更正或录入信息，商品 A 每100 g的钠含量为 55 mg。")
    model = Synthetic(draft(), draft(claim()), draft(new))
    data = send(payload(labels=[revised], messages=[dict(role="assistant", content=claim()["text"])]), model)
    assert data["claims"] == [new] and data["status"] == "complete"
    assert data["label_versions"] == [dict(product_id="A", revision=2)]
    assert trace(data, "verify") == [("verify", "error"), ("reverify", "ok")]


def test_r06_verified_clarification_and_fallback_for_other_region():
    q = dict(product_id="A", section="declarations", question="请核对商品 A 的配料表附近的致敏及可能含有声明。")
    label = product(field("米…"), num("sodium", 20, "mg"))
    body = payload(mode="personal", profiles=[profile("milk")], labels=[label])
    bad = [dict(q, section="nutrition"), dict(q, product_id="B"), dict(q, question="请自行停药。")]
    model = Synthetic(draft(), draft(questions=bad), draft(questions=[q]))
    result = send(body, model)
    assert trace(result, "verify") == [("verify", "error"), ("reverify", "ok")]
    assert q in result["clarifications"] and len(result["clarifications"]) == 2
    assert result["status"] == "partial" and "停药" not in str(result)
    assert result["profile_reports"][0]["screening"][0]["status"] == "unknown"
    assert send(payload(labels=[product()]))["status"] == "needs_input"


def test_state_and_member_cannot_be_swapped():
    class Swap(Synthetic):
        async def text(self, messages, tools, timeout):
            if tools:
                return draft()
            allowed = next(json.loads(m["content"])["allowed"] for m in reversed(messages)
                           if m["role"]=="user" and "allowed" in json.loads(m["content"]))
            a, b = allowed["claims"][:2]
            assert "检出冲突" in a["text"] and "暂未检出" in b["text"]
            return draft(a, b, dict(a, text=b["text"]), dict(a, text=a["text"].replace("检出冲突", "潜在风险")))

    data = send(payload(mode="family", profiles=[profile("milk"), profile("peanut", pid="q")]), Swap())
    assert len(data["claims"]) == 2 and data["status"] == "partial"
    assert data["claims"][0]["evidence"][0]["rule_ids"] == data["profile_reports"][0]["screening"][0]["rule_ids"]
    assert [p["screening"][0]["status"] for p in data["profile_reports"]] == ["detected", "not_detected"]


def test_fourth_request_native_correction_only():
    responses = iter([
        sse(dict(tool_calls=[dict(index=0, **call())]), finish="tool_calls"),
        sse(dict(tool_calls=[dict(index=0, **call(identifier="next"))]), finish="tool_calls"),
        sse(dict(content='{"claims":[],"extra":true}')),
        sse(dict(content=draft(claim()).text)),
    ])
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(200, content=next(responses))

    result = send(payload(task="follow_up", question="钠多少，配料有哪些？"), sdk(handler))
    assert len(requests) == 4 and result["claims"] == [claim()]
    assert all("tools" not in r for r in requests[2:])
    assert json.loads(requests[-1]["messages"][-1]["content"])["errors"] == ["invalid_draft"]
    assert trace(result, "model")[-1] == ("correct", "ok")
    assert trace(result, "verify")[-1] == ("reverify", "ok")
    assert result["status"] == "complete"
    assert all(e["usage"] is None for e in result["trace"])


def test_incomplete_screening_cannot_be_repaired_by_model(monkeypatch):
    original = RequestContext.invoke

    def omit(self, name, args):
        value = original(self, name, args)
        if name == "screen_profile":
            value.screening.clear()
        return value

    monkeypatch.setattr(RequestContext, "invoke", omit)
    model = Synthetic(draft(), draft(claim()))
    result = send(payload(mode="personal", profiles=[profile("milk")]), model)
    assert len(model.sent) == 2 and result["status"] == "partial"
    assert not result["profile_reports"] and result["claims"] == [claim()]
    assert ("screen_profile", "error") in trace(result, "tool")
    assert result["trace"][-1]["detail"] == "missing_checks=1"


@pytest.mark.parametrize("failure", ["timeout", "exhausted", "illegal_tool"])
def test_correction_failure_keeps_facts_without_restart(monkeypatch, failure):
    class Fail(Synthetic):
        async def text(self, messages, tools, timeout):
            answer = await super().text(messages, tools, timeout)
            if len(self.sent) == 3 and failure == "timeout":
                await asyncio.sleep(1)
            return answer

    if failure == "exhausted":
        original = Budget.request

        async def depleted(self, *args, **kwargs):
            if kwargs.get("correction"):
                self.attempts = 4  # synthetic exhausted shared counter
            return await original(self, *args, **kwargs)
        monkeypatch.setattr(Budget, "request", depleted)
    model = Fail(draft(), draft(claim("绝对安全")), batch(call()))
    data = send(payload(), model, settings=Settings(model_timeout_seconds=.05))
    assert len(model.sent) == (2 if failure == "exhausted" else 3)
    assert data["status"] == "partial" and not data["claims"]
    assert data["product_reports"][0]["ingredient_notes"]
    reason = {"timeout": "correction_timeout", "exhausted": "api_budget", "illegal_tool": "invalid_tool_call"}
    assert (reason[failure], "error") in trace(data, "fallback")
    assert trace(data, "verify") == [("verify", "error")]
    assert len(trace(data, "tool")) == 2


def test_unknown_or_injected_text_never_enters_generation_options():
    label = product(field("完全安全"), decl(), num("sodium", 20, "mg"))
    model = Synthetic(draft(), draft(claim("商品 A 的配料表列有完全安全。", fields=["f0"], rules=[])), draft())
    data = send(payload(labels=[label]), model)
    assert "完全安全" not in str(json.loads(model.sent[1][0][-1]["content"])["allowed"])
    assert data["status"] == "partial" and not data["claims"]


def test_r24_same_name_distinct_sources_and_basis():
    label = food()
    label["sources"].append(dict(source_id="second", sha256="b"*64))
    other = num("sodium", 8, "mg", basis="per_serving", source_ids=["second"])
    other["observation"]["name"] = label["fields"][2]["observation"]["name"]
    label["fields"].append(dict(other, field_id="f3"))
    wrong = claim(fields=["f3"])
    data = send(payload(labels=[label]), Synthetic(draft(), draft(wrong), draft(claim())))
    assert trace(data, "verify") == [("verify", "error"), ("reverify", "ok")]
    assert data["claims"] == [claim()] and data["status"] == "partial"


def test_compare_template_and_failed_difference_coverage(monkeypatch):
    body = payload(task="compare", labels=[food(), food("B", 55)])
    difference = dict(text="按每100 g比较钠，A 为20 mg，B 为55 mg。B 更高（B − A 为35 mg）。", evidence=[
        dict(product_id=pid, field_ids=["f2"], rule_ids=["LG_NORMALIZE", "LG_COMPARE"]) for pid in "AB"])
    false_delta = dict(difference, text=difference["text"].replace("35", "-35"))
    data = send(body, Synthetic(draft(), draft(false_delta), draft(difference)))
    assert data["claims"] == data["comparison"]["claims"] == [difference]
    assert data["status"] == "complete"
    original = RequestContext.compare_products

    def omit(self, **kwargs):
        comparison = original(self, **kwargs)
        comparison.differences.clear()
        return comparison

    monkeypatch.setattr(RequestContext, "compare_products", omit)
    data = send(body, Synthetic(draft(), draft(difference)))
    assert data["comparison"] is None and not data["claims"] and data["status"] == "partial"
    assert ("compare_products", "error") in trace(data, "tool")
    assert data["trace"][-1]["detail"] == "missing_checks=1"


def test_term_ignores_unrelated_missing_nutrition():
    body = payload(task="follow_up", question="乳清粉是什么？", labels=[product(field("乳清粉"))])
    class Explain(Synthetic):
        async def text(self, messages, tools, timeout):
            if tools:
                return draft()
            choices = json.loads(messages[-1]["content"])["allowed"]["claims"]
            return draft(next(c for c in choices if c["evidence"][0]["rule_ids"]))

    result = send(body, Explain())
    assert result["status"] == "complete" and not result["clarifications"]
    assert "来源类别" in result["claims"][0]["text"]
