"""Exact rational arithmetic on the decimal values supplied by the current Label."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
import math
import re
from unicodedata import normalize

from app.contracts import Difference, Field, NutritionValue
from app.label_validation import DomainError


BASIS = {"per_100g": "每100 g", "per_100ml": "每100 mL", "per_serving": "每份"}
INEXACT = re.compile(r"[<>≤≥~≈…?]|\.{3}|小于|大于|不超过|不少于|约|截断|\d\s*(?:mg|g|kJ)?\s*[-—–至]\s*\d")
OUTSIDE = re.compile(
    r"保健食品|特殊膳食|婴幼儿配方|非普通食品|境外标准|国外标准|欧盟标准|美国标准|"
    r"非适用标准|不适用.{0,12}标准|其他版本|GB\s*(?:28050|7718)\s*[-—–]\s*(?!2011)\d{4}", re.I
)


def exact(value):
    return Fraction(Decimal(str(value)))


def number(value):
    if value.denominator == 1:
        return value.numerator
    result = float(value)
    if not math.isfinite(result) or (value and not result):
        raise DomainError("Value outside JSON numeric range")
    return result


def display_number(value, unit, limits=(), *, minimum=0):
    """Display only. Retain the side of every applicable decision boundary."""
    v = exact(value) if not isinstance(value, Fraction) else value
    digits = max(minimum, 1 if unit == "g" else 0)
    for places in range(digits, 13):
        rounded = round(v, places)
        if (v and not rounded) or any((v - t) * (rounded - t) <= 0 and v != t for t in limits):
            continue
        scaled = abs(int(rounded * 10**places))
        integral, tail = divmod(scaled, 10**places)
        text = str(integral) + (("." + str(tail).zfill(places)).rstrip("0").rstrip(".") if places else "")
        return ("约" if rounded != v else "") + ("-" if rounded < 0 else "") + text
    return str(float(v))


def display_value(value, unit, basis, nutrient, kb, minimum=0):
    limits = [exact(limit["value"]) for rid in kb.rule_ids
              if (rule := kb.get_rule(rid))["kind"] == "threshold"
              and rule["nutrient"] == nutrient for limit in rule["limits"]
              if limit["basis"] == basis]
    return display_number(value, unit, limits, minimum=minimum)


def outside_scope(label):
    evidence = [label.name or ""]
    evidence.extend(f.observation.text for f in label.fields if f.observation.section != "ingredients")
    evidence.extend(i.message for i in label.issues if i.section in {"nutrition", "other", "name"})
    return any(OUTSIDE.search(normalize("NFKC", text)) for text in evidence)


@dataclass
class Row:
    field: Field
    basis: str
    unit: str | None
    value: Fraction | None = None
    original: Fraction | None = None
    tolerance: Fraction = Fraction(0)
    reason: str = ""

    @property
    def nutrient(self):
        return self.field.observation.nutrient

    @property
    def converted(self):
        return self.basis != self.field.observation.basis


def parse_row(field, units, scale):
    obs = field.observation
    unit = units.get(obs.nutrient)
    row = Row(field, obs.basis, unit)
    if obs.amount is None or not obs.unit or obs.basis not in BASIS:
        row.reason = "缺少数值、单位或明确基准"
    elif INEXACT.search(normalize("NFKC", obs.text)):
        row.reason = "范围、非精确值或截断"
    elif not unit or (obs.unit != unit and {obs.unit, unit} != {"mg", "g"}):
        row.reason = "项目或单位不支持"
    if row.reason:
        return row
    factor = Fraction(1)
    if obs.unit != unit:
        factor = Fraction(scale) if unit == "mg" else Fraction(1, scale)
    row.original = exact(obs.amount) * factor
    if obs.basis == "per_serving" and obs.serving_amount and obs.serving_unit:
        factor *= 100 / exact(obs.serving_amount)
        row.basis = "per_100g" if obs.serving_unit == "g" else "per_100ml"
    row.value = exact(obs.amount) * factor
    # Half the last printed place, only for checking direct vs serving rounding.
    precision = Decimal(str(obs.amount)).as_tuple().exponent
    for token in re.findall(r"(\d+(?:\.\d+)?)\s*" + re.escape(obs.unit) + r"(?![a-zA-Z])", obs.text):
        if exact(token) == exact(obs.amount):
            precision = Decimal(token).as_tuple().exponent
            break
    row.tolerance = factor * Fraction(10) ** precision / 2
    return row


def normalized_rows(label, kb):
    units = {r["nutrient"]: r["unit"] for r in map(kb.get_rule, kb.rule_ids) if r["kind"] == "nrv"}
    scale = kb.get_rule("LG_NORMALIZE")["mass_mg_per_g"]
    rows = [parse_row(f, units, scale) for f in label.fields if f.observation.section == "nutrition"]
    groups = defaultdict(list)
    for row in rows:
        if row.value is not None:
            groups[row.nutrient, row.basis].append(row)
    for group in groups.values():
        for a, b in combinations(group, 2):
            tolerance = a.tolerance + b.tolerance if a.converted != b.converted else 0
            if abs(a.value - b.value) > tolerance:
                a.reason = b.reason = "同项同基准数值冲突，请核对"
    for issue in label.issues:
        if issue.section == "name" and issue.code == "conflict":
            for row in rows:
                row.reason = "商品身份冲突，请核对"
        if issue.section != "nutrition" or issue.code not in {"conflict", "unclear", "missing_unit", "unsupported"}:
            continue
        affected = [r for r in rows if not issue.source_ids or
                    set(issue.source_ids).intersection(r.field.observation.source_ids)]
        if issue.code == "unsupported" and OUTSIDE.search(issue.message):
            continue
        # A localized missing value or conflicting pair does not invalidate all
        # unrelated rows on the same photograph.
        if (issue.code == "conflict" and issue.message == "同一营养项目与基准存在不一致记录，请核对。"
                and any("冲突" in r.reason for r in affected)):
            continue
        if (issue.code == "unclear" and issue.message == "营养类型、数值、单位或基准不完整，请核对原表。"
                and any(r.reason for r in affected)):
            continue
        for row in affected:
            row.reason = "营养字段存在未解决的问题，请核对"
    return rows


def energy_ratio(row, rows):
    for energy in sorted(rows, key=lambda r: r.converted):
        if energy.nutrient != "energy" or energy.reason or not energy.value:
            continue
        a, b = row.field.observation, energy.field.observation
        if a.basis == b.basis == "per_serving":
            if (a.serving_amount, a.serving_unit) != (b.serving_amount, b.serving_unit):
                continue
            if not a.serving_amount and not set(a.source_ids).intersection(b.source_ids):
                continue
        if row.basis == energy.basis:
            return row.value * 420 / energy.value
    return None


def threshold_note(row, rows, rules):
    values = {row.basis: row.value}
    if row.nutrient == "protein":
        values["per_420kj"] = energy_ratio(row, rows)
    checked, passed = [], []
    for rule in rules:
        for limit in rule["limits"]:
            value = values.get(limit["basis"])
            if value is None:
                continue
            checked.append(rule["rule_id"])
            bound = exact(limit["value"])
            if (value <= bound if limit["operator"] == "lte" else value >= bound):
                # Rank by the strictest satisfied limit within each basis.
                rank = bound if limit["operator"] == "gte" else -bound
                if row.nutrient == "protein":
                    rank = max(x["nrv_percent"] for x in rule["limits"])
                passed.append((rank, rule, limit["basis"]))
    if passed:
        _, rule, basis = max(passed, key=lambda match: match[0])
        prefix = "每420 kJ" if basis == "per_420kj" else BASIS[basis]
        return f"{prefix}达到{rule['label']}参考条件。", [rule["rule_id"]]
    if checked:
        message = "所核对口径未达到参考条件。"
        if row.nutrient == "protein":
            message += "其他适用条件未核对。"
        return message, list(dict.fromkeys(checked))
    return "", []


def nutrition_values(label, kb):
    rows = normalized_rows(label, kb)
    excluded = outside_scope(label)
    nrv, limits = {}, defaultdict(list)
    for rule in map(kb.get_rule, kb.rule_ids):
        if rule["kind"] == "nrv":
            nrv[rule["nutrient"]] = rule
        elif rule["kind"] == "threshold":
            limits[rule["nutrient"]].append(rule)
    output = []
    for row in rows:
        obs = row.field.observation
        refs = ["LG_NORMALIZE"]
        if row.reason:
            note = row.reason + "。"
        else:
            shown = display_value(row.value, row.unit, row.basis, row.nutrient, kb)
            note = f"{BASIS[row.basis]}为{shown} {row.unit}。"
            if row.converted:
                note += "按标示份量换算。"
            if row.basis == "per_serving":
                note += "缺少明确份量，保留每份值。"
            if excluded:
                note += "标准或食品适用范围不符，仅保留标签数值。"
            else:
                note += "GB 28050—2011参考口径。"
                ref = nrv[row.nutrient]
                refs.append(ref["rule_id"])
                if ref["value"] is None:
                    note += "糖无2011版 NRV。"
                else:
                    denominator = ref["value"]
                    percent = row.value * 100 / denominator
                    note += f"NRV {round(percent)}%。"
                    if ref["reference_kind"] == "upper_bound":
                        note += f"参考上限≤{denominator} {row.unit}。"
                    if obs.nrv_percent is not None and abs(exact(obs.nrv_percent) - row.original * 100 / denominator) > Fraction(1, 2):
                        note += "原标签 NRV% 与计算结果不一致，请核对。"
                detail, matched = threshold_note(row, rows, limits[row.nutrient])
                refs.extend(matched)
                note += detail
        if row.nutrient == "carbohydrate" and not any(r.nutrient == "sugar" for r in rows):
            note += "标签未提供糖数值。"
        if row.field.origin == "user_edit":
            note += "采用用户更正或录入信息。"
        output.append(NutritionValue(field_id=row.field.field_id, nutrient=row.nutrient,
                                     value=None if row.reason else number(row.value), unit=row.unit,
                                     basis=row.basis, value_status="unavailable" if row.reason else "available",
                                     reference_note=note, rule_ids=refs))
    return output


def differences(a, b, kb, focuses):
    left, right = normalized_rows(a, kb), normalized_rows(b, kb)
    nutrients = dict.fromkeys([*focuses, *(r.nutrient for r in left + right)])
    for nutrient in nutrients:
        aa = sorted((r for r in left if r.nutrient == nutrient), key=lambda r: r.converted)
        bb = sorted((r for r in right if r.nutrient == nutrient), key=lambda r: r.converted)
        for basis in ("per_100g", "per_100ml"):
            x = next((r for r in aa if not r.reason and r.basis == basis), None)
            y = next((r for r in bb if not r.reason and r.basis == basis), None)
            if x and y and x.unit == y.unit:
                yield Difference(nutrient=nutrient, field_a_id=x.field.field_id, field_b_id=y.field.field_id,
                                 basis=basis, unit=x.unit, value_a=number(x.value), value_b=number(y.value),
                                 delta_b_minus_a=number(y.value - x.value), status="comparable", note=None)
                break
        else:
            reason = "缺少相应营养字段" if not aa or not bb else "没有可靠的共同基准或明确份量"
            if nutrient == "other":
                reason = "其他营养项目无法确认是同一项"
            elif aa and bb:
                reason = next((r.reason for r in aa + bb if r.reason), reason)
            yield Difference(nutrient=nutrient, field_a_id=aa[0].field.field_id if aa else None,
                             field_b_id=bb[0].field.field_id if bb else None, basis="unknown", unit=None,
                             value_a=None, value_b=None, delta_b_minus_a=None, status="unavailable", note=reason)


# Per-request derived readings. No new HTTP field or provider-side arithmetic.
MACROS = ("carbohydrate", "fat", "protein")
SPECIAL = re.compile("糖醇|赤藓糖|木糖醇|麦芽糖醇|山梨醇|甘露醇|异麦芽酮糖醇|乳糖醇|乙醇|酒精|有机酸|柠檬酸|乳酸(?!菌)|膳食纤维|菊粉|低聚糖|抗性糊精|阿洛酮糖|polyol|alcohol|fiber|fibre|erythritol", re.I)


@dataclass(frozen=True)
class EnergySplit:
    basis: str
    fields: tuple
    parts: dict
    main: str | None

    def percent(self, key):
        return round(self.parts[key] * 100 / sum(self.parts.values()))


def energy_split(label, values, kb):
    """Only reconcile complete, unambiguous macro profiles with declared energy."""
    if outside_scope(label) or any(SPECIAL.search(f.observation.text) or
            f.observation.nutrient in {"fiber", "other"} for f in label.fields):
        return None
    available = {v.field_id for v in values if v.value_status == "available"}
    rows = sorted(normalized_rows(label, kb), key=lambda r: r.converted)
    factors = kb.get_rule("LG_ENERGY_SPLIT")["factors"]
    for basis in ("per_100g", "per_100ml"):
        chosen = {}
        for r in rows:
            if r.basis == basis and not r.reason and r.field.field_id in available:
                chosen.setdefault(r.nutrient, r)
        if not all(k in chosen for k in (*MACROS, "energy")):
            continue
        for child, parent in (("sugar","carbohydrate"), ("saturated_fat","fat")):
            if child in chosen and chosen[child].value > chosen[parent].value:
                return None
        energy = chosen["energy"]
        parts = {k: chosen[k].value * factors[k] for k in MACROS}
        errors = {k: chosen[k].tolerance * factors[k] for k in MACROS}
        total = sum(parts.values())
        if not energy.value or not total or abs(total-energy.value) > sum(errors.values()) + energy.tolerance:
            return None
        largest = max(parts, key=parts.get)
        if any(parts[largest]-errors[largest] <= parts[k]+errors[k] for k in MACROS if k != largest):
            largest = None
        return EnergySplit(basis, tuple(chosen[k].field.field_id for k in ("energy", *MACROS)), parts, largest)
    return None


def normalized_amount(value, observation):
    """Reconstruct the verified conversion without round-tripping its JSON float."""
    amount = exact(observation.amount)
    if value.unit != observation.unit:
        amount *= 1000 if value.unit=="mg" else Fraction(1,1000)
    if value.basis != observation.basis:
        amount *= 100 / exact(observation.serving_amount)
    return amount


def consumed(question, value, observation):
    """A single unambiguous amount in the current question, never net weight."""
    q = normalize("NFKC", question or "")
    if re.search(r"没有吃|没吃|不吃|不喝|没喝|净含量|包装|一袋|一包|建议|应该|每天|每餐|最多|至少|[~至到–—-]|不超过", q):
        return None
    hits = re.findall(r"(?:吃|喝|食用|摄入)(?:了|掉|下|完|约|大约|了约)?\s*(\d{1,6}(?:\.\d{1,3})?)\s*(毫升|克|ml|g)(?![a-zA-Z])", q, re.I)
    if len(hits) != 1 or len(re.findall(r"\d+(?:\.\d+)?", q)) != 1:
        return None
    amount, unit = hits[0]
    unit = "g" if unit.lower() in {"g","克"} else "mL"
    if not exact(amount) or value.basis != ("per_100g" if unit=="g" else "per_100ml"):
        return None
    return amount, unit, normalized_amount(value, observation) * exact(amount) / 100
