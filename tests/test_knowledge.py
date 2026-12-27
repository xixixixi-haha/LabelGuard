"""Offline checks for the frozen data and its read-only lookup interface."""

from decimal import Decimal
import json
from pathlib import Path
import re
import shutil

import pytest

from app.knowledge import DATA_DIR, KnowledgeLoadError, KnowledgeRepository, UnknownKnowledgeId


SPEC = (DATA_DIR.parent / "docs" / "03_知识库与评测规则.md").read_text(encoding="utf-8")


def section(number):
    start = SPEC.index(f"### {number} ")
    rest = SPEC[start:].split("\n", 1)[1]
    return re.split(r"\n#{2,3} ", rest, maxsplit=1)[0]


def table(number):
    lines = [line for line in section(number).splitlines() if line.startswith("|")]
    return [tuple(cell.strip() for cell in line.split("|")[1:-1]) for line in lines[2:]]


@pytest.fixture(scope="module")
def repo():
    return KnowledgeRepository()


def test_frozen_id_sets_and_version(repo):
    expected = {row[2] for row in table("2.1")} | {row[-1] for row in table("4.1")}
    expected |= {row[0] for number in ("2.2", "3.1", "4.2", "4.4") for row in table(number)}
    expected |= {"LG_ENERGY_SPLIT", "KB_SOY_LECITHIN", "LG_MATCH", "LG_AMBIGUITY", "LG_COVERAGE", "LG_NORMALIZE", "LG_COMPARE"}
    assert set(repo.rule_ids) == expected
    assert set(repo.source_ids) == {row[0] for row in table("1.2")}
    assert repo.knowledge_version == "v1.4"
    assert f"- 版本：{repo.knowledge_version}" in SPEC.splitlines()
    assert tuple((item["id"], item["label"]) for item in repo.allergen_options) == tuple(row[:2] for row in table("2.1"))
    assert tuple((item["id"], item["label"]) for item in repo.nutrition_options) == tuple(row[:2] for row in table("4.1"))


@pytest.mark.parametrize("source_id,record,_", table("1.2"))
def test_source_metadata_matches_frozen_registration(repo, source_id, record, _):
    source = repo.get_source(source_id)
    citation, locator = record.split(")", 1)
    title, url = citation[1:].split("](", 1)
    assert dict(source) == {
        "source_id": source_id, "title": title, "url": url,
        "locator": locator.lstrip("，"), "checked_at": "2026-12-26" if source_id in {"S_FACTORS","S_CARBS"} or source_id in {r for _,refs,_ in table("4.4") for r in refs.split()} - {"S_MILK","S_28050"} else "2026-12-23",
    }


@pytest.mark.parametrize("focus,label,rule_id,terms", table("2.1"))
def test_every_base_term(repo, focus, label, rule_id, terms):
    rule = repo.get_rule(rule_id)
    assert rule["kind"] == "allergen_class" and rule["focus_id"] == focus
    assert rule["terms"] == tuple(terms.replace("（标签所用名称）", "").split("、"))
    assert "S_7718" in rule["source_ids"]
    for term in rule["terms"]:
        assert rule in repo.match_term(term, focus_id=focus)


@pytest.mark.parametrize("rule_id,focus,terms,description", table("2.2") + [
    ("KB_SOY_LECITHIN", "soy", "大豆磷脂、大豆卵磷脂、soy lecithin", "S_SOY：明确标出大豆来源的磷脂或卵磷脂。"),
])
def test_every_alias(repo, rule_id, focus, terms, description):
    rule = repo.get_rule(rule_id)
    sources, note = description.split("：", 1)
    assert (rule["kind"], rule["focus_id"], rule["source_ids"]) == ("alias", focus, tuple(sources.split("、")))
    assert rule["terms"] == tuple(terms.split("、")) and rule["explanation"] == note
    assert rule in repo.rules_for_allergen(focus)
    for term in rule["terms"]:
        assert rule in repo.match_term(term, focus_id=focus)


@pytest.mark.parametrize("nutrient,label,unit,value,rule_id", table("4.1"))
def test_every_nrv_including_upper_bounds_and_sugar(repo, nutrient, label, unit, value, rule_id):
    rule = repo.get_rule(rule_id)
    expected = "未规定" if rule["value"] is None else f'{rule["value"]} {rule["unit"]}'
    if rule["reference_kind"] == "upper_bound":
        expected = "≤" + expected
    assert expected == value
    assert (rule["kind"], rule["nutrient"], rule["unit"]) == ("nrv", nutrient, unit)
    assert rule["reference_kind"] == ("not_defined" if value == "未规定" else "upper_bound" if value.startswith("≤") else "reference")
    assert "不能用它反推未标示含量" in rule["conditions"][0]


@pytest.mark.parametrize("rule_id,label,solid,liquid,alternative", table("4.2"))
def test_every_threshold_and_energy_alternative(repo, rule_id, label, solid, liquid, alternative):
    rule = repo.get_rule(rule_id)
    assert rule["kind"] == "threshold" and rule["label"] == label
    assert rule["nutrient"] == rule_id.split("_")[1].lower()
    assert rule["locator"] == "附录 C 表 C.1" and rule["source_ids"] == ("S_28050",)
    limits = {limit["basis"]: limit for limit in rule["limits"]}
    assert set(limits) == ({"per_100g", "per_100ml"} if alternative == "—" else {"per_100g", "per_100ml", "per_420kj"})
    for basis, cell in zip(("per_100g", "per_100ml", "per_420kj"), (solid, liquid, alternative)):
        if cell == "—":
            continue
        limit = limits[basis]
        symbol = {"lte": "≤", "gte": "≥"}[limit["operator"]]
        rendered = f'{symbol}{Decimal(limit["value"]):f} {limit["unit"]}'
        if limit["nrv_percent"] is not None:
            rendered += f'（{limit["nrv_percent"]}% NRV）'
        assert cell == (f"或每420 kJ {rendered}" if basis == "per_420kj" else rendered)
    conditions = " ".join(rule["conditions"])
    assert "境外标准或其他版本" in conditions and "不做国标含量声称条件判定" in conditions
    assert "未修约" in conditions
    if alternative != "—":
        assert "同一计量基准" in conditions and "大于0" in conditions


def test_all_ambiguity_terms_are_separate_from_positive_lookup(repo):
    rule = repo.get_rule("LG_AMBIGUITY")
    assert rule["kind"] == "project_policy" and rule["source_ids"] == ()
    expected = table("2.3")
    assert len(rule["entries"]) == len(expected)
    for entry, (words, focus) in zip(rule["entries"], expected):
        assert entry["terms"] == tuple(re.sub(r"（[^）]+）", "", words).split("、"))
        expected_focuses = () if focus.startswith("若") else tuple(focus.split("、"))
        assert entry["focus_ids"] == expected_focuses
        assert entry["scope"] == ("listed_categories" if expected_focuses else "all_selected_allergens")
        qualifier = re.search(r"（([^）]+)）", words)
        if qualifier:
            assert entry["condition"] == qualifier[1]
        for term in entry["terms"]:
            assert repo.match_term(term) == ()


def test_policy_conditions_and_source_resolution(repo):
    for rule_id in repo.rule_ids:
        rule = repo.get_rule(rule_id)
        assert rule["locator"] and rule["conditions"]
        for source_id in rule["source_ids"]:
            assert repo.get_source(source_id)["url"].startswith("https://")
        if rule_id.startswith("LG_"):
            assert rule["kind"] == "project_policy" and rule["locator"].startswith("03 §")
        else:
            assert rule["source_ids"] and rule["kind"] != "project_policy"
    for priority, (rule_id, status, condition) in enumerate(table("3.1"), 1):
        rule = repo.get_rule(rule_id)
        assert (rule["status"], rule["priority"], rule["source_ids"]) == (status, priority, ("S_7718",))
        assert condition in rule["conditions"]
    assert any("否定项" in c and "不能覆盖" in c for c in repo.get_rule("LG_MATCH")["conditions"])
    assert any("未拍到声明" in c and "unknown" in c for c in repo.get_rule("LG_COVERAGE")["conditions"])
    normalization = repo.get_rule("LG_NORMALIZE")
    assert normalization["source_ids"] == ("S_28050",)
    assert normalization["mass_mg_per_g"] == 1000
    assert any("净含量" in c and "每420 kJ" in c for c in normalization["conditions"])
    comparison = repo.get_rule("LG_COMPARE")
    assert comparison["source_ids"] == ("S_28050",) and comparison["delta_order"] == ("B", "A")
    assert any("实际相同的份量" in c for c in comparison["conditions"])


def test_exact_normalization_and_no_expansion(repo):
    assert {item["rule_id"] for item in repo.match_term("　ＳＯＹ　ＬＥＣＩＴＨＩＮ  ")} == {"KB_SOY_LECITHIN"}
    assert {item["rule_id"] for item in repo.match_term("豆腐")} == {"A_SOY", "KB_SOY_CURD"}
    assert repo.match_term("花生", focus_id="tree_nuts") == ()
    for term in ("可可脂", "乳酸钠", "蛋白质", "不含花生", "无乳糖", "unknown", "case", "casein snack", "乳化剂（大豆磷脂）"):
        assert repo.match_term(term) == ()


@pytest.mark.parametrize("method", ["get_rule", "get_source", "rules_for_allergen"])
def test_unknown_ids_are_distinct_from_uncovered_terms(repo, method):
    with pytest.raises(UnknownKnowledgeId):
        getattr(repo, method)("unregistered")
    with pytest.raises(UnknownKnowledgeId):
        repo.match_term("乳清", focus_id="unregistered")
    assert repo.match_term("未覆盖词项") == ()


def test_read_only_nested_data_and_project_relative_load(repo, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    other = KnowledgeRepository()
    assert other.get_rule("N_SUGAR_LOW") == repo.get_rule("N_SUGAR_LOW")
    with pytest.raises(TypeError):
        other.get_rule("N_SUGAR_LOW")["limits"][0]["value"] = "0"
    with pytest.raises(TypeError):
        other.allergen_options[0]["label"] = "伪造分类"
    with pytest.raises(TypeError):
        other.get_source("S_7718")["url"] = "https://example.invalid"
    with pytest.raises(AttributeError):
        other.match_term("豆腐")[0]["terms"].append("伪造配料")


@pytest.mark.parametrize("problem", [
    "missing", "invalid_json", "duplicate_key", "duplicate_source", "duplicate_rule",
    "dangling_source", "empty_external_sources", "invalid_kind", "invalid_limit",
    "missing_conditions", "invalid_nrv", "invalid_category", "invalid_policy", "invalid_url",
])
def test_bad_knowledge_fails_loading(tmp_path, problem):
    for name in ("sources.json", "knowledge.json"):
        shutil.copyfile(DATA_DIR / name, tmp_path / name)
    file = tmp_path / ("sources.json" if problem in {"duplicate_source", "invalid_url"} else "knowledge.json")
    if problem == "missing":
        file.unlink()
    elif problem == "invalid_json":
        file.write_text('{"rules": [', encoding="utf-8")
    elif problem == "duplicate_key":
        file.write_text('{"rules": [], "rules": []}', encoding="utf-8")
    else:
        data = json.loads(file.read_text(encoding="utf-8"))
        if problem == "duplicate_source":
            data.append(data[0])
        elif problem == "invalid_url":
            data[0]["url"] = "file:///private"
        else:
            rules = data["rules"]
            if problem == "duplicate_rule":
                rules.append(rules[0])
            elif problem == "dangling_source":
                rules[0]["source_ids"] = ["unregistered"]
            elif problem == "empty_external_sources":
                rules[0]["source_ids"] = []
            elif problem == "invalid_kind":
                rules[0]["kind"] = "unknown"
            elif problem == "invalid_limit":
                next(r for r in rules if r["kind"] == "threshold")["limits"][0]["operator"] = "<"
            elif problem == "missing_conditions":
                del rules[0]["conditions"]
            elif problem == "invalid_nrv":
                next(r for r in rules if r["rule_id"] == "N_NRV_SUGAR_NONE")["value"] = 0
            elif problem == "invalid_category":
                rules[0]["focus_id"] = "unregistered"
            elif problem == "invalid_policy":
                del next(r for r in rules if r["rule_id"] == "LG_AMBIGUITY")["entries"]
        file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(KnowledgeLoadError, match=file.name):
        KnowledgeRepository(tmp_path)
