"""Deterministic Day 4 acceptance fixtures. No paid traffic."""
import json
import pytest
from app.agent import encode
from app.nutrition import display_number, exact
from test_agent import Synthetic, ModelReply, batch, call, payload, send
from test_tools import field, decl, num, product


class Select(Synthetic):
    async def text(self, messages, tools, timeout):
        self.sent.append((messages, tools))
        if len(self.sent) == 1:
            return batch(call("normalize_nutrition", {"product_id":"A"}))
        context = json.loads(messages[-1]["content"])
        return ModelReply(encode(dict(claims=context["allowed"]["claims"][:1], clarifications=[])))


def ask(question, *labels):
    model = Select()
    result = send(payload(task="follow_up", question=question, labels=list(labels)), model)
    assert [e["status"] for e in result["trace"] if e["kind"]=="verify"] == ["ok"]
    return result, model


def test_energy_question():
    label = product(num("energy",1527,"kJ","per_serving",76,nrv_percent=18),
                    num("other",None),num("fat",15))
    r, m = ask("我想减肥，这个热量高吗，能吃吗？",label)
    assert r["status"]=="complete" and not r["clarifications"]
    assert [bool(tools) for _,tools in m.sent] == [True,False]
    c, = r["claims"]
    assert all(t in c["text"] for t in ["76","1527","365 kcal","18%","约2009","吃多少","高低","NRV"])
    assert "脂肪" not in c["text"] and "210526" not in c["text"]
    assert c["evidence"][0]["field_ids"]==["f0"]
    assert {"LG_READ_ENERGY","LG_NORMALIZE","N_NRV_ENERGY"} <= set(c["evidence"][0]["rule_ids"])
    missing,_=ask("减脂看热量",product(num("fat",3)))
    assert missing["status"]=="partial" and "能量" in missing["clarifications"][0]["question"]


@pytest.mark.parametrize("q,f,rule,words",[
    ("为什么配料里会有棕榈油？",field("棕榈油"),"PALM",["油炸","无法确定","添加量"]),
    ("谷氨酸钠是什么，有什么作用？",field("谷氨酸钠"),"MSG",["谷氨酸的钠盐","增味","无法确定"]),
    ("无蔗糖为什么还有糖？",num("sugar",2),"SUCROSE",["不等于","果糖","2 g"]),
    ("乳糖不耐受与乳成分有什么区别？",decl("含乳成分"),"LACTOSE",["消化","免疫","无法确定乳糖含量"]),
    ("脂肪是什么？",num("fat",3),"FAT",["必需脂肪酸","能量"]),
    ("饱和脂肪是什么？",num("saturated_fat",2),"SATURATED",["脂肪的一部分","再加"]),
])
def test_explanations(q,f,rule,words):
    r,m=ask(q,product(f))
    c=r["claims"][0]
    assert all(w in c["text"] for w in words)
    assert "LG_READ_"+rule in c["evidence"][0]["rule_ids"]
    assert c["evidence"][0]["field_ids"]==["f0"]
    if rule == "LACTOSE":
        assert not any(q["section"]=="nutrition" for q in r["clarifications"])
    if rule in {"SUCROSE","LACTOSE"}:
        assert m.sent[1][1]
    negative,_=ask(q,product(decl("可能含有乳成分","may_contain"),field("不含棕榈油")))
    assert not any("LG_READ_"+rule in e["rule_ids"] for c in negative["claims"] for e in c["evidence"])


def test_comparison_scope():
    a=product(num("energy",1800,"kJ"))
    b=product(num("energy",800,"kJ","per_serving",50),pid="B")
    r,_=ask("两款食品按相同基准比较有什么差异？",a,b)
    c=r["claims"][0]
    assert all(t in c["text"] for t in ("1800","1600","-200","B 更低","每100 g"))
    assert [e["product_id"] for e in c["evidence"]]==["A","B"]
    b=product(num("energy",800,"kJ","per_100ml"),pid="B")
    r,_=ask("两款能量差多少？",a,b)
    assert "无法比较" in r["claims"][0]["text"]
    assert r["comparison"]["differences"][0]["delta_b_minus_a"] is None


def test_display_and_correct(capsys):
    assert display_number(.00004,"g")=="0.00004"
    assert display_number(.50001,"g",[exact(.5)])=="0.50001"
    assert display_number(19.736842105,"g")=="约19.7"
    m=Synthetic(batch(call()),ModelReply("bad"),ModelReply("bad"))
    r=send(payload(task="follow_up",question="钠多少？"),m)
    assert len(m.sent)==3 and not m.sent[-1][1]
    messages=m.sent[-1][0]
    contexts=[json.loads(msg["content"]) for msg in messages if msg["role"]=="user"]
    assert sum("allowed" in c for c in contexts)==1
    assert contexts[-1]["errors"]==["invalid_draft"]
    assert r["status"]=="partial" and not r["claims"]
    old=messages[:-1]+[dict(role="user",content=encode(dict(contexts[-1],allowed=contexts[-2]["allowed"])))]
    size=lambda x:len(encode(x).encode())
    assert size(messages)<size(old)
    with capsys.disabled():
        print("synthetic messages UTF-8 bytes, duplicate / deduplicated",size(old),size(messages))


def test_reject_unsafe_suffix_and_swapped_explanation():
    label = product(field("棕榈油"),field("谷氨酸钠"))
    class Wrong(Select):
        async def text(self, messages, tools, timeout):
            if not self.sent:
                return await super().text(messages, tools, timeout)
            self.sent.append((messages,tools))
            allowed = json.loads(messages[4]["content"])["allowed"]
            claim = allowed["claims"][0]
            if len(self.sent)==2:
                claim["evidence"][0]["field_ids"]=["f1"]
            else:
                claim["text"]+="可以放心吃。"
            return ModelReply(encode(dict(claims=[claim],clarifications=[])))
    m=Wrong()
    result=send(payload(task="follow_up",question="为什么添加棕榈油？",labels=[label]),m)
    assert not result["claims"] and result["status"]=="partial"
    assert [e["detail"].split(";")[0] for e in result["trace"] if e["kind"]=="verify"]==[
        "inapplicable_evidence","unsupported_statement"]


def test_unknown_term_does_not_request_photo():
    r,_=ask("合成配料是什么？",product(field("合成配料")))
    assert r["status"]=="partial" and not r["clarifications"]
    assert "无法确认" in r["claims"][0]["text"]


def test_no_photos_for_unsupported_unit():
    result,_ = ask("热量高吗",product(num("energy",100,"kcal")))
    assert result["status"]=="partial" and not result["clarifications"]
    assert "暂不支持" in result["claims"][0]["text"]


@pytest.mark.parametrize("code", ["missing", "unclear", "conflict"])
def test_back_panel_question(code):
    from test_tools import issue
    q="我想减肥，这个热量高吗，能吃吗？"
    label=product(num("energy",1527,"kJ","per_serving",76,nrv_percent=18),
                  issues=[issue("name",code,"Product name not visible on this label panel.")])
    label["sections"].update(ingredients="missing",declarations="missing")
    r,m=ask(q,label)
    if code=="conflict":
        assert "name" in {c["section"] for c in r["clarifications"]}
        assert not r["claims"] and r["status"]=="partial"
    else:
        assert not r["clarifications"] and r["status"]=="complete"
        assert "1527" in r["claims"][0]["text"] and "365 kcal" in r["claims"][0]["text"]
        assert len(m.sent)==2


@pytest.mark.parametrize("row",[num("protein",4),num("energy",None,"kJ"),
                                num("energy",1527,None),num("energy",1527,"kJ","unknown")])
def test_back_panel_missing_key_fact(row):
    from test_tools import issue
    label=product(row,issues=[issue("name","missing")])
    r,_=ask("我想减肥，这个热量高吗，能吃吗？",label)
    assert [c["section"] for c in r["clarifications"]]==["nutrition"]
    assert not any("kcal" in c["text"] for c in r["claims"])
