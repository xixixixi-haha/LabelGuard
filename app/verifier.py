"""Request-scoped semantic allowlist derived solely from deterministic tool facts."""

import re
from dataclasses import replace
from decimal import Decimal
from time import monotonic

from jsonschema import ValidationError as SchemaError

from app.analysis_result import reports
from app.contracts import Claim, EvidenceRef, GenerationDraft, IngredientNote
from app.ingredient_rules import entries, screen_item, unreliable
from app.knowledge import normalize_term
from app.label_validation import DomainError, strict_json
from app.intent import USES
from app.nutrition import BASIS, MACROS, consumed, display_number, energy_split, exact
from app.semantics import verified_language
from app.text_protocol import record, validator


STATUS = {"detected": "检出冲突", "potential": "潜在风险",
          "unknown": "无法判断", "not_detected": "暂未检出（不代表安全）"}


def check_comparison(run, comparison, members):
    if ([comparison.product_a_id, comparison.product_b_id] != run.products
            or [m.profile_id for m in comparison.member_summaries] != members):
        raise DomainError("Comparison binding")
    sides = [{f.field_id: f.observation.nutrient for f in label.fields
              if f.observation.section == "nutrition"} for label in run.req.labels]
    expected = {n for side in sides for n in side.values()}
    expected.update(n for p in run.req.profiles if p.profile_id in members for n in p.nutrition_focus)
    rows = comparison.differences
    if len(rows) != len(expected) or {d.nutrient for d in rows} != expected:
        raise DomainError("Comparison coverage")
    for row in rows:
        for side, fid in zip(sides, (row.field_a_id, row.field_b_id)):
            if fid is not None and side.get(fid) != row.nutrient:
                raise DomainError("Difference field binding")
        if row.status == "comparable":
            if (row.basis not in BASIS or not row.unit or None in (
                    row.field_a_id, row.field_b_id, row.value_a, row.value_b, row.delta_b_minus_a)):
                raise DomainError("Incomplete difference")
        elif row.delta_b_minus_a is not None:
            raise DomainError("Unavailable difference")


def check_coverage(run, name, args, result):
    """A returned container alone does not establish a completed check."""
    if name == "compare_products":
        members = [] if args["profile_id"] is None else [args["profile_id"]]
        check_comparison(run, result, members)
        return
    label = next(label for label in run.req.labels if label.product_id == args["product_id"])
    fields = {f.field_id: f.observation for f in label.fields}
    if name == "lookup_ingredients":
        term = normalize_term(args["query"]) if args["query"] is not None else None
        expected = {e.field.field_id for e in entries(label, run.knowledge)
                    if term is None or term in e.terms}
    elif name == "normalize_nutrition":
        expected = {fid for fid, row in fields.items() if row.section == "nutrition"}
        if any(v.field_id not in expected or v.nutrient != fields[v.field_id].nutrient
               or (v.value_status == "available" and
                   (v.value is None or not v.unit or v.basis not in BASIS)) for v in result):
            raise DomainError("Nutrition binding")
    else:
        profile = next(p for p in run.req.profiles if p.profile_id == args["profile_id"])
        focuses = [(kind, word) for kind, words in (("allergen", profile.allergen_focus),
                                                    ("ingredient", profile.ingredient_focus))
                   for word in dict.fromkeys(words)]
        nutrition = [fid for n in dict.fromkeys(profile.nutrition_focus)
                     for fid, row in fields.items() if row.nutrient == n]
        if (result.product_id != label.product_id or result.profile_id != profile.profile_id
                or result.nutrition_field_ids != nutrition
                or [(i.focus_type, i.focus_value) for i in result.screening] != focuses
                or any(not set(i.field_ids) <= fields.keys() or "LG_" + i.status.upper() not in i.rule_ids
                       for i in result.screening)):
            raise DomainError("Screening coverage")
        return
    if len(result) != len(expected) or {v.field_id for v in result} != expected:
        raise DomainError("Field coverage")


def statement(text, pid, fields, rules):
    return Claim(text=text, evidence=[EvidenceRef(product_id=pid, field_ids=fields, rule_ids=rules)])


def nutrition_claim(run, pid, value, field, name, fields):
    row = field.observation
    kb = run.knowledge
    refs = list(value.rule_ids)
    ids = [value.field_id]
    source = "按用户更正或录入信息，" if field.origin == "user_edit" else ""
    lead = f"{source}商品 {pid} "
    portion = BASIS[row.basis]
    if row.basis == "per_serving" and row.serving_amount and row.serving_unit:
        portion += f"（{row.serving_amount} {row.serving_unit}）"
    text = f"{lead}{portion}的{name}为 {row.amount} {row.unit}"
    if value.nutrient == "energy":
        text += f"（{display_number(exact(row.amount) / exact('4.184'), 'kcal')} kcal）"
    if row.nrv_percent is not None and value.nutrient != "sugar":
        text += f"，原标签 NRV 为 {row.nrv_percent}%"
    text += "。"
    reference = value.reference_note or ""
    if row.basis != value.basis or row.unit != value.unit:
        text += "换算后" + reference.split("。", 1)[0] + "。"
    if "不一致" in reference:
        text += "原标签 NRV 与计算结果不一致，请核对原表。"
    elif "适用范围不符" in reference:
        text += "本标签不适用当前参考条件。"
    elif "NRV " in reference and row.nrv_percent is None and value.nutrient != "sugar":
        percent = reference.split("NRV ", 1)[1].split("%", 1)[0]
        text += f"按 GB 28050—2011 参考口径，{BASIS[value.basis]}占 NRV 的 {percent}%。"
    if "达到" in reference and "未达到" not in reference:
        text += "按 GB 28050—2011 参考口径，" + next(
            sentence for sentence in reference.split("。") if "达到" in sentence) + "。"
    if "缺少明确份量" in reference:
        text += "缺少明确份量，不能换算为每100克或每100毫升。"
    if "标签未提供糖数值" in reference:
        text += "标签未提供糖数值，不能从碳水化合物推算。"
    rid = {"energy":"LG_READ_ENERGY", "fat":"LG_READ_FAT",
           "saturated_fat":"LG_READ_SATURATED"}.get(value.nutrient)
    q = getattr(run.req, "question", None) or ""
    if value.nutrient == "sugar" and "蔗糖" in q:
        rid = "LG_READ_SUCROSE"
    if rid:
        refs.append(rid)
        if not q or any(t in q for t in ("含义", "解释", "是什么", "区别", "蔗糖", "NRV", "参考值")):
            text += kb.get_rule(rid)["conditions"][0]
    if value.nutrient == "energy" and any(t in q for t in ("高", "低", "减脂", "减肥", "能吃", "能不能吃", "控制体重")) and not getattr(run, "compare", False):
        text += "判断热量高低需要同类食品作参照。"
        if any(t in q for t in ("减脂", "减肥", "控制体重", "能吃", "能不能吃")):
            text += "控制体重时，可以按实际吃的份量折算热量，计入全天总摄入量。"
            if "NRV" in text:
                text += "NRV 是标签参考值，不是个人热量预算。"
    if value.nutrient == "energy":
        intake = consumed(q, value, row)
        if intake:
            amount, unit, kj = intake
            text += (f"按食用{amount} {unit}估算，能量为{display_number(kj, 'kJ')} kJ"
                     f"（{display_number(kj/exact('4.184'), 'kcal')} kcal）。")
        elif getattr(run, "structure", False):
            text += "你打算吃多少" + ("毫升？" if value.basis=="per_100ml" else "克？")
    # Protein reference conditions can depend on a second field.
    if value.nutrient == "protein" and "每420 kJ达到" in reference:
        ids.extend(fid for fid, f in fields.items() if f.observation.nutrient == "energy")
    return statement(text, pid, ids, refs)


def allergy_rows(label, kb):
    """Recognize an entire quantified ingredient, keeping the original evidence."""
    rows = list(entries(label, kb))
    notes = {}
    for index, entry in enumerate(rows):
        field = entry.field
        o = field.observation
        if o.section != "ingredients" or entry.polarity != "contains" or unreliable(label, field):
            continue
        text = normalize_term(o.text)
        m = re.fullmatch(r"([\u4e00-\u9fff]+?)\s*含量\s*(?:≥|>=|=|:)?\s*(\d{1,3}(?:\.\d{1,6})?)\s*%[。.]?", text)
        if not m:
            continue
        rules = kb.match_term(m[1])
        if not rules:
            continue
        if normalize_term(o.name) not in {text, m[1]} or not 0 < Decimal(m[2]) <= 100:
            rows[index] = replace(entry, broken=True)
            continue
        rows[index] = replace(entry, terms=(m[1],), broken=False)
        origin = "用户更正" if field.origin == "user_edit" else "标签原文"
        notes[field.field_id] = IngredientNote(field_id=field.field_id, kind="explanation",
            text=f"{origin}「{o.text[:150]}」。含量标示明确列出{m[1]}。",
            rule_ids=[r["rule_id"] for r in rules])
    return rows, notes


def allergy_claims(run, label, product, questions):
    """One current-question candidate per focus. Use only fully retrieved rows."""
    pid = label.product_id
    rows, _ = run.allergy_evidence[pid]
    notes = {n.field_id:n for n in product.ingredient_notes}
    if (any(e.field.field_id not in notes for e in rows)
            or any(i.code == "conflict" and i.section in {"name","other"} for i in label.issues)):
        return
    kb = run.knowledge
    for focus in run.allergy_focus:
        item = screen_item(label, rows, focus, True, kb, require_declarations=True)
        category = {"milk":"乳及乳制品", "peanut":"花生", "soy":"大豆", "egg":"鸡蛋及蛋制品"}[focus]
        fields = list(item.field_ids)
        rules = list(item.rule_ids)
        ingredients, declarations, negatives, possible = [], [], [], []
        for e in rows:
            f = e.field
            if e.broken or unreliable(label, f):
                continue
            for term in e.terms:
                matched = kb.match_term(term, focus_id=focus)
                if not matched:
                    continue
                if e.polarity == "negative":
                    negatives.append(f.field_id)
                    continue
                # A direct hit wins the screening status, but a separate
                # precautionary statement still has its own polarity and proof.
                if (e.polarity == "may_contain" and item.status in {"detected", "potential"}
                        and all(r["rule_id"] in notes[f.field_id].rule_ids for r in matched)):
                    possible.append(term)
                    fields.append(f.field_id)
                    rules.extend(r["rule_id"] for r in matched)
                    continue
                if (f.field_id not in fields or
                        e.polarity != {"detected":"contains", "potential":"may_contain"}.get(item.status)):
                    continue
                if not all(r["rule_id"] in notes[f.field_id].rule_ids for r in matched):
                    continue
                target = ingredients if f.observation.section == "ingredients" else declarations
                target.append(term)
        if item.status == "detected" and not (ingredients or declarations):
            continue
        if item.status == "potential" and not possible:
            continue
        precaution = "标签提示可能含有" + "、".join(list(dict.fromkeys(possible))[:4]) + "，该提示不能证明实际含有。"
        if item.status == "detected":
            lines = []
            if declarations:
                words = list(dict.fromkeys(declarations))
                name = "乳及乳制品" if set(words)=={"乳","乳制品"} else "、".join(words[:4])
                lines.append(f"致敏声明明确标注含有{name}。")
            if ingredients:
                lines.append("配料表列有" + "、".join(list(dict.fromkeys(ingredients))[:4]) + "。")
            if possible:
                lines.append(precaution)
            if focus == "milk" and set(ingredients + declarations) <= {"乳糖", "lactose"}:
                rules.append("LG_READ_LACTOSE")
                lines.append("乳糖属于标签中的乳类关注项，不能据此确定乳蛋白含量或判断个人耐受情况。请先向厂商核实。")
            else:
                lines.append(f"这与你提到的{category}过敏关注项冲突。为避免接触相关成分，建议避开这款食品。")
            text = "".join(lines)
        elif item.status == "potential":
            text = precaution + f"涉及你提到的{category}过敏风险，请先向厂商核实。"
        else:
            text = f"关于{category}，" + item.explanation.replace("请核对或补拍完整配料表及相关声明。", "")
        if item.status in {"detected", "potential"} and any(
                q.product_id == pid and q.section in {"ingredients", "declarations"}
                for q in questions):
            text += "其他区域信息不完备，请核对完整包装。"
        if negatives:
            fields.extend(negatives)
            text += ("另有相反的否定声明，请核对原包装及厂商信息。" if ingredients or declarations
                     else "标签有相关否定声明，不能据此保证安全。")
        if any(f.origin == "user_edit" and f.field_id in fields for f in label.fields):
            text = "依据包含用户更正或录入的信息。" + text
        text += "仅凭标签不能排除未标示的交叉接触。"
        yield statement(f"商品 {pid}：{text}", pid, list(dict.fromkeys(fields)), list(dict.fromkeys(rules)))


def supported_claims(run, result):
    """Never interpolate arbitrary label prose, historical text or custom focus strings."""
    names = {o["id"]: o["label"] for o in run.knowledge.nutrition_options}
    for profile in result.profile_reports:
        for index, item in enumerate(profile.screening, 1):
            member = run.members.index(profile.profile_id) + 1
            text = (f"商品 {profile.product_id}，成员 {member} 的第 {index} 项成分筛查"
                    f"为{STATUS[item.status]}。{item.explanation}")
            yield statement(text, profile.product_id, item.field_ids, item.rule_ids)

    for label, product in zip(run.req.labels, result.product_reports):
        pid = label.product_id
        if getattr(run, "allergy_only", False) and run.allergy_focus:
            continue
        fields = {f.field_id: f for f in label.fields}
        values = product.nutrition_values
        if getattr(run, "numeric_only", False):
            values = sorted(values, key=lambda v: fields[v.field_id].observation.basis != "per_serving")
        if getattr(run, "structure", False):
            split = energy_split(label, values, run.knowledge)
            if split:
                parts = "、".join(f"{names[k]}约{display_number(split.parts[k], 'kJ').lstrip('约')} kJ" for k in MACROS)
                source = "按用户更正或录入信息，" if any(fields[i].origin=="user_edit" for i in split.fields) else ""
                text = f"{source}商品 {pid} 按{BASIS[split.basis]}估算供能，{parts}。"
                if split.main:
                    text += (f"其中{names[split.main]}贡献最多，约占三项估算总量的{split.percent(split.main)}%。")
                text += "糖已计入碳水化合物，饱和脂肪已计入总脂肪，无需重复相加。估算可能因修约等与标签不同，折算食用量以标示能量为准。"
                yield statement(text, pid, list(split.fields), ["LG_NORMALIZE", "LG_ENERGY_SPLIT"])
        for value in values:
            if getattr(run, "term", None) or getattr(run, "milk_question", False):
                continue
            if (value.value_status == "unavailable" and value.nutrient in getattr(run, "targets", ())
                    and value.reference_note == "项目或单位不支持。"):
                yield statement(f"商品 {pid} 的{names[value.nutrient]}标示单位暂不支持，不能据此换算。",
                                pid, [value.field_id], ["LG_NORMALIZE"])
            if value.value_status != "available" or value.nutrient not in names:
                continue
            field = fields[value.field_id]
            if "LG_NORMALIZE" not in value.rule_ids:
                continue
            if (getattr(run, "numeric_only", False) and value.nutrient not in run.targets
                    and not (run.structure and value.nutrient in (*MACROS, "sugar", "saturated_fat"))):
                continue
            yield nutrition_claim(run, pid, value, field, names[value.nutrient], fields)
            # Keep exact direct-label facts eligible for ordinary analyses.
            if (not getattr(run, "structure", False) and value.nutrient not in {"energy", "fat", "saturated_fat", "sugar"}
                    and value.basis == field.observation.basis and value.unit == field.observation.unit):
                source = "按用户更正或录入信息，" if field.origin == "user_edit" else ""
                text = (f"{source}商品 {pid} {BASIS[value.basis]}的{names[value.nutrient]}含量为 "
                        f"{value.value} {value.unit}。")
                yield statement(text, pid, [value.field_id], ["LG_NORMALIZE"])
        for note in product.ingredient_notes:
            field = fields[note.field_id]
            row = field.observation
            if getattr(run, "numeric_only", False):
                continue
            if getattr(run, "term", None) and row.name != run.term:
                continue
            q = getattr(run.req, "question", None) or ""
            if unreliable(label, field):
                continue
            if row.name in USES and USES[row.name] in note.rule_ids and row.text == row.name:
                yield statement(f"商品 {pid}：{note.text}", pid, [note.field_id], note.rule_ids)
                continue
            if ("乳糖" in q or "乳成分" in q) and any(run.knowledge.get_rule(r).get("focus_id") == "milk" for r in note.rule_ids) and any(
                    e.field.field_id == note.field_id and not e.broken and e.polarity == "contains"
                    and any(run.knowledge.match_term(t, focus_id="milk") for t in e.terms)
                    for e in entries(label, run.knowledge)):
                rid = "LG_READ_LACTOSE"
                yield statement(f"商品 {pid}：" + run.knowledge.get_rule(rid)["conditions"][0],
                                pid, [note.field_id], [r for r in note.rule_ids if run.knowledge.get_rule(r).get("focus_id") == "milk"] + [rid])
            if "蔗糖" in q and row.text in ("无蔗糖", "0蔗糖") and row.section == "declarations":
                rid = "LG_READ_SUCROSE"
                yield statement(f"商品 {pid}：" + run.knowledge.get_rule(rid)["conditions"][0],
                                pid, [note.field_id], [rid])
            if (getattr(run, "term", None) and row.section == "ingredients"
                    and row.name == row.text == run.term and not note.rule_ids):
                yield statement(f"商品 {pid} 的这项配料缺少已核实的释义，无法确认具体用途。",
                                pid, [note.field_id], [])
            if row.section == "declarations" and note.rule_ids:
                parts = [e for e in entries(label, run.knowledge) if e.field.field_id == note.field_id]
                if len(parts)==1 and not parts[0].broken and len(parts[0].terms)==1:
                    entry = parts[0]
                    word = entry.terms[0]
                    polarity = {"may_contain":"可能含有","contains":"含有"}.get(entry.polarity)
                    if polarity and run.knowledge.match_term(word):
                        origin = "用户更正的声明" if field.origin=="user_edit" else "标签声明"
                        yield statement(f"商品 {pid} 的{origin}为{polarity}{word}。",
                                        pid, [note.field_id], note.rule_ids)
            # Only an independent, exact active term. No promotion of declarations,
            # negations, composite wording or untrusted quotations to a positive.
            if (row.section != "ingredients" or row.text != row.name or unreliable(label, field)
                    or not note.rule_ids or not run.knowledge.match_term(row.name)):
                continue
            term = next((t for r in run.knowledge.match_term(row.name) for t in r["terms"]
                         if t == row.name), None)
            if term is None:
                continue
            origin = "用户更正的配料信息" if field.origin == "user_edit" else "配料表"
            text = f"商品 {pid} 的{origin}列有{term}。"
            yield statement(text, pid, [note.field_id], [])
            yield statement(f"商品 {pid}：{note.text}", pid, [note.field_id], note.rule_ids)
    if result.comparison:
        yield from result.comparison.claims


class Verifier:
    def __init__(self, run):
        self.run = run
        self.result = reports(run)
        self.fields = {l.product_id: {f.field_id for f in l.fields} for l in run.req.labels}
        self.rules = set(run.knowledge.rule_ids)
        self.allowed = list(supported_claims(run, self.result))
        if run.compare:
            self.allowed.sort(key=lambda c: len(c.evidence) < 2)
        if run.req.question:
            names = [o["label"] for o in run.knowledge.nutrition_options if o["id"] in run.targets]
            def priority(c):
                if run.structure:
                    if "LG_READ_ENERGY" in c.evidence[0].rule_ids:
                        return -2
                    if "LG_ENERGY_SPLIT" in c.evidence[0].rule_ids:
                        return -1
                if run.compare and len(c.evidence) == 2:
                    return 0 if any(n in c.text for n in names) else 2
                if any(r in {"LG_READ_LACTOSE", "LG_READ_SUCROSE"} for r in c.evidence[0].rule_ids):
                    return 0
                if any(term in run.req.question and term in c.text for term in USES):
                    return 0
                return 1 if any(n in c.text for n in names) else 3
            self.allowed.sort(key=priority)
        if getattr(run, "allergy_focus", ()):
            self.allergy_options = [c for label, product in zip(run.req.labels, self.result.product_reports)
                                    for c in allergy_claims(run, label, product, self.result.clarifications)]
            self.allowed[:0] = self.allergy_options
        self.questions = list(self.result.clarifications)
        for q in self.result.clarifications:
            self.questions.append(q.model_copy(update={"question": q.question.replace("核对或补拍", "核对")}))
        self.accepted = GenerationDraft(claims=[], clarifications=[])
        self.issues = []
        self.draft_seen = False

    def _weight_summary(self):
        """For unambiguous, direct 100 g labels only. Verify each derived line."""
        run = self.run
        question = run.req.question or ""
        if not (run.structure and run.numeric_only and run.targets == {"energy"}
                and any(w in question for w in ("减脂", "减肥", "控制体重"))
                and not any(ch.isdigit() for ch in question)):
            return None
        label = run.req.labels[0]
        rows = {}
        for f in label.fields:
            o = f.observation
            if o.section != "nutrition" or o.nutrient not in ("energy", *MACROS, "sugar"):
                continue
            if (o.basis != "per_100g" or o.nutrient in rows or f.origin == "user_edit"
                    or o.unit != ("kJ" if o.nutrient == "energy" else "g") or o.amount is None):
                return None
            rows[o.nutrient] = f
        if not {"energy", *MACROS, "sugar"} <= rows.keys():
            return None
        pid = label.product_id
        energy = rows["energy"].observation
        if energy.nrv_percent is None:
            return None
        base = next((c for c in self.allowed if "LG_READ_ENERGY" in c.evidence[0].rule_ids
                     and rows["energy"].field_id in c.evidence[0].field_ids), None)
        split = next((c for c in self.allowed if "LG_ENERGY_SPLIT" in c.evidence[0].rule_ids), None)
        if not base or not split or any(w in base.text for w in ("不一致", "不适用", "核对")):
            return None
        parts = energy_split(label, self.result.product_reports[0].nutrition_values, run.knowledge)
        if not parts or parts.main not in MACROS:
            return None
        kcal = display_number(exact(energy.amount) / exact("4.184"), "kcal")
        carb, sugar = rows["carbohydrate"], rows["sugar"]
        first = base.model_copy(update={"text":
            f"每100克热量为{energy.amount}千焦（{kcal}千卡），占营养素参考值的{energy.nrv_percent}%。"
            "减脂期间可以按实际吃的份量折算热量，再计入全天总摄入量。"})
        main_name = {"carbohydrate": "碳水化合物", "protein": "蛋白质", "fat": "脂肪"}[parts.main]
        second = split.model_copy(update={"text":
            f"{main_name}贡献最多，约占三项估算供能总量的{parts.percent(parts.main)}%。估算可能与标签略有差异。"})
        third = statement(f"每100克含碳水化合物{carb.observation.amount}克，糖{sugar.observation.amount}克。",
                          pid, [carb.field_id, sugar.field_id], ["LG_NORMALIZE"])
        summary = [first, second, third]
        return summary if all(self.claim_error(c) is None for c in summary) else None

    def with_energy_fallback(self):
        """Use current deterministic facts only. Never restore rejected prose."""
        # An empty verified subset is a decision, not a missing model response.
        # A failed correction must not replace, reorder or augment that subset.
        if self.draft_seen or self.accepted.claims or self.accepted.clarifications:
            return self.accepted
        if not self.run.context.matches_snapshot(self.run.req.labels, self.run.req.profiles):
            raise DomainError("Changed request snapshot")
        summary = self._weight_summary()
        if summary:
            return self.accepted.model_copy(update={"claims": summary})

        # A missing draft can use a current, unambiguous energy reading. Do not
        # pair one serving or unit with a breakdown from a different field.
        readings = [c for c in self.allowed if len(c.evidence) == 1
                    and "LG_READ_ENERGY" in c.evidence[0].rule_ids
                    and c.evidence[0].field_ids and self.claim_error(c) is None]
        if len(readings) != 1:
            return self.accepted
        energy = readings[0]
        if self.run.structure:
            field = energy.evidence[0].field_ids[0]
            split = next((c for c in self.allowed if len(c.evidence) == 1
                          and "LG_ENERGY_SPLIT" in c.evidence[0].rule_ids
                          and field in c.evidence[0].field_ids and self.claim_error(c) is None), None)
            if split:
                readings.append(split)
        return self.accepted.model_copy(update={"claims": readings})

    def options(self):
        # Limit prompt size, not the verifier's evidence universe.
        return dict(label_versions=self.result.label_versions, claims=self.allowed[:20],
                    clarifications=self.questions)

    def claim_error(self, claim):
        for ref in claim.evidence:
            if not ref.field_ids and not ref.rule_ids:
                return "empty_evidence"
            if ref.product_id not in self.fields or not set(ref.field_ids) <= self.fields[ref.product_id]:
                return "field_binding"
            if not set(ref.rule_ids) <= self.rules:
                return "unknown_rule"
        # A canonical statement already has a deterministic proof. Other wordings
        # must independently reduce to supported propositions, not a bag of numbers.
        matching = [c for c in self.allowed if c.text == claim.text]
        if matching:
            if claim in matching:
                return None
            # Equivalent field/rule ordering is safe, never a substituted binding.
            def binding(c):
                return [(e.product_id, sorted(e.field_ids), sorted(e.rule_ids)) for e in c.evidence]
            if any(binding(c)==binding(claim) for c in matching):
                return None
            return "inapplicable_evidence"
        return verified_language(self.run, self.result, self.allowed, claim)

    def verify(self, reply, correction=False):
        start = monotonic()
        run = self.run
        run.budget.remaining()
        self.draft_seen = True
        run.messages.append({"role": "assistant", "content": reply.text})
        errors = []
        self.issues = []
        if not correction:
            self.accepted = GenerationDraft(claims=[], clarifications=[])
        if not run.context.matches_snapshot(run.req.labels, run.req.profiles):
            raise DomainError("Changed request snapshot")
        if not run.checks_ready:
            errors.append("missing_checks")
        try:
            raw = strict_json(reply.text)
            schema = validator("GenerationDraft")
            positions = {"claims": [], "clarifications": []}
            # Do not rescue content from an invalid envelope or an oversized list.
            if isinstance(raw,dict) and all(isinstance(raw.get(k),list) and len(raw[k])<=20 for k in positions):
                empty = dict(raw, claims=[], clarifications=[])
                schema.validate(empty)
                for key, indices in positions.items():
                    valid = []
                    for index, item in enumerate(raw[key], 1):
                        single = dict(empty, **{key:[item]})
                        try:
                            schema.validate(single)
                            GenerationDraft.model_validate(single)
                        except (ValueError, SchemaError):
                            errors.append("invalid_draft")
                            self.issues.append({key[:-1]: index, "category": "invalid_draft"})
                        else:
                            valid.append(item)
                            indices.append(index)
                    raw[key] = valid
            schema.validate(raw)
            draft = GenerationDraft.model_validate(raw)
        except (ValueError, SchemaError, RecursionError):
            record(run.trace, "fallback", "invalid_draft", start, "error")
            errors.append("invalid_draft")
        else:
            for position, claim in zip(positions["claims"], draft.claims):
                reason = self.claim_error(claim)
                if reason:
                    errors.append(reason)
                    self.issues.append({"claim": position, "category": reason})
                elif claim not in self.accepted.claims and len(self.accepted.claims) < 20:
                    self.accepted.claims.append(claim)
            for position, q in zip(positions["clarifications"], draft.clarifications):
                if q not in self.questions:
                    errors.append("unsupported_clarification")
                    self.issues.append({"clarification": position, "category": "unsupported_clarification"})
                elif q not in self.accepted.clarifications and len(self.accepted.clarifications) < 20:
                    self.accepted.clarifications.append(q)
            # Give the existing single correction a chance when the model
            # silently skips a supported allergy warning. Never insert one here.
            if (not errors and getattr(run, "allergy_only", False)
                    and any(not any(c.text == option.text for c in self.accepted.claims)
                            for option in getattr(self, "allergy_options", ()))):
                errors.append("missing_allergy_answer")
            if correction and not draft.claims and not draft.clarifications:
                errors.append("empty_correction")
        errors = list(dict.fromkeys(errors))
        record(run.trace, "verify", "reverify" if correction else "verify", start,
               "error" if errors else "ok", detail=(",".join(errors) + (";" + ",".join(str(i.get("claim", "q")) + "=" + i["category"] for i in self.issues) if self.issues else ""))[:300] or None)
        return errors
