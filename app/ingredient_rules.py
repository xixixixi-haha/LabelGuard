"""Exact label terms, declaration polarity and section coverage (03 §§2–3)."""

from dataclasses import dataclass
import re

from app.contracts import Field, IngredientNote, ScreeningItem
from app.knowledge import normalize_term
from app.intent import USES


NEGATIVE = re.compile(r"^(?:不含有任何|不含有?|未含有?|无添加|未添加|不添加|无|does not contain\b|free from\b)\s*:?")
POSSIBLE = re.compile(r"^(?:可能含有?|可能带入|may contain\b)\s*:?")
DIRECT = re.compile(r"^(?:含有?|包含|contains?\b)\s*:?")
HEADING = re.compile(r"^(?:致敏物质(?:提示|信息)?|过敏原(?:提示|信息)?|配料表?|allergens?)\s*:\s*")
INCOMPLETE = re.compile(r"…|\.\.\.|[?？]|截断|无法辨认|未识别|不清晰|来源不明|未展开|[,、;:(]$")


@dataclass(frozen=True)
class Entry:
    field: Field
    terms: tuple[str, ...]
    polarity: str
    broken: bool


def entries(label, kb):
    for field in label.fields:
        row = field.observation
        if row.section == "nutrition":
            continue
        text = HEADING.sub("", normalize_term(row.text))
        kind = row.declaration_kind or "contains"
        broken = bool(INCOMPLETE.search(text) or text.count("(") != text.count(")") or not text)
        # A declaration can contain multiple clauses with different polarity.
        for clause in re.split(r"[;。\n]|[,，](?=\s*(?:可能|不含|含有|无添加|may contain|contains))", text):
            clause = clause.strip()
            if not clause:
                continue
            polarity = kind
            for pattern, status in ((NEGATIVE, "negative"), (POSSIBLE, "may_contain"), (DIRECT, "contains")):
                if pattern.match(clause):
                    clause = pattern.sub("", clause).strip()
                    # A possible-contact qualifier must not become a direct hit.
                    polarity = kind if kind == "may_contain" and status == "contains" else status
                    break
            terms = []
            if row.section == "declarations":
                clause = re.sub(r"(?:及其制品|及制品|等制品)[.。]?$", "", clause)
                clause = re.sub(r"^(?:微量的?|少量的?)", "", clause)
                # Only split conjunctions when both sides are independent terms.
                parts = re.split(r"以及|和|及", clause)
                if len(parts) > 1 and all(kb.match_term(part) for part in parts):
                    clause = "、".join(parts)
            for part in re.split(r"[,、;():/]|\s+and\s+", clause):
                term = re.sub(r"\s*\d+(?:\.\d+)?\s*%$", "", part).strip(" .")
                if term:
                    terms.append(term)
            name = normalize_term(row.name)
            inconsistent = row.section == "ingredients" and name != text and name not in terms
            yield Entry(field, tuple(dict.fromkeys(terms)), polarity, broken or inconsistent)


def unreliable(label, field):
    row = field.observation
    return any(
        (issue.section == "name" and issue.code == "conflict") or
        (issue.section == row.section and issue.code in {"conflict", "unclear", "unsupported"}
         and (not issue.source_ids or set(row.source_ids).intersection(issue.source_ids)))
        for issue in label.issues
    )


def lookup(label, query, kb):
    target = normalize_term(query) if query is not None else None
    groups = {}
    for entry in entries(label, kb):
        if target is None or target in entry.terms:
            groups.setdefault(entry.field.field_id, []).append(entry)
    notes = []
    for field_id, group in groups.items():
        field = group[0].field
        row = field.observation
        rules = {}
        for entry in group:
            if entry.broken or entry.polarity not in {"contains", "may_contain"} or unreliable(label, field):
                continue
            for term in entry.terms:
                if target is None or target == term:
                    for rule in kb.match_term(term):
                        rules[rule["rule_id"]] = rule
        origin = "用户更正" if field.origin == "user_edit" else "标签原文"
        if rules:
            labels = {item["id"]: item["label"] for item in kb.allergen_options}
            names = "、".join(dict.fromkeys(labels[r["focus_id"]] for r in rules.values()))
            detail = f"明确词项的来源类别为{names}。"
            for rule in rules.values():
                if rule["kind"] == "alias" and len(detail) + len(rule["explanation"]) < 280:
                    detail += rule["explanation"] + "。"
        else:
            detail = "仅记录原文，知识未覆盖或证据不足，无法确认来源。"
        if (row.section == "ingredients" and row.name == row.text and row.name in USES
                and not unreliable(label, field) and len(group) == 1
                and not group[0].broken and group[0].polarity == "contains"):
            rid = USES[row.name]
            rules[rid] = kb.get_rule(rid)
            detail = rules[rid]["conditions"][0] + "仅凭配料表无法确定厂商的具体用途和添加量。"
        if any(e.polarity == "may_contain" for e in group):
            detail += "可能含有声明不能确认实际含有。"
        excerpt = row.text if len(row.text) <= 150 else row.text[:150] + "…（完整原文见字段）"
        kind = "declaration" if row.section == "declarations" else "explanation" if rules else "fact"
        notes.append(IngredientNote(field_id=field_id, kind=kind, text=f"{origin}「{excerpt}」。{detail}",
                                    rule_ids=list(rules)))
    return notes


def screen_item(label, items, focus, allergen, kb, *, require_declarations=False):
    ambiguity = kb.get_rule("LG_AMBIGUITY")["entries"]
    ambiguous = {normalize_term(term) for group in ambiguity
                 if focus in group["focus_ids"] or group["scope"] == "all_selected_allergens"
                 for term in group["terms"]}
    hits = {"contains": [], "may_contain": [], "negative": []}
    uncertain, unresolved = [], []
    ingredient_rows, declarations = [], []
    for entry in items:
        field = entry.field
        ingredient = field.observation.section == "ingredients"
        if ingredient:
            ingredient_rows.append(entry)
        elif entry.polarity in {"contains", "may_contain"} and any(kb.match_term(t) for t in entry.terms):
            declarations.append(entry)
        for term in entry.terms:
            rules = kb.match_term(term, focus_id=focus) if allergen else ()
            matched = bool(rules) if allergen else term == normalize_term(focus)
            if matched:
                if entry.broken or unreliable(label, field) or entry.polarity == "other":
                    unresolved.append(field)
                else:
                    hits[entry.polarity].append((field, rules))
            if allergen and term in ambiguous and entry.polarity != "negative":
                # An explicitly named source inside parentheses qualifies its parent.
                if not (term == entry.terms[0] and "(" in normalize_term(field.observation.text)
                        and len(entry.terms) > 1 and all(kb.match_term(child) for child in entry.terms[1:])):
                    uncertain.append(field)

    def incomplete(section, rows):
        return (getattr(label.sections, section) != "readable" or not rows
                or any(e.broken or not e.terms for e in rows)
                or any(i.section == section or (i.section in {"name", "other"} and i.code == "conflict")
                       for i in label.issues))

    missing_i = incomplete("ingredients", ingredient_rows)
    missing_d = incomplete("declarations", declarations) or any(
        e.broken for e in items if e.field.observation.section == "declarations"
    )
    reasons = []
    if missing_i:
        reasons.append("配料表缺失、不完整或有待核对的问题")
    if missing_d and (allergen or require_declarations):
        reasons.append("未取得完整可核对的致敏声明")
    if uncertain:
        reasons.append("存在来源未明确的配料或声明")
    if unresolved:
        reasons.append("相关字段有冲突或无法核实")
    positive = hits["contains"] or hits["may_contain"]
    refs = ["LG_MATCH"]
    if positive:
        status = "detected" if hits["contains"] else "potential"
        fields = [field for field, _ in positive]
        refs.extend(rule["rule_id"] for _, rules in positive for rule in rules)
        message = ("当前标签列有与关注项相关的成分。" if status == "detected" else
                   "标签提示可能存在相关成分，实际情况未确认。")
        if hits["negative"]:
            fields.extend(field for field, _ in hits["negative"])
            message += "另有相反的否定声明，请核对。"
        if reasons or missing_d:
            message += "其他区域信息不完备。"
    else:
        refs.append("LG_COVERAGE")
        if uncertain:
            refs.append("LG_AMBIGUITY")
        if reasons:
            status = "unknown"
            fields = unresolved + uncertain
            message = "，".join(reasons) + "。请核对或补拍完整配料表及相关声明。"
        else:
            status = "not_detected"
            fields = [e.field for e in ingredient_rows + declarations]
            message = "在当前可核对的标签范围及本知识词表内暂未检出相关匹配，不代表无该成分或可安全食用。"
            if missing_d:
                message += "当前配料表中暂未检出指定词，声明或交叉接触情况未确认。"
    if any(field.origin == "user_edit" for field in fields):
        message += "包含用户更正或录入信息，尚未经原图核实。"
    refs.append("LG_" + status.upper())
    return ScreeningItem(focus_type="allergen" if allergen else "ingredient",
                         focus_value=focus, status=status, explanation=message,
                         field_ids=list(dict.fromkeys(f.field_id for f in fields)),
                         rule_ids=list(dict.fromkeys(refs)))
