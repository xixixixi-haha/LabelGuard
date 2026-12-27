"""Synthetic food, dialogue, model calls, timings and usage only. No live evidence."""

import asyncio
import json
from time import monotonic
from types import SimpleNamespace

import httpx2
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import SecretStr

from app.agent import Budget
from app.config import Settings
from app.contracts import AnalysisResult, Error
from app.labels import revise_label
from app.main import create_app
from app.model_client import ModelClient, ModelFailure, ModelReply
from app.tools import RequestContext
from test_tools import SCHEMA, decl, field, num, product, profile


URL = "/api/v1/analyze"
DRAFT = '{"claims":[],"clarifications":[]}'
LOOKUP = "lookup_ingredients"
NUTRITION = "normalize_nutrition"
SCREEN = "screen_profile"
COMPARE = "compare_products"


def food(pid="A", amount=20):
    return product(field("乳清粉"), decl(), num("sodium", amount, "mg"), pid=pid)


def payload(**kwargs):
    return dict(dict(request_id="synthetic", task="analyze", mode="general", labels=[food()],
                     profiles=[], question=None, messages=[]), **kwargs)


def call(name=LOOKUP, args=None, identifier="call_1"):
    if args is None:
        args = dict(product_id="A", query=None)
    return dict(id=identifier, type="function", function=dict(
        name=name, arguments=args if isinstance(args, str) else json.dumps(args)))


def batch(*calls):
    return ModelReply("", tool_calls=calls)


class Synthetic:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.sent = []

    async def text(self, messages, tools, timeout):
        self.sent.append((messages, tools, timeout))
        return next(self.responses, ModelReply(DRAFT))


def send(body, model=None, status=200, settings=None):
    app = create_app(settings or Settings(), model_client=model or Synthetic())
    with TestClient(app) as client:
        response = client.post(URL, json=body)
    assert response.status_code == status, response.text[:200]
    data = response.json()
    cls = AnalysisResult if status == 200 else Error
    Draft202012Validator(SCHEMA).evolve(schema={"$ref": "#/$defs/" + cls.__name__}).validate(data)
    cls.model_validate(data)
    return data


@pytest.mark.parametrize("changes", [
    dict(labels=[]), dict(labels=[food(), food("B")]), dict(task="compare"),
    dict(task="compare", labels=[food(), food()]), dict(question="钠？"),
    dict(task="follow_up"), dict(task="follow_up", question=" ？ "),
    dict(task="follow_up", question="x"*801), dict(profiles=[profile()]),
    dict(mode="personal"), dict(mode="personal", profiles=[profile(), profile(pid="q")]),
    dict(mode="family", profiles=[profile()]), dict(mode="family", profiles=[profile()]*2),
    dict(mode="family", profiles=[profile(pid=str(n)) for n in range(6)]),
    dict(mode="personal", profiles=[profile("fake")]),
    dict(mode="personal", profiles=[profile(nutrients=["other"])]),
    dict(mode="personal", profiles=[profile(custom=[" "])]),
    dict(messages=[dict(role="assistant", content="x")]*4),
    dict(messages=[dict(role="user", content="x")]*7),
    dict(labels=[product(field("x", source_ids=["outside"]))]), dict(extra=True),
])
def test_invalid_before_model(changes):
    model = Synthetic()
    assert send(payload(**changes), model, 422)["code"] == "invalid_input"
    assert not model.sent


def test_family_program_completion_and_revision_history():
    model = Synthetic(batch(call(args=dict(product_id="A", query="乳清粉"))))
    people = [profile("milk"), profile(nutrients=["sodium"], pid="q")]
    body = payload(task="compare", labels=[food("B", 30), food()], mode="family", profiles=people,
                   messages=[dict(role=role, content="合成过时回答：钠9999")
                             for role in ["user", "assistant"]*3])
    data = send(body, model)
    assert data["request_id"] == "synthetic" and data["task"] == "compare" and data["mode"] == "family"
    assert data["label_versions"] == [dict(product_id=p, revision=1) for p in "BA"]
    assert [p["product_id"] for p in data["product_reports"]] == ["B", "A"]
    assert [(r["product_id"], r["profile_id"]) for r in data["profile_reports"]] == [
        ("B", "p"), ("B", "q"), ("A", "p"), ("A", "q")]
    for r in data["profile_reports"][1::2]:
        assert r["screening"] == [] and r["nutrition_field_ids"] == ["f2"]
    comparison = data["comparison"]
    assert comparison["product_a_id"] == "B" and comparison["product_b_id"] == "A"
    assert comparison["differences"][0]["delta_b_minus_a"] == -10
    assert len(comparison["member_summaries"]) == 2 and comparison["claims"]
    assert "9999" not in json.dumps(data)
    messages = model.sent[1][0]
    assert model.sent[1][1] is None
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool", "user"]
    supplements = json.loads(messages[-1]["content"])["program_results"]
    assert sum(x.get("name") == SCREEN for x in supplements) == 4
    assert sum(x.get("name") == NUTRITION for x in supplements) == 2
    assert sum(x.get("name") == LOOKUP and x["arguments"]["query"] is None for x in supplements) == 2
    assert supplements[-1]["family_summary"] == comparison


def test_revisions_profiles_new_requests_no_vision_or_shared_cache():
    label = food()
    model = Synthetic()
    with TestClient(create_app(Settings(), model_client=model)) as client:
        for i, focus in enumerate(["milk", "peanut", "milk"]):
            if i == 2:
                label = revise_label(label, updates={"f0": field("米")["observation"]}).model_dump()
            data = client.post(URL, json=payload(labels=[label], mode="personal",
                               profiles=[profile(focus)], request_id=f"r{i}")).json()
            assert data["request_id"] == f"r{i}"
            assert data["label_versions"][0]["revision"] == (2 if i == 2 else 1)
            assert data["profile_reports"][0]["screening"][0]["status"] == (
                "detected" if i == 0 else "not_detected")
            assert not any(e["kind"] == "reuse" and e["name"] == SCREEN for e in data["trace"])
    assert "用户更正" in data["product_reports"][0]["ingredient_notes"][0]["text"]


@pytest.mark.parametrize("question,comparison,term", [
    ("乳清粉是什么？", False, True), ("钠有多少？", False, False),
    ("钠相差多少？", True, False), ("哪款更低？", True, False),
    ("有过敏冲突吗？", False, False), ("再看看呢？", False, False),
])
def test_follow_up(question, comparison, term):
    data = send(payload(labels=[food(), food("B")], task="follow_up", question=question,
                        mode="personal", profiles=[profile("milk")]))
    assert bool(data["comparison"]) == comparison
    assert bool(data["profile_reports"]) != term
    assert all(p["ingredient_notes"] and bool(p["nutrition_values"]) != term for p in data["product_reports"])


def test_r06_current_regions_and_custom_cross_contact():
    label = product(field("米…"))
    label["sections"]["ingredients"] = "partial"
    data = send(payload(mode="personal", profiles=[profile("milk")], labels=[label]))
    assert data["profile_reports"][0]["screening"][0]["status"] == "unknown"
    assert {(q["section"], q["product_id"]) for q in data["clarifications"]} == {
        ("ingredients", "A"), ("nutrition", "A"), ("declarations", "A")}
    data = send(payload(task="follow_up", question="交叉接触？", labels=[product(field("米"))],
                        mode="personal", profiles=[profile(custom=["合成关注词"])]))
    assert data["profile_reports"][0]["screening"][0]["status"] == "unknown"
    assert "合成关注词" not in str(data["trace"])
    assert send(payload(labels=[product()]))["status"] == "needs_input"


@pytest.mark.parametrize("args", [
    "{", '{"product_id":"A","query":null,"query":"x"}', '{"product_id":"A","query":NaN}',
    '{"product_id":"A","query":Infinity}', [], {}, dict(product_id="C", query=None),
    dict(product_id="A", query=""), dict(product_id="A", query="  "),
    dict(product_id="A", query=None, context="SYNTHETIC_PRIVATE"),
])
def test_bad_args_correlated_safe_error_and_real_supplement(args):
    model = Synthetic(batch(call(args=args)))
    result = send(payload(), model)
    tool = model.sent[1][0][3]
    assert tool["tool_call_id"] == "call_1" and json.loads(tool["content"]) == {"error": "invalid_arguments"}
    assert [(e["origin"], e["status"]) for e in result["trace"] if e["name"] == LOOKUP] == [
        ("model", "error"), ("program", "ok")]
    assert "SYNTHETIC_PRIVATE" not in str(result)


@pytest.mark.parametrize("bad", [call("vision"), call(identifier=""), call(identifier=None),
                                 call(identifier="bad id"), call(), call(identifier="x"*129)])
def test_invalid_envelope_stops_entire_batch(monkeypatch, bad):
    executed = []
    monkeypatch.setattr(RequestContext, "invoke", lambda *a: executed.append(a))
    model = Synthetic(batch(call(), bad))
    assert send(payload(), model, 502)["code"] == "provider_unavailable"
    assert not executed and len(model.sent) == 1


def test_task_scope_and_second_round_id():
    model = Synthetic(batch(call(COMPARE, dict(product_a_id="B", product_b_id="A", profile_id=None)),
                            call(SCREEN, dict(product_id="A", profile_id="outside"), "two")))
    data = send(payload(task="follow_up", question="钠多少，配料有哪些？", labels=[food(), food("B")]), model)
    assert data["comparison"] is None
    assert [e["name"] for e in data["trace"] if e["status"] == "error"] == [COMPARE, SCREEN]
    model = Synthetic(batch(call()), batch(call()))
    result = send(payload(task="follow_up", question="钠多少，配料有哪些？"), model)
    assert [bool(t) for _, t, _ in model.sent] == [True, True, False]
    assert any(e["name"] == "invalid_tool_call" for e in result["trace"])
    assert sum(m["role"] == "tool" for m in model.sent[-1][0]) == 1


def test_failed_check_not_covered(monkeypatch):
    def fail(*args):
        raise RuntimeError("SYNTHETIC_PRIVATE")
    monkeypatch.setattr(RequestContext, "normalize_nutrition", fail)
    model = Synthetic()
    data = send(payload(), model)
    assert data["status"] == "partial" and data["product_reports"][0]["ingredient_notes"]
    assert not data["product_reports"][0]["nutrition_values"]
    assert data["trace"][-1]["detail"] == "missing_checks=1"
    assert all(tools for _, tools, _ in model.sent)
    assert "tool_failed" in str(model.sent[-1][0]) and "SYNTHETIC_PRIVATE" not in str(data)
    assert any(e["name"] == NUTRITION and e["status"] == "error" for e in data["trace"])


def test_never_publish_unverified_text():
    fake = dict(claims=[dict(text="完全安全", evidence=[dict(product_id="A", field_ids=["f0"],
                                                           rule_ids=["fake"])])], clarifications=[])
    model = Synthetic(ModelReply(DRAFT), ModelReply(json.dumps(fake)))
    data = send(payload(), model)
    assert data["claims"] == [] and "完全安全" not in str(data)
    assert data["notice"].startswith("本工具仅依据") and data["status"] == "partial"


def test_limits_and_reuse():
    calls = [call(identifier=f"x{i}") for i in range(17)]
    send(payload(), Synthetic(batch(*calls)), 502)
    follow = payload(task="follow_up", question="钠多少，配料有哪些？")
    model = Synthetic(batch(*calls[:15]), batch(calls[15]))
    data = send(follow, model)
    assert len(model.sent) == 3 and model.sent[-1][1] is None
    assert sum(e["kind"] == "reuse" and e["name"] == LOOKUP for e in data["trace"]) == 15
    over = Synthetic(batch(*calls[:15]), batch(*calls[15:]))
    data = send(follow, over)
    assert any(e["name"] == "tool_budget" for e in data["trace"])
    assert sum(m["role"] == "tool" for m in over.sent[-1][0]) == 15
    extra = Synthetic(batch(calls[0]), batch(calls[1]), batch(calls[2]))
    data = send(follow, extra)
    assert [bool(t) for _, t, _ in extra.sent] == [True, True, False, False]
    assert sum(m["role"] == "tool" for m in extra.sent[-1][0]) == 2
    assert data["status"] == "partial"
    model = Synthetic(batch(*calls[:16]))
    send(payload(), model)
    assert len(model.sent) == 2 and model.sent[-1][1] is None


def test_rejected_follow_up_batch_is_not_replayed():
    invalid = ModelReply("DO_NOT_USE", tool_calls=(
        call(identifier="unused"), call("synthetic_unknown", identifier="bad")))
    model = Synthetic(batch(call()), invalid, ModelReply(DRAFT))
    result = send(payload(task="follow_up", question="钠多少，配料有哪些？"), model)
    assert [bool(t) for _, t, _ in model.sent] == [True, True, False]
    assert model.sent[1][0] == model.sent[2][0]
    assert "DO_NOT_USE" not in str(result) and "synthetic_unknown" not in str(result)
    assert [e["name"] for e in result["trace"] if e["kind"] == "tool"] == [LOOKUP, NUTRITION]
    assert any(e["name"] == "invalid_tool_call" for e in result["trace"])


def test_missing_check_waits_for_real_tool_success(monkeypatch):
    original = RequestContext.invoke
    failed = False

    def once(self, name, args):
        nonlocal failed
        if name == NUTRITION and not failed:
            failed = True
            raise ValueError("synthetic")
        return original(self, name, args)

    monkeypatch.setattr(RequestContext, "invoke", once)
    model = Synthetic(batch(call()), batch(call(NUTRITION, {"product_id": "A"}, "retry")))
    data = send(payload(), model)
    assert [bool(t) for _, t, _ in model.sent] == [True, True, False]
    assert [e["status"] for e in data["trace"] if e["name"] == NUTRITION] == ["error", "ok"]
    assert model.sent[-1][0][-2]["tool_call_id"] == "retry"
    assert data["product_reports"][0]["nutrition_values"]


def test_complete_native_checks_skip_second_selection():
    model = Synthetic(batch(call(), call(NUTRITION, {"product_id": "A"}, "n"),
                            call(SCREEN, {"product_id": "A", "profile_id": "p"}, "s")))
    data = send(payload(mode="personal", profiles=[profile("milk")]), model)
    assert [bool(t) for _, t, _ in model.sent] == [True, False]
    assert [m["tool_call_id"] for m in model.sent[1][0] if m["role"] == "tool"] == ["call_1", "n", "s"]
    assert all(e["origin"] == "model" for e in data["trace"] if e["kind"] == "tool")


@pytest.mark.parametrize("failure", ["none", "illegal_once", "illegal_twice"])
def test_synthetic_e109_generator_boundary(failure):
    label = product(field("植脂末"), field("白砂糖"), decl("本产品原材料中含有：小麦、大豆、乳成分。"),
                    num("sugar", 3.1, "g", "per_serving", 76),
                    num("sodium", 1322, "mg", "per_serving", 76),
                    issues=[dict(section="ingredients", code="unclear", message="合成遮挡", source_ids=["s"])])
    label["sections"]["ingredients"] = "partial"
    person = profile("milk", custom=["白砂糖"], nutrients=["sugar"], pid="demo_1")
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            assert body["tool_choice"] == "auto"
            wire = sse(dict(tool_calls=[dict(index=0, **call())]), finish="tool_calls")
        else:
            assert "tools" not in body and "tool_choice" not in body
            assert body["response_format"] == {"type": "json_object"}
            assert "synthetic_unknown" not in str(body)
            context = json.loads(body["messages"][-1]["content"])
            if len(requests) == 2:
                assistant, tool = body["messages"][2:4]
                assert assistant["tool_calls"] == [call()]
                assert tool["tool_call_id"] == "call_1" and len(json.loads(tool["content"])) == 3
                assert [r["name"] for r in context["program_results"]] == [NUTRITION, SCREEN]
            else:
                assert context["errors"] == ["invalid_tool_call"] and "allowed" not in context
                context = json.loads(body["messages"][4]["content"])
            if failure == "illegal_twice" or (failure == "illegal_once" and len(requests) == 2):
                wire = sse(dict(tool_calls=[dict(index=0, **call("synthetic_unknown"))]), finish="tool_calls")
            else:
                wire = sse(dict(content=json.dumps(dict(claims=context["allowed"]["claims"], clarifications=[]))))
        return httpx2.Response(200, content=wire)

    result = send(payload(mode="personal", labels=[label], profiles=[person]), sdk(handler))
    assert result["status"] == "partial"
    milk = result["profile_reports"][0]["screening"][0]
    assert milk["status"] == "detected" and milk["field_ids"] == ["f2"]
    assert "A_MILK" in milk["rule_ids"] and "信息不完备" in milk["explanation"]
    rows = result["product_reports"][0]["nutrition_values"]
    assert [(r["unit"], r["basis"]) for r in rows] == [("g", "per_100g"), ("mg", "per_100g")]
    assert [r["value"] for r in rows] == pytest.approx([3.1 * 100 / 76, 1322 * 100 / 76])
    trace = result["trace"]
    assert [e["name"] for e in trace if e["kind"] == "model"] == (
        ["select_tools", "generate"] + ([] if failure == "none" else ["correct"]))
    assert len(requests) == (2 if failure == "none" else 3)
    assert [e["name"] for e in trace if e["kind"] == "tool"] == [LOOKUP, NUTRITION, SCREEN]
    if failure == "illegal_twice":
        assert not result["claims"] and trace[-1]["name"] == "verified_only"
        assert not any(e["kind"] == "verify" for e in trace)
    else:
        assert result["claims"] and trace[-1]["status"] == "ok"
        assert trace[-1]["name"] == ("verify" if failure == "none" else "reverify")


@pytest.mark.parametrize("delta", [{}, {"function_call": {"name": "synthetic_unknown", "arguments": "{}"}}])
def test_generator_illegal_envelope_gets_one_correction(delta):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx2.Response(200, content=sse(dict(content=DRAFT)))
        return httpx2.Response(200, content=sse(delta, finish="tool_calls"))

    result = send(payload(), sdk(handler))
    assert len(requests) == 3 and result["status"] == "partial"
    assert "synthetic_unknown" not in str(requests[-1])
    assert json.loads(requests[-1]["messages"][-1]["content"])["errors"] == ["invalid_tool_call"]
    assert result["trace"][-1]["name"] == "verified_only"


@pytest.mark.parametrize("status", [401, 402, 429, 503, 504])
@pytest.mark.parametrize("at", [2, 3])
def test_provider_failure_never_becomes_verified_only(status, at):
    requests = []

    def handler(request):
        requests.append(True)
        if len(requests) == at:
            return httpx2.Response(status, json={"error": {"message": "SYNTHETIC_PRIVATE"}})
        return httpx2.Response(200, content=sse(dict(content="{}")))

    data = send(payload(), sdk(handler), status if status in (429, 504) else 502)
    assert len(requests) == at and "SYNTHETIC_PRIVATE" not in str(data)


@pytest.mark.parametrize("expired", [True, False])
def test_generator_request_budget_vs_http_deadline(monkeypatch, expired):
    request = Budget.request

    async def deplete(self, *args, **kwargs):
        if not kwargs.get("allow_tools"):
            self.attempts = 3
            if expired:
                self.deadline = monotonic() - 1
        return await request(self, *args, **kwargs)

    monkeypatch.setattr(Budget, "request", deplete)
    model = Synthetic(batch(call()))
    result = send(payload(), model, 504 if expired else 200)
    assert len(model.sent) == 1
    if expired:
        assert result["code"] == "timeout"
    else:
        assert result["status"] == "partial" and result["product_reports"][0]["nutrition_values"]
        assert [e["name"] for e in result["trace"] if e["kind"] == "fallback"] == ["api_budget", "verified_only"]
        assert not any(e["kind"] == "verify" for e in result["trace"])


def test_correction_reserved_and_shared_deadline():
    async def exercise():
        model = Synthetic()
        state = SimpleNamespace(model_gate=asyncio.Semaphore(1), settings=Settings(), model_client=model)
        budget = Budget(monotonic()+5, [])
        for _ in range(3):
            await budget.request(state, [])
        with pytest.raises(ModelFailure):
            await budget.request(state, [])
        await budget.request(state, [], correction=True)
        with pytest.raises(ModelFailure):
            await budget.request(state, [], correction=True)
        assert len(model.sent) == 4 and all(0 < t <= 5 for _, _, t in model.sent)
    asyncio.run(exercise())


def test_partial_family_preserves_independent_comparison(monkeypatch):
    invoke = RequestContext.invoke

    def fail_once(self, name, args):
        if name == SCREEN and args == dict(product_id="A", profile_id="p1"):
            raise RuntimeError("synthetic")
        return invoke(self, name, args)

    monkeypatch.setattr(RequestContext, "invoke", fail_once)
    people = [profile("milk", pid=f"p{i}") for i in range(5)]
    data = send(payload(task="compare", labels=[food(), food("B", 55)], mode="family", profiles=people))
    assert data["status"] == "partial" and len(data["profile_reports"]) == 9
    assert data["comparison"]["differences"][0]["delta_b_minus_a"] == 35
    assert data["comparison"]["member_summaries"] == []
    assert data["trace"][-1]["detail"] == "missing_checks=1"


def test_model_screening_and_order_cannot_override_request():
    wrong = call(COMPARE, dict(product_a_id="B", product_b_id="A", profile_id="p"))
    screen = call(SCREEN, dict(product_id="A", profile_id="p"), "screen")
    model = Synthetic(batch(wrong, screen))
    data = send(payload(task="compare", labels=[food(), food("B", 10)], mode="personal",
                        profiles=[profile("milk")]), model)
    assert data["comparison"]["differences"][0]["delta_b_minus_a"] == -10
    assert [(e["origin"], e["status"]) for e in data["trace"] if e["name"] == COMPARE] == [
        ("model", "error"), ("program", "ok")]
    assert [e["origin"] for e in data["trace"] if e["name"] == SCREEN] == ["model", "program"]


def test_missing_requested_nutrient_only_on_current_product():
    b = product(field("米"), decl(), num("sugar", 1), pid="B")
    data = send(payload(task="follow_up", question="糖有什么差异？", labels=[food(), b]))
    q, = data["clarifications"]
    assert q["product_id"] == "A" and q["section"] == "nutrition" and "糖" in q["question"]
    assert all(row["delta_b_minus_a"] is None for row in data["comparison"]["differences"])


def test_no_spurious_comparison_or_clarification_for_definition():
    b = product(field("米"), pid="B")
    model = Synthetic(batch(call(args=dict(product_id="A", query="乳清粉"))))
    result = send(payload(task="follow_up", question="解释乳清粉", labels=[food(), b]), model)
    assert not result["clarifications"] and result["comparison"] is None
    assert [e["name"] for e in result["trace"] if e["kind"] == "tool"] == [LOOKUP, LOOKUP]


def test_malformed_draft_withholds_and_reports():
    model = Synthetic(ModelReply(DRAFT), ModelReply('{"claims":[],"claims":[],"clarifications":[]}'))
    data = send(payload(), model)
    assert data["claims"] == []
    assert any(e["name"] == "invalid_draft" and e["status"] == "error" for e in data["trace"])


def test_reported_zero_cost_and_truncation_metadata():
    def handler(request):
        return httpx2.Response(200, content=sse(dict(content="{}"), finish="length",
                                               usage=dict(cost=0, currency="USD", completion_tokens=0)))
    with pytest.raises(ModelFailure) as caught:
        asyncio.run(sdk(handler).text([], None, 1))
    failure = caught.value
    assert failure.model == "actual_synthetic"
    assert failure.usage.cost_kind == "reported" and failure.usage.cost == 0
    assert failure.usage.currency == "USD" and failure.usage.input_tokens is None


def test_duplicate_sse_keys_before_sdk_decoding():
    stream = sse(dict(tool_calls=[dict(index=0, **call())]), finish="tool_calls")
    stream = stream.replace(b'"id": "call_1"', b'"id": "other", "id": "call_1"')
    send(payload(), sdk(lambda request: httpx2.Response(200, content=stream)), 502)


def test_history_rounds_and_follow_up_noncomparison():
    history = [dict(role=role, content="合成") for role in ["user"]*3 + ["assistant"]*3]
    send(payload(messages=history), status=422)
    result = send(payload(task="follow_up", labels=[food(), food("B")], question="更正后A钠含量多少？"))
    assert result["comparison"] is None and result["product_reports"][0]["nutrition_values"]


def sse(*deltas, finish="stop", done=True, usage=None):
    def event(choices, **kwargs):
        value = dict(id="synthetic", model="actual_synthetic", object="chat.completion.chunk",
                     created=1, choices=choices, **kwargs)
        return "data: " + json.dumps(value) + "\n\n"
    stream = "".join(event([dict(index=0, delta=d, finish_reason=None)]) for d in deltas)
    if finish:
        stream += event([dict(index=0, delta={}, finish_reason=finish)])
    if usage is not None:
        stream += event([], usage=usage)
    if done:
        stream += "data: [DONE]\n\n"
    return stream.encode()


def sdk(handler):
    settings = Settings(model_base_url="https://synthetic.invalid/v1",
                        model_api_key=SecretStr("SYNTHETIC_TEST_KEY"), text_model="synthetic_text")
    return ModelClient(settings, lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))


def test_native_split_parallel_and_second_round():
    requests = []
    first = dict(index=0, id="call_", type="function",
                 function=dict(name="lookup_", arguments='{"product_id":"A",'))
    second = dict(index=1, **call(NUTRITION, dict(product_id="A"), "call_2"))
    tail = dict(index=0, id="1", function=dict(name="ingredients", arguments='"query":null}'))
    responses = iter([
        sse(dict(role="assistant", tool_calls=[first, second]), dict(tool_calls=[tail]),
            finish="tool_calls", usage=dict(prompt_tokens=0, completion_tokens=9, total_tokens=9)),
        sse(dict(tool_calls=[dict(index=0, **call(identifier="third"))]), finish="tool_calls"),
        sse(dict(content=DRAFT), usage=dict(prompt_tokens=3)),
    ])

    async def handler(request):
        requests.append(json.loads(request.content))
        # Span multiple 15.625 ms monotonic clock ticks on Windows Python 3.11.
        await asyncio.sleep(.05)
        return httpx2.Response(200, content=next(responses))

    data = send(payload(task="follow_up", question="钠多少，配料有哪些？"), sdk(handler))
    assert len(requests) == 3
    assert all(r["model"] == "synthetic_text" and r["stream"] and not r["enable_thinking"] for r in requests)
    tools = {t["function"]["name"]: t["function"]["parameters"] for t in requests[0]["tools"]}
    assert tools.keys() == {LOOKUP, NUTRITION, SCREEN, COMPARE}
    for params in tools.values():
        assert set(params["properties"]) == set(params["required"]) and not params["additionalProperties"]
        assert "$ref" not in str(params)
    assert Draft202012Validator(tools[LOOKUP]).is_valid(dict(product_id="A", query=None))
    assert not Draft202012Validator(tools[LOOKUP]).is_valid(dict(product_id="A"))
    assistant, a, b, generation = requests[1]["messages"][2:]
    assert generation["role"] == "user" and json.loads(generation["content"])["allowed"]["claims"]
    assert assistant["role"] == "assistant"
    assert assistant["tool_calls"][0]["function"]["name"] == LOOKUP
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == dict(product_id="A", query=None)
    assert a["role"] == b["role"] == "tool"
    assert [a["tool_call_id"], b["tool_call_id"]] == [c["id"] for c in assistant["tool_calls"]]
    assert "乳清粉" in a["content"] and json.loads(b["content"])[0]["value"] == 20
    final = requests[-1]
    assert "tools" not in final and final["response_format"] == {"type": "json_object"}
    assert final["messages"][-2]["tool_call_id"] == "third"
    events = [e for e in data["trace"] if e["kind"] == "model"]
    assert [e["model"] for e in events] == ["actual_synthetic"]*3
    assert all(e["duration_ms"] >= 1 for e in events)
    assert events[0]["usage"] == dict(input_tokens=0, output_tokens=9, cost=None, currency=None,
                                      cost_kind="unavailable")
    assert events[1]["usage"] is None and events[2]["usage"]["output_tokens"] is None
    assert not any(e["usage"] for e in data["trace"] if e["kind"] != "model")


class Interrupted(httpx2.AsyncByteStream):
    async def __aiter__(self):
        yield sse(dict(tool_calls=[dict(index=0, **call())]), finish="tool_calls", done=False)
        raise httpx2.ReadError("SYNTHETIC_PRIVATE")


@pytest.mark.parametrize("reason,done", [("length", True), ("stop", True), (None, True),
                                          ("tool_calls", False), ("interrupted", False), ("503", False)])
def test_wire_failure_no_execution_or_retry(reason, done, monkeypatch):
    attempts, executed = [], []
    monkeypatch.setattr(RequestContext, "invoke", lambda *a: executed.append(a))

    def handler(request):
        attempts.append(True)
        if reason == "503":
            return httpx2.Response(503, json={"error": {"message": "SYNTHETIC_PRIVATE"}})
        if reason == "interrupted":
            return httpx2.Response(200, stream=Interrupted())
        return httpx2.Response(200, content=sse(dict(tool_calls=[dict(index=0, **call())]),
                                               finish=reason, done=done))
    data = send(payload(), sdk(handler), 502)
    assert len(attempts) == 1 and not executed
    assert "SYNTHETIC_PRIVATE" not in str(data) and "trace" not in data


@pytest.mark.parametrize("queue", [True, False])
def test_queue_and_sdk_timeout_trace(queue, monkeypatch):
    import app.agent as agent

    attempts, events = [], []
    original = agent.record

    def observe(trace, *args, **kwargs):
        original(trace, *args, **kwargs)
        events[:] = trace

    async def handler(request):
        attempts.append(True)
        await asyncio.sleep(1)
        return httpx2.Response(200, content=sse(dict(content=DRAFT)))

    monkeypatch.setattr(agent, "record", observe)
    # Allow a cold SDK to enter the mock transport before the call deadline.
    # The queued case must still expire before dispatch, and the 1s fake reply must time out.
    app = create_app(Settings(request_deadline_seconds=.2 if queue else .8, model_timeout_seconds=.35),
                     model_client=sdk(handler))
    if queue:
        app.state.model_gate = asyncio.Semaphore(0)
    with TestClient(app) as client:
        response = client.post(URL, json=payload())
    assert response.status_code == 504 and Error.model_validate(response.json()).code == "timeout"
    assert len(attempts) == (0 if queue else 1)
    assert events[-1].name in {"timeout", "model_timeout"}
    assert sum(e.kind == "model" and e.status == "error" for e in events) == len(attempts)


def test_no_config_and_invalid_json():
    with TestClient(create_app(Settings())) as client:
        assert client.post(URL, json=payload()).status_code == 503
        for body in [b'{"x":1,"x":2}', b'{"x":NaN}', b'{']:
            assert client.post(URL, content=body, headers={"content-type": "application/json"}).status_code == 422
