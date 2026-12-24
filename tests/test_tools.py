"""Synthetic inputs only. Rule checks for 03 §5.3, without model calls."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest
from pydantic import ValidationError

from app.contracts import CONTRACT_TYPES
from app.knowledge import KnowledgeLoadError, KnowledgeRepository, UnknownKnowledgeId
from app.label_validation import DomainError, validate_label
from app.tools import RequestContext, TOOL_ARGS


KB = KnowledgeRepository()
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas/contract.json").read_bytes())


def field(text, section="ingredients", **values):
    obs = dict(section=section, name=text, text=text, source_ids=["s"], declaration_kind=None,
               nutrient=None, amount=None, unit=None, basis=None, serving_amount=None,
               serving_unit=None, nrv_percent=None)
    obs.update(values)
    return dict(origin="image", original_text=text, observation=obs)


def decl(text="含有鸡蛋", kind="contains"):
    return field(text, "declarations", declaration_kind=kind)


def num(nutrient, amount, unit="g", basis="per_100g", serving=None, text=None, **kwargs):
    return field(text or f"{nutrient} {amount} {unit}", "nutrition", nutrient=nutrient,
                 amount=amount, unit=unit, basis=basis, serving_amount=serving,
                 serving_unit="g" if serving else None, **kwargs)


def product(*fields, pid="A", issues=(), name=None):
    return dict(product_id=pid, name=name, revision=1,
                sources=[dict(source_id="s", sha256=pid.lower() * 64)],
                sections=dict(ingredients="readable", declarations="readable", nutrition="readable"),
                fields=[dict(f, field_id=f"f{i}") for i, f in enumerate(fields)], issues=list(issues))


def issue(section, code, message="合成问题"):
    return dict(section=section, code=code, message=message, source_ids=["s"])


def profile(*allergens, custom=(), nutrients=(), pid="p"):
    return dict(profile_id=pid, allergen_focus=list(allergens), ingredient_focus=list(custom),
                nutrition_focus=list(nutrients))


def ctx(*labels, profiles=()):
    return RequestContext(labels, profiles, KB)


def screen(label, focus="milk", custom=False):
    p = profile(custom=[focus]) if custom else profile(focus)
    return ctx(label, profiles=[p]).screen_profile("A", "p").screening[0]


def values(*fields, **kwargs):
    return ctx(product(*fields, **kwargs)).normalize_nutrition("A")


def compare(a, b):
    return ctx(product(a), product(b, pid="B")).compare_products("A", "B", None).differences[0]


@pytest.mark.parametrize("ingredient,declaration,focus,status,rule", [
    ("酪朊酸钠", decl(), "milk", "detected", "KB_MILK_CASEINATE"),  # R01
    ("乳酸钠", decl(), "milk", "not_detected", "LG_COVERAGE"),  # R02
    ("米", decl("可能含有花生", "may_contain"), "peanut", "potential", "A_PEANUT"),  # R03
    ("花生酱", decl("可能含有花生", "may_contain"), "peanut", "detected", "A_PEANUT"),  # R04
    ("植物油", decl(), "soy", "unknown", "LG_AMBIGUITY"),  # R05
    ("米", decl(), "peanut", "not_detected", "LG_COVERAGE"),  # R08
    ("乳化剂（大豆磷脂）", decl(), "soy", "detected", "KB_SOY_LECITHIN"),  # R21
    ("卵磷脂", decl(), "soy", "unknown", "LG_AMBIGUITY"),
    ("卵磷脂", decl("含有牛乳"), "egg", "unknown", "LG_AMBIGUITY"),
    ("乳酸", decl(), "milk", "not_detected", "LG_COVERAGE"),
    ("蛋白质", decl("含有乳"), "egg", "not_detected", "LG_COVERAGE"),
    ("食用香精", decl(), "fish", "unknown", "LG_AMBIGUITY"),
    ("米", decl("不含花生"), "peanut", "unknown", "LG_COVERAGE"),
    ("植物油", decl("可能含有大豆", "may_contain"), "soy", "potential", "A_SOY"),
])
def test_screening(ingredient, declaration, focus, status, rule):
    result = screen(product(field(ingredient), declaration), focus)
    assert result.status == status and rule in result.rule_ids
    assert "LG_" + status.upper() in result.rule_ids
    if status == "not_detected":
        assert "不代表" in result.explanation and result.field_ids
    if status == "detected":
        assert result.field_ids == ["f0"]


@pytest.mark.parametrize("text,kind,status", [
    ("本产品原材料中含有：小麦、大豆、乳成分，请注意。", "contains", "detected"),
    ("可能含有乳成分", "may_contain", "potential"),
])
@pytest.mark.parametrize("ingredient,partial", [("米", True), ("植脂末", False), ("植脂末", True)])
def test_milk_declaration_priority(text, kind, status, ingredient, partial):
    label = product(field(ingredient), decl(text, kind))
    if partial:
        label["sections"]["ingredients"] = "partial"
        label["issues"] = [issue("ingredients", "unclear")]
    item = screen(label)
    assert item.status == status
    assert item.field_ids == ["f1"]
    assert set(item.rule_ids) == {"LG_MATCH", "A_MILK", "LG_" + status.upper()}
    assert "信息不完备" in item.explanation


def test_negative_milk_declaration():
    negative = decl("不含乳成分", "other")
    alone = screen(product(field("米"), negative))
    assert alone.status == "unknown" and "A_MILK" not in alone.rule_ids
    assert screen(product(field("米"), negative, decl())).status == "not_detected"
    conflict = screen(product(field("牛乳"), negative))
    assert conflict.status == "detected" and "否定" in conflict.explanation
    assert conflict.field_ids == ["f0", "f1"]


def test_r06_r07_missing_partial_negative_and_actual_declaration():
    for label in (product(field("米…")), product(decl("不含花生")), product(field("米"), decl("含量30%", "other")),
                  product(field("米"), decl(), issues=[issue("ingredients", "missing")])):
        item = screen(label, "peanut")
        assert item.status == "unknown" and "补拍" in item.explanation
    label = product(field("牛乳"))
    label["sections"]["declarations"] = "missing"
    assert screen(label).status == "detected"
    label["issues"] = [issue("ingredients", "conflict")]
    assert screen(label).status == "unknown"


def test_custom_exact_and_negation():
    label = product(field("花生酱"))
    exact = screen(label, "花生", custom=True)
    assert exact.status == "not_detected" and "交叉接触" in exact.explanation
    assert screen(label, "花生酱", custom=True).status == "detected"
    assert screen(product(field("植物油")), "植物油", custom=True).status == "detected"
    assert screen(product(field("米"), decl("无乳糖")), "乳糖", True).status != "detected"
    positive = screen(product(field("牛奶"), decl("无乳糖")))
    assert positive.status == "detected" and "否定" in positive.explanation


def test_lookup_only_real_terms_and_current_text():
    label = product(field("豆腐"), field("复合项（乳清粉、花生）"), field("乳酸钠"), decl("不含牛奶"))
    tools = ctx(label)
    assert len(tools.lookup_ingredients("A", None)) == 4
    assert tools.lookup_ingredients("A", "乳清") == []
    assert tools.lookup_ingredients("A", "杏仁") == []
    tofu, = tools.lookup_ingredients("A", " 豆腐 ")
    assert set(tofu.rule_ids) == {"A_SOY", "KB_SOY_CURD"}
    whey, = tools.lookup_ingredients("A", "乳清粉")
    assert whey.field_id == "f1" and "乳清粉" in whey.text and whey.rule_ids == ["KB_MILK_WHEY"]
    note, = tools.lookup_ingredients("A", "乳酸钠")
    assert not note.rule_ids and "未覆盖" in note.text
    assert not tools.lookup_ingredients("A", "牛奶")[0].rule_ids
    assert ctx(product(field("ＷＨＥＹ"))).lookup_ingredients("A", "whey")[0].rule_ids == ["KB_MILK_WHEY"]


def test_r09_r22_family_and_nutrition_only():
    labels = [product(field(term), decl(), num("sodium", 10, "mg"), pid=pid)
              for term, pid in [("乳清粉", "A"), ("花生", "B")]]
    profiles = [profile("milk"), profile("peanut", pid="q"), profile(nutrients=["sodium"], pid="r")]
    tools = ctx(*labels, profiles=profiles)
    assert [tools.screen_profile(pid, member).screening[0].status for pid in "AB" for member in "pq"] == [
        "detected", "not_detected", "not_detected", "detected"]
    nutrition = tools.screen_profile("A", "r")
    assert not nutrition.screening and nutrition.nutrition_field_ids == ["f2"]
    result = tools.family_summary("A", "B")
    assert [m.profile_id for m in result.member_summaries] == ["p", "q", "r"]
    assert "检出冲突" in result.member_summaries[0].claims[0].text
    assert "暂未检出" in result.member_summaries[1].claims[0].text
    assert "钠" in result.member_summaries[2].claims[0].text
    assert len(tools.compare_products("B", "A", "p").member_summaries) == 1
    assert not tools.compare_products("A", "B", None).member_summaries


@pytest.mark.parametrize("nutrient,unit,solid,liquid,rule", [
    ("sugar", "g", .5, .5, "N_SUGAR_FREE"), ("sugar", "g", 5, 5, "N_SUGAR_LOW"),
    ("sodium", "mg", 5, 5, "N_SODIUM_FREE"), ("sodium", "mg", 40, 40, "N_SODIUM_VERY_LOW"),
    ("sodium", "mg", 120, 120, "N_SODIUM_LOW"), ("fat", "g", .5, .5, "N_FAT_FREE"),
    ("fat", "g", 3, 1.5, "N_FAT_LOW"), ("protein", "g", 6, 3, "N_PROTEIN_SOURCE"),
    ("protein", "g", 12, 6, "N_PROTEIN_HIGH"),
])
@pytest.mark.parametrize("basis", ["per_100g", "per_100ml"])
@pytest.mark.parametrize("offset", [-.01, 0, .01])
def test_r10_r11_r12_threshold_edges(nutrient, unit, solid, liquid, rule, basis, offset):
    limit = solid if basis == "per_100g" else liquid
    result, = values(num(nutrient, limit + offset, unit, basis))
    meets = offset >= 0 if nutrient == "protein" else offset <= 0
    assert (KB.get_rule(rule)["label"] + "参考条件" in result.reference_note) == meets
    if meets:
        assert rule in result.rule_ids
    assert "GB 28050—2011参考口径" in result.reference_note


def test_explicit_frozen_nonpassing_cases():
    for args in [("sodium", 121, "mg"), ("fat", 3, "g", "per_100ml"), ("sugar", 5.01)]:
        row, = values(num(*args))
        assert "未达到" in row.reference_note
        assert "高糖" not in row.reference_note and "高钠" not in row.reference_note


def test_r13_r14_serving_and_exact_conversion():
    converted, = values(num("sodium", 24, "mg", "per_serving", 20))
    assert (converted.value, converted.basis) == (120, "per_100g")
    assert "低钠" in converted.reference_note
    plain, = values(num("sodium", 24, "mg", "per_serving"))
    assert (plain.value, plain.basis) == (24, "per_serving")
    assert "低钠" not in plain.reference_note
    liquid = num("fat", .3, "g", "per_serving", 20)
    liquid["observation"]["serving_unit"] = "mL"
    assert values(liquid)[0].basis == "per_100ml"


@pytest.mark.parametrize("amount,expected", [(2.99, None), (3, "蛋白质来源"), (3.01, "蛋白质来源"),
                                              (5.99, "蛋白质来源"), (6, "高/富含蛋白质"), (6.01, "高/富含蛋白质")])
def test_r15_energy_alternative_boundaries(amount, expected):
    protein, _ = values(num("protein", amount), num("energy", 420, "kJ"))
    if expected:
        assert "每420 kJ达到" + expected in protein.reference_note
    else:
        assert "未达到" in protein.reference_note
    same_serving, _ = values(num("protein", amount, basis="per_serving"), num("energy", 420, "kJ", "per_serving"))
    assert ("每420 kJ达到" in same_serving.reference_note) == bool(expected)


def test_missing_energy_and_nrv():
    for energy in [num("energy", 0, "kJ"), num("energy", 10, "kJ", "per_100ml")]:
        protein, _ = values(num("protein", 1), energy)
        assert "其他适用条件未核对" in protein.reference_note and "每420" not in protein.reference_note
    fat, = values(num("fat", 6, nrv_percent=99))
    assert "NRV 10%" in fat.reference_note and "上限" in fat.reference_note and "请核对" in fat.reference_note


def test_r16_missing_sugar_and_zero():
    carb, = values(num("carbohydrate", 20))
    assert "标签未提供糖数值" in carb.reference_note
    sugar, = values(num("sugar", 0))
    assert sugar.value == 0 and "糖无2011版 NRV" in sugar.reference_note
    assert "NRV 0%" not in sugar.reference_note
    assert values(num("sugar", None, nrv_percent=30))[0].value is None


@pytest.mark.parametrize("bad", [
    num("protein", 1, None), num("sugar", 1, basis="unknown"), num("energy", 12, "kcal"),
    num("fat", 1, text="脂肪<1 g"), num("fat", 1, text="脂肪1–2 g"), num("fat", 1, text="脂肪1…"),
    num("other", 1), num("sodium", None, "mg"),
])
def test_unavailable_values(bad):
    row, = values(bad)
    assert row.value_status == "unavailable" and row.value is None
    diff = compare(bad, bad)
    assert diff.status == "unavailable" and diff.delta_b_minus_a is None and diff.note


def test_r17_r18_r19_comparison_and_conflicts():
    a, b = num("sodium", 120, "mg"), num("sodium", .2)
    diff = compare(a, b)
    assert (diff.value_a, diff.value_b, diff.delta_b_minus_a, diff.unit) == (120, 200, 80, "mg")
    assert compare(b, a).delta_b_minus_a == -80
    assert compare(num("fat", .1), num("fat", .3)).delta_b_minus_a == .2
    assert compare(a, num("sodium", 1, "mg", "per_100ml")).delta_b_minus_a is None
    assert compare(a, num("sodium", 1, "mg", "per_serving")).delta_b_minus_a is None
    assert compare(num("fat", 1, basis="per_serving"), num("fat", 2, basis="per_serving")).delta_b_minus_a is None
    rows = values(a, b, num("fat", 1))
    assert [r.value for r in rows] == [None, None, 1]
    tools = ctx(product(a, b), product(a, pid="B"))
    assert tools.compare_products("A", "B", None).differences[0].delta_b_minus_a is None
    assert values(a, issues=[issue("nutrition", "conflict")])[0].value is None


def test_rounding_direct_preferred_and_separate_bases():
    direct = num("fat", 3.3)
    serving = num("fat", 1.0, "g", "per_serving", 30)
    liquid = num("fat", 4, "g", "per_100ml")
    tools = ctx(product(serving, liquid, direct), product(num("fat", 4), pid="B"))
    assert len(tools.normalize_nutrition("A")) == 3
    diff, = tools.compare_products("A", "B", None).differences
    assert diff.field_a_id == "f2" and diff.delta_b_minus_a == .7
    assert all(r.value is None for r in values(direct, num("fat", 9, "g", "per_serving", 30)))


@pytest.mark.parametrize("scope", ["执行标准 GB 28050—2025", "婴幼儿配方食品", "采用境外标准"])
def test_r23_explicit_scope_in_formal_fields(scope):
    row, = values(num("sodium", 10, "mg"), decl(scope, "other"))
    assert row.value == 10 and "适用范围" in row.reference_note
    assert row.rule_ids == ["LG_NORMALIZE"] and "低钠" not in row.reference_note


def test_r24_request_snapshot_sources_and_revision(monkeypatch):
    def forbidden(*args):
        pytest.fail("Existing Labels must never invoke vision")
    monkeypatch.setattr("app.model_client.ModelClient.vision", forbidden)
    original = validate_label(product(field("牛奶"), decl()))
    first = ctx(original, profiles=[profile("milk")])
    original.revision += 1
    original.fields[0].origin = "user_edit"
    original.fields[0].observation.name = original.fields[0].observation.text = "花生"
    second = ctx(original, profiles=[profile("peanut")])
    assert first.screen_profile("A", "p").screening[0].status == "detected"
    assert "用户更正" in second.screen_profile("A", "p").screening[0].explanation
    assert second.lookup_ingredients("A", "牛奶") == []
    original.fields[0].observation.source_ids = ["foreign"]
    with pytest.raises(DomainError):
        ctx(original)
    tools = ctx(product(field("米"), num("fat", 2)), product(num("fat", 3), pid="B"))
    result = tools.compare_products("A", "B", None)
    assert [(e.product_id, e.field_ids) for e in result.claims[0].evidence] == [("A", ["f1"]), ("B", ["f0"])]


def test_guarded_entry_points_and_schema():
    tools = ctx(product(field("乳清粉"), num("protein", 7)), product(num("protein", 3), pid="B"),
                profiles=[profile("milk")])
    inputs = [
        ("lookup_ingredients", {"product_id": "A", "query": None}, "IngredientNote"),
        ("normalize_nutrition", {"product_id": "A"}, "NutritionValue"),
        ("screen_profile", {"product_id": "A", "profile_id": "p"}, "ProfileReport"),
        ("compare_products", {"product_a_id": "A", "product_b_id": "B", "profile_id": "p"}, "Comparison"),
    ]
    assert set(TOOL_ARGS) == {name for name, _, _ in inputs}
    for name, args, output in inputs:
        result = tools.invoke(name, args)
        validator = Draft202012Validator({"$ref": "#/$defs/" + output, "$defs": SCHEMA["$defs"]})
        for item in result if isinstance(result, list) else [result]:
            validator.validate(item.model_dump())
            assert CONTRACT_TYPES[output].model_validate(item.model_dump()) == item
        with pytest.raises(ValidationError):
            tools.invoke(name, args | {"context": {}})
    with pytest.raises(DomainError):
        tools.invoke("family_summary", {})
    with pytest.raises(ValidationError):
        tools.lookup_ingredients("A", "")
    with pytest.raises(DomainError):
        tools.compare_products("A", "A", None)
    with pytest.raises(DomainError):
        tools.screen_profile("A", "foreign")
    with pytest.raises(DomainError):
        tools.normalize_nutrition("foreign")
    with pytest.raises(DomainError):
        tools.compare_products("A", "B", "outside")


def test_invalid_context_and_repository_fault(tmp_path, monkeypatch):
    with pytest.raises(DomainError):
        ctx(product(), product())
    with pytest.raises(DomainError):
        ctx(product(), profiles=[profile(), profile()])
    with pytest.raises(UnknownKnowledgeId):
        ctx(product(), profiles=[profile("unknown_focus")])
    with pytest.raises(DomainError):
        ctx(product(), profiles=[profile(nutrients=["other"])])
    with pytest.raises(KnowledgeLoadError):
        KnowledgeRepository(tmp_path)
    def fail(term):
        raise KnowledgeLoadError("synthetic knowledge failure")
    monkeypatch.setattr(KB, "match_term", fail)
    with pytest.raises(KnowledgeLoadError):
        ctx(product(field("米"))).lookup_ingredients("A", None)


def test_mismatch_cannot_establish_negative_coverage():
    ingredient = field("米")
    ingredient["observation"]["name"] = "乳清粉"
    assert screen(product(ingredient, decl())).status == "unknown"
    assert screen(product(field("米"), decl(), decl("可能含有…", "may_contain"))).status == "unknown"


def test_explicit_declaration_lists_and_polarity():
    assert screen(product(field("米"), decl("含有牛乳和鸡蛋"))).status == "detected"
    assert screen(product(field("米"), decl("可能含有微量牛乳"))).status == "potential"
    assert screen(product(field("米"), decl("含有牛乳", "may_contain"))).status == "potential"
    assert screen(product(field("米"), decl("含有调和油")), "油", True).status != "detected"
    label = product(field("米"), decl("不含花生，可能含有牛乳", "other"))
    assert screen(label).status == "potential"
    assert screen(label, "peanut").status != "detected"


def test_a_package_conflicts_are_local_to_affected_nutrient():
    from app.labels import nutrition_conflicts

    label = validate_label(product(num("protein", 2), num("protein", 3), num("fat", 4)))
    label.issues = nutrition_conflicts(label.fields)
    label.sections.nutrition = "partial"
    assert label.issues
    assert [row.value for row in ctx(label).normalize_nutrition("A")] == [None, None, 4]
    label.issues[0].message = "另有未定位冲突"
    assert all(row.value is None for row in ctx(label).normalize_nutrition("A"))


def test_explicit_unsupported_scope_issue_keeps_nutrition_values():
    row, = values(num("sodium", 5, "mg"), issues=[issue("nutrition", "unsupported", "采用境外标准")])
    assert row.value == 5 and row.rule_ids == ["LG_NORMALIZE"]


def test_comparison_missing_fields_and_member_evidence():
    tools = ctx(product(num("fat", 1)), product(pid="B"), profiles=[profile(nutrients=["sugar"])])
    result = tools.compare_products("A", "B", "p")
    assert [d.nutrient for d in result.differences] == ["sugar", "fat"]
    assert all(d.status == "unavailable" and d.delta_b_minus_a is None for d in result.differences)
    assert len(result.claims) == 1
    assert result.claims[0].evidence[0].product_id == "A"
    assert result.member_summaries[0].claims == []
