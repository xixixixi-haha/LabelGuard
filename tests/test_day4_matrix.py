"""Day 4 offline matrix. All Labels and model responses are synthetic."""
import json

import pytest

from test_agent import Synthetic, payload, send
from test_natural import energy, rows
from test_tools import decl, field, issue, num, product
from test_verifier import draft, trace

MILK = "我对乳制品过敏，这款食品能吃吗？"
DIET = "我想减肥，这个热量高吗，能吃吗？"


class Pick(Synthetic):
    """Select from the actual candidate pool after program supplementation."""
    async def text(self, messages, tools, timeout):
        self.sent.append(messages)
        if len(self.sent) == 1:
            return draft()
        self.options = json.loads(messages[-1]["content"])["allowed"]
        return draft(*self.options["claims"][:8])


def ask(question, *labels):
    model = Pick()
    result = send(payload(task="follow_up", question=question, labels=list(labels)), model)
    assert trace(result, "verify") == [("verify", "ok")]
    assert model.options["label_versions"] == result["label_versions"] == [
        dict(product_id=p["product_id"], revision=p["revision"]) for p in labels]
    assert result["claims"] == model.options["claims"][:8]
    return result, " ".join(c["text"] for c in result["claims"])


@pytest.mark.parametrize("q,idx,word", [
    ("能量是多少？", 0, "1736 kJ"), ("碳水化合物有多少？", 1, "84.1 g"),
    ("脂肪多少？", 2, "5.3 g"), ("蛋白质呢？", 3, "6.5 g"), ("钠多少？", 6, "600 mg")
])
def test_nutrition(q, idx, word):
    r, text = ask(q, product(*rows()))
    assert word in text and not r["clarifications"]
    assert r["claims"][0]["evidence"][0]["field_ids"] == [f"f{idx}"]


@pytest.mark.parametrize("q,words", [
    (DIET, ["1736 kJ", "415 kcal", "21%", "糖", "37.9 g", "82%", "同类", "多少克"]),
    ("控制体重看什么？", ["实际吃", "碳水化合物"]),
    ("减脂时热量主要来自什么？", ["估算", "碳水化合物", "82%"]),
    ("吃50克呢？", ["868", "207"]), ("减肥能吃吗", ["全天", "不是个人热量预算"])
])
def test_diet(q, words):
    r, text = ask(q, product(*rows()))
    assert not r["clarifications"] and all(w in text for w in words), text
    assert "放心吃" not in text


@pytest.mark.parametrize("q,items,status,words,ids", [
    (MILK, [field("乳清粉"), decl("含有乳及乳制品")], "DETECTED", ["乳清粉","明确标注含有乳及乳制品"], [0,1]),
    ("我对 乳制品 过敏", [field("牛乳含量≥50%"), decl()], "DETECTED", ["列有牛乳"], [0]),
    (MILK, [field("水"), decl("可能含有牛奶","may_contain")], "POTENTIAL", ["可能含有牛奶","不能证明"], [1]),
    (MILK, [field("水"), decl("不含乳","other")], "UNKNOWN", ["否定声明","不能据此保证安全"], [1]),
    (MILK, [field("乳糖"), decl("可能含有牛奶","may_contain")], "DETECTED", ["不能据此确定乳蛋白","可能含有牛奶"], [0,1]),
    (MILK, [field("乳酸钠"), decl()], "NOT_DETECTED", ["暂未检出","不代表"], [0,1]),
    (MILK, [field("酪蛋白"), decl("不含乳","other")], "DETECTED", ["酪蛋白","相反"], [0,1]),
    ("我本人对牛奶过敏", [decl("含有乳成分")], "DETECTED", ["含有乳成分","信息不完备"], [0]),
])
def test_allergy(q, items, status, words, ids):
    label = product(*items)
    label["sections"]["nutrition"] = "missing"
    r, text = ask(q, label)
    assert all(w in text for w in words), text
    assert all(c["section"] != "nutrition" for c in r["clarifications"])
    assert ("normalize_nutrition","ok") not in trace(r, "tool")
    assert ("lookup_ingredients","ok") in trace(r, "tool")
    ref = r["claims"][0]["evidence"][0]
    assert ref["product_id"] == "A" and ref["field_ids"] == [f"f{i}" for i in ids]
    assert "LG_" + status in ref["rule_ids"]
    if "乳清粉" in text:
        assert {"KB_MILK_WHEY","A_MILK"} <= set(ref["rule_ids"])
    if status != "DETECTED" or "乳糖" in text:
        assert "建议避开" not in text


@pytest.mark.parametrize("term,word", [
    ("棕榈油","油炸"), ("谷氨酸钠","增味"), ("乳清粉","乳来源"),
    ("酪蛋白","乳来源"), ("合成未收录词","无法确认")
])
def test_ingredient(term, word):
    r, text = ask(term+"是什么？", product(field(term)))
    assert word in text and not r["clarifications"], text
    assert trace(r, "tool") == [("lookup_ingredients","ok")]


@pytest.mark.parametrize("q,item,rule", [
    ("脂肪是什么？", rows()[2], "FAT"), ("饱和脂肪是什么？", rows()[5], "SATURATED"),
    ("无蔗糖为什么还有糖？", rows()[4], "SUCROSE"),
    ("乳糖不耐受与乳成分有什么区别？", decl("含有乳成分"), "LACTOSE")
])
def test_knowledge(q, item, rule):
    r, text = ask(q, product(item))
    assert "LG_READ_"+rule in r["claims"][0]["evidence"][0]["rule_ids"]
    assert "建议避开" not in text
    assert not any(c["section"]=="nutrition" for c in r["clarifications"])


@pytest.mark.parametrize("second,delta", [
    (num("energy",800,"kJ"),-200), (num("energy",1200,"kJ"),200),
    (num("energy",1000,"kJ"),0), (num("energy",400,"kJ","per_serving",50),-200),
    (num("energy",800,"kJ","per_100ml"),None)
])
def test_compare(second, delta):
    r, text = ask("两款能量差多少？", product(num("energy",1000,"kJ")), product(second,pid="B"))
    assert not r["clarifications"]
    assert r["comparison"]["differences"][0]["delta_b_minus_a"] == delta
    assert [e["product_id"] for e in r["claims"][0]["evidence"]] == ["A","B"]
    assert ("无法比较" in text) == (delta is None)


@pytest.mark.parametrize("case", ["empty","missing","conflict","polarity","unit","number","owner","medical"])
def test_boundary(case):
    if case == "empty":
        assert send(payload(task="follow_up",question="？"),status=422)["code"] == "invalid_input"
    elif case in {"missing","conflict"}:
        problems = [issue("ingredients","conflict")] if case=="conflict" else []
        label = product(field("牛奶" if problems else "水"),issues=problems)
        r, text = ask(MILK,label)
        assert r["status"]=="partial" and "LG_UNKNOWN" in r["claims"][0]["evidence"][0]["rule_ids"]
        assert "建议避开" not in text and r["clarifications"]
    elif case == "polarity":
        old, _ = ask(MILK, product(field("水"),decl("含有乳")))
        changed = product(field("水"),decl("可能含有乳","may_contain"))
        changed["revision"] = 2
        wrong = draft(*old["claims"])
        r = send(payload(task="follow_up",question=MILK,labels=[changed]),Synthetic(draft(),wrong,wrong))
        assert not r["claims"] and r["label_versions"][0]["revision"]==2
        assert trace(r,"verify")==[("verify","error"),("reverify","error")]
    else:
        good = energy("每100克热量为1736千焦。")
        bad = energy({"unit":"每100克热量为1736千卡。","number":"每100克热量为1737千焦。",
                      "owner":"每100克热量为1736千焦。","medical":"每100克热量为1736千焦，可以停药。"}[case])
        if case=="owner":
            bad["evidence"][0]["product_id"]="B"
        r = send(payload(task="follow_up",question="热量多少？",labels=[product(*rows())]),
                 Synthetic(draft(),draft(good,bad),draft(bad)))
        assert r["claims"]==[good] and r["status"]=="partial"
        assert trace(r,"verify")==[("verify","error"),("reverify","error")]
