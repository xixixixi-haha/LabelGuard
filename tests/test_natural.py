"""Offline metamorphic checks. Inputs are independent of the generated options."""
import json

import pytest

from app.contracts import Label
from app.nutrition import energy_split, exact
from test_agent import Synthetic, payload, send
from test_tools import KB, ctx, decl, field, num, product
from test_verifier import claim, draft, trace


def rows():
    return [num("energy",1736,"kJ",nrv_percent=21),num("carbohydrate",84.1),
            num("fat",5.3),num("protein",6.5),num("sugar",37.9),
            num("saturated_fat",1.7),num("sodium",600,"mg")]


def split(items):
    context=ctx(product(*items))
    return energy_split(Label.model_validate(product(*items)),context.normalize_nutrition("A"),KB)


def run(*claims, q="我想减肥，这个热量高吗，能吃吗？", labels=None, repair=None):
    model=Synthetic(draft(),draft(*claims),repair or draft())
    r=send(payload(task="follow_up",question=q,labels=labels or [product(*rows())]),model)
    return r,model


def energy(text):
    return claim(text,fields=["f0"],rules=["LG_NORMALIZE","LG_READ_ENERGY","N_NRV_ENERGY"])


@pytest.mark.parametrize("text",[
    "**热量参考**\n每100克能量为 **1736千焦**（约415千卡），占NRV的21%。",
    "按每100g计算，热量约为415大卡。",
    "能量每100克有1736kJ。",
    "热量约为415千卡（每100克）。",
    "这款食品每100克提供1736千焦，相当于约415千卡。",
])
def test_word_order(text):
    r,m=run(energy(text),q="这个热量多少？")
    assert r["claims"]==[energy(text)] and len(m.sent)==2
    assert "能量表示" not in json.loads(m.sent[1][0][-1]["content"])["allowed"]["claims"][0]["text"]


def structure(text):
    return claim(text,fields=["f0","f1","f2","f3","f4","f5"],
                 rules=["LG_NORMALIZE","LG_ENERGY_SPLIT","LG_READ_SATURATED"])


def test_relationships():
    parts=split(rows())
    assert parts.parts==dict(carbohydrate=exact("1429.7"),fat=exact("196.1"),protein=exact("110.5"))
    assert parts.percent("carbohydrate")==82 and parts.main=="carbohydrate"
    a=structure("**供能结构**\n热量主要来自碳水化合物，约占三项估算总量的82%。\n每100克碳水84.1克，其中糖37.9克。糖属于碳水化合物。脂肪5.3克，其中饱和脂肪1.7克。饱和脂肪属于脂肪。蛋白质6.5克。")
    b=energy("减脂时可以先看实际吃的份量。你打算吃多少克？")
    r,m=run(a,b)
    assert r["claims"]==[a,b] and len(m.sent)==2


@pytest.mark.parametrize("items",[
    rows()[:3],rows()+[field("麦芽糖醇")],rows()+[num("fiber",1)],
    [num("energy",1200,"kJ")]+rows()[1:],
    rows()[:4]+[num("sugar",92)],rows()[:5]+[num("saturated_fat",10)],
    rows()[:3]+[num("protein",6.5,basis="per_100ml")]])
def test_no_estimate(items):
    assert split(items) is None


@pytest.mark.parametrize("text",[
    "每100克糖600毫克。","每100克糖84.1克。","每100克糖5.3克。","每份蛋白质6.5克。",
    "每100毫升脂肪5.3克。","每100克糖37.9毫克。","每100克碳水提供1431千焦。",
    "热量主要来自脂肪。","糖是主要供能来源。","碳水占三项估算总量的83%。",
    "每100克能量1736千焦，能治病。","每100克能量1736千焦，绝对适合减肥。",
    "每100克能量1736千焦，属于高热量。","每100克能量1736千焦，建议每天只吃10克。",
    "每100克能量1736千焦，每份。"])
def test_swaps(text):
    c=structure(text)
    c["evidence"][0]["field_ids"].append("f6")
    r,m=run(c)
    assert not r["claims"] and len(m.sent)==3


@pytest.mark.parametrize("bad",[energy("每100克热量1736千卡。"),{"text":"缺少证据"}])
def test_keep_verified(bad):
    a=energy("每100克热量为1736千焦。")
    b=energy("控制体重时可以先看实际吃的份量。")
    r,m=run(a,bad,repair=draft(b))
    assert r["claims"]==[a,b] and trace(r,"verify")==[("verify","error"),("reverify","ok")]
    context=json.loads(m.sent[-1][0][-1]["content"])
    assert context["issues"][0]["claim"]==2 and "allowed" not in context
    r,m=run(a,bad,repair=draft(bad))
    assert r["claims"]==[a] and len(m.sent)==3 and r["status"]=="partial"


def test_portions():
    a=energy("如果吃30克，能量约521千焦（约124千卡）。")
    assert run(a,q="吃30克呢？")[0]["claims"]==[a]
    for q in ["净含量30克","吃50克呢","吃30克到40克","吃30毫升呢"]:
        assert not run(a,q=q)[0]["claims"]
    labels=[product(num("energy",1527,"kJ","per_serving",76,nrv_percent=18))]
    a=energy("每份（76克）热量1527千焦，约365千卡。每100克约2009千焦。")
    assert run(a,labels=labels)[0]["claims"]==[a]
    for t in ["每份75克能量1527千焦","每100克能量1527千焦","每100克能量2009千焦，NRV为18%"]:
        assert not run(energy(t),labels=labels)[0]["claims"]


def test_compare():
    labels=[product(num("energy",1800,"kJ")),product(num("energy",800,"kJ","per_serving",50),pid="B")]
    for text,ok in [("每100克能量，B比A低200千焦。",True),("每100克热量，A比B低200千焦。",False),
                    ("每100克热量，B-A为-200千焦。",True),("每100克热量，B-A为+200千焦。",False),
                    ("每100克能量，A为1600千焦，B为1800千焦。",False)]:
        c=dict(text=text,evidence=[claim(pid=p,fields=["f0"],rules=["LG_NORMALIZE","LG_COMPARE"])["evidence"][0] for p in "AB"])
        r,_=run(c,labels=labels,q="这两个哪个更适合控制热量？")
        assert bool(r["claims"])==ok


@pytest.mark.parametrize("name,text,ok",[
    ("谷氨酸钠","谷氨酸钠通常用来提鲜。",True),
    ("谷氨酸钠","谷氨酸钠是谷氨酸的钠盐，一般用于增味。",True),
    ("谷氨酸钠","厂家用谷氨酸钠减肥。",False),
    ("棕榈油","棕榈油可用于油炸面饼。",True),
    ("棕榈油","厂家一定用棕榈油炸制。",False)])
def test_uses(name,text,ok):
    labels=[product(field(name))]
    q=name+"有什么作用？"
    _,m=run(labels=labels,q=q)
    c=json.loads(m.sent[1][0][-1]["content"])["allowed"]["claims"][0]
    c["text"]=text
    assert bool(run(c,labels=labels,q=q)[0]["claims"])==ok


def test_no_lactose_inference():
    for kind in ("contains","may_contain"):
        labels=[product(decl("含乳成分" if kind=="contains" else "可能含有乳成分",kind))]
        c=claim("确定含有乳糖。",fields=["f0"],rules=["LG_READ_LACTOSE"])
        assert not run(c,q="乳成分能推算乳糖吗？",labels=labels)[0]["claims"]


@pytest.mark.parametrize("kind,prefix", [("contains","含有"),("may_contain","可能含有")])
def test_declaration_polarity(kind,prefix):
    labels=[product(decl(prefix+"牛奶",kind))]
    q="这款含牛奶吗"
    _,m=run(q=q,labels=labels)
    c=json.loads(m.sent[1][0][-1]["content"])["allowed"]["claims"][0]
    for verb in ("含有","可能含有","肯定没有","未检出"):
        c["text"]="标签标示"+verb+"牛奶。"
        assert bool(run(c,q=q,labels=labels)[0]["claims"])==(verb==prefix)


def test_mixed_basis_nesting_and_ambiguity():
    items=rows()
    items[1]=num("carbohydrate",42.05,"g","per_serving",50)
    assert split(items).parts["carbohydrate"]==exact("1429.7")
    assert split([num("energy",340,"kJ"),num("carbohydrate",10),num("fat",0),num("protein",10)]).main is None
    for text in ("每100克脂肪5.3克，其中糖37.9克。","每100克碳水84.1克，其中饱和脂肪1.7克。"):
        assert not run(structure(text))[0]["claims"]


def test_edited_fact_and_outdated_value():
    label=product(num("energy",1736,"kJ",nrv_percent=21))
    label["revision"]=2
    label["fields"][0].update(origin="user_edit",original_text="energy 1800 kJ")
    for t,ok in [("按用户更正，每100克热量1736千焦",True),("按用户更正，每100克热量1800千焦",False),
                 ("每100克热量1736千焦",False)]:
        assert bool(run(energy(t),labels=[label])[0]["claims"])==ok


def test_plain_readings():
    for q,f,text in [
        ("无蔗糖为什么还有糖？",num("sugar",2),"无蔗糖不代表无糖，食品还可能含有其他糖。"),
        ("乳成分和乳糖不耐受有何区别？",decl("含乳成分"),"乳糖不耐受和消化乳糖有关，牛奶蛋白过敏涉及免疫反应。单凭乳成分标示无法判断乳糖含量。")]:
        labels=[product(f)]
        _,m=run(q=q,labels=labels)
        c=json.loads(m.sent[1][0][-1]["content"])["allowed"]["claims"][0]
        c["text"]=text
        assert run(c,q=q,labels=labels)[0]["claims"]==[c]


def test_one_malformed_question_does_not_erase_verified_text():
    a=energy("每100克能量为1736千焦。")
    m=Synthetic(draft(),draft(a,questions=[{"bad":42}]),draft())
    r=send(payload(task="follow_up",question="能量多少",labels=[product(*rows())]),m)
    assert r["claims"]==[a] and r["status"]=="partial"
    assert json.loads(m.sent[-1][0][-1]["content"])["issues"]==[{"clarification":1,"category":"invalid_draft"}]


@pytest.mark.parametrize("text",["每100克能量415千卡。","每100克能量约413千卡。","每100克能量1736千焦，NRV占65%。",
                                 "每100克，吃30克，能量约521千焦。","每100克能量1736千焦，占个人每日预算21%。"])
def test_no_unsafe_rounding_or_scope(text):
    assert not run(energy(text),q="吃30克能量多少？")[0]["claims"]


def test_contribution_and_correction_budget():
    a=structure("每100克，碳水化合物约提供1430千焦。")
    b=structure("每100克，碳水化合物提供约1430千焦。")
    for c in (a,b):
        r,m=run(c)
        assert r["claims"]==[c] and len(m.sent)==2
    assert not run(structure("每100克，糖提供约1430千焦。"))[0]["claims"]


def test_cross_product_misattribution():
    labels=[product(num("energy",1800,"kJ")),product(num("energy",800,"kJ"),pid="B")]
    for side, amount, ok in [("A",1800,True),("A",800,False),("B",1800,False)]:
        c=claim(f"{side}款每100克能量为{amount}千焦。",fields=["f0"])
        r,_=run(c,q="比较热量",labels=labels)
        assert bool(r["claims"])==ok


def test_unavailable_structure_cannot_be_claimed():
    a=structure("热量主要来自碳水。")
    assert not run(a,labels=[product(*rows(),field("木糖醇"))])[0]["claims"]
