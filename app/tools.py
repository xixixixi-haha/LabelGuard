"""Request-scoped deterministic tools. Only the four registered methods are callable by name."""

from collections import Counter
from types import MappingProxyType

from app.contracts import (
    Claim, CompareArgs, Comparison, EvidenceRef, LookupArgs, MemberSummary,
    NormalizeArgs, ProfileContext, ProfileReport, ScreenArgs,
)
from app.ingredient_rules import entries, lookup, screen_item
from app.knowledge import KnowledgeRepository, normalize_term
from app.label_validation import DomainError, validate_label
from app.nutrition import BASIS, differences, display_number, display_value, nutrition_values


TOOL_ARGS = MappingProxyType({
    "lookup_ingredients": LookupArgs,
    "normalize_nutrition": NormalizeArgs,
    "screen_profile": ScreenArgs,
    "compare_products": CompareArgs,
})


class RequestContext:
    """Snapshot validated input. Create a new context for each request/revision."""

    def __init__(self, labels, profiles=(), knowledge=None, *, require_declarations=False):
        self._require_declarations = require_declarations
        self._kb = KnowledgeRepository() if knowledge is None else knowledge
        self._labels = {}
        self._profiles = {}
        for raw in labels:
            label = validate_label(raw)
            if label.product_id in self._labels or len(self._labels) >= 2:
                raise DomainError("Duplicate or excess product")
            self._labels[label.product_id] = label
        if not self._labels:
            raise DomainError("Missing product")
        approved = {option["id"] for option in self._kb.nutrition_options}
        for raw in profiles:
            profile = ProfileContext.model_validate(raw.model_dump() if isinstance(raw, ProfileContext) else raw)
            if profile.profile_id in self._profiles or len(self._profiles) >= 5:
                raise DomainError("Duplicate or excess profile")
            for focus in profile.allergen_focus:
                self._kb.rules_for_allergen(focus)
            if not set(profile.nutrition_focus) <= approved:
                raise DomainError("Unsupported nutrient focus")
            if any(not normalize_term(word) for word in profile.ingredient_focus):
                raise DomainError("Empty ingredient focus")
            self._profiles[profile.profile_id] = profile

    def matches_snapshot(self, labels, profiles):
        return list(self._labels.values()) == labels and list(self._profiles.values()) == profiles

    def invoke(self, name, arguments):
        if name not in TOOL_ARGS:
            raise DomainError("Unregistered tool")
        args = TOOL_ARGS[name].model_validate(arguments)
        return getattr(self, name)(**args.model_dump())

    def _label(self, product_id):
        if product_id not in self._labels:
            raise DomainError("Product outside current request")
        return self._labels[product_id]

    def _profile(self, profile_id):
        if profile_id not in self._profiles:
            raise DomainError("Profile outside current request")
        return self._profiles[profile_id]

    def _check_refs(self, label, fields, rules):
        if not set(fields) <= {field.field_id for field in label.fields}:
            raise DomainError("Field outside current product")
        for rule_id in rules:
            self._kb.get_rule(rule_id)

    def lookup_ingredients(self, product_id, query):
        args = LookupArgs(product_id=product_id, query=query)
        label = self._label(args.product_id)
        values = lookup(label, args.query, self._kb)
        for value in values:
            self._check_refs(label, [value.field_id], value.rule_ids)
        return values

    def unclear_sections(self, product_id):
        label = self._label(product_id)
        rows = list(entries(label, self._kb))
        unclear = {entry.field.observation.section for entry in rows if entry.broken or not entry.terms}
        if not any(entry.field.observation.section == "declarations"
                   and entry.polarity in {"contains", "may_contain"}
                   and any(self._kb.match_term(term) for term in entry.terms) for entry in rows):
            unclear.add("declarations")
        return unclear

    def normalize_nutrition(self, product_id):
        args = NormalizeArgs(product_id=product_id)
        label = self._label(args.product_id)
        values = nutrition_values(label, self._kb)
        for value in values:
            self._check_refs(label, [value.field_id], value.rule_ids)
        return values

    def screen_profile(self, product_id, profile_id):
        args = ScreenArgs(product_id=product_id, profile_id=profile_id)
        label, profile = self._label(args.product_id), self._profile(args.profile_id)
        items = list(entries(label, self._kb))
        screening = []
        for allergen, focuses in ((True, profile.allergen_focus), (False, profile.ingredient_focus)):
            for focus in dict.fromkeys(focuses):
                result = screen_item(label, items, focus, allergen, self._kb,
                                     require_declarations=self._require_declarations)
                self._check_refs(label, result.field_ids, result.rule_ids)
                screening.append(result)
        nutrition_ids = [f.field_id for focus in dict.fromkeys(profile.nutrition_focus)
                         for f in label.fields if f.observation.nutrient == focus]
        return ProfileReport(product_id=product_id, profile_id=profile_id, screening=screening,
                             nutrition_field_ids=nutrition_ids)

    def _evidence(self, label, field_ids, rules):
        self._check_refs(label, field_ids, rules)
        if not field_ids and not rules:
            raise DomainError("Empty evidence")
        return EvidenceRef(product_id=label.product_id, field_ids=field_ids, rule_ids=rules)

    def _member(self, a, b, profile_id, numeric_claims):
        profile = self._profile(profile_id)
        claims = []
        for label in (a, b):
            report = self.screen_profile(label.product_id, profile_id)
            if not report.screening:
                continue
            counts = Counter(item.status for item in report.screening)
            names = {"detected": "检出冲突", "potential": "潜在风险", "unknown": "无法判断",
                     "not_detected": "暂未检出（不代表安全）"}
            summary = "、".join(f"{names[key]} {count} 项" for key, count in counts.items())
            ids = list(dict.fromkeys(fid for item in report.screening for fid in item.field_ids))
            refs = list(dict.fromkeys(rule for item in report.screening for rule in item.rule_ids))
            evidence = [self._evidence(label, ids, refs[i:i + 30]) for i in range(0, len(refs), 30)]
            claims.append(Claim(text=f"商品 {label.product_id} 的关注项中，{summary}。", evidence=evidence))
        claims.extend(numeric_claims[n] for n in dict.fromkeys(profile.nutrition_focus) if n in numeric_claims)
        return MemberSummary(profile_id=profile_id, claims=claims)

    def _compare(self, a_id, b_id, profiles):
        a, b = self._label(a_id), self._label(b_id)
        if a_id == b_id:
            raise DomainError("Comparison requires distinct products")
        focuses = [n for pid in profiles for n in self._profile(pid).nutrition_focus]
        rows = list(differences(a, b, self._kb, focuses))
        names = {item["id"]: item["label"] for item in self._kb.nutrition_options}
        claims = {}
        for row in rows:
            name = names.get(row.nutrient, "其他营养项目")
            if row.status == "comparable":
                delta = display_number(row.delta_b_minus_a, row.unit)
                for places in range(14):
                    av, bv = (display_value(v, row.unit, row.basis, row.nutrient, self._kb, places)
                              for v in (row.value_a, row.value_b))
                    if av.lstrip("约") != bv.lstrip("约") or not row.delta_b_minus_a:
                        break
                direction = "两者相同" if not row.delta_b_minus_a else (
                    "B 更高" if row.delta_b_minus_a > 0 else "B 更低")
                text = (f"按{BASIS[row.basis]}比较{name}，A 为{av} {row.unit}，B 为{bv} {row.unit}。"
                        f"{direction}（B − A 为{delta} {row.unit}）。")
            else:
                text = f"{name}无法比较，{row.note}。"
            evidence = [self._evidence(label, [fid], ["LG_NORMALIZE", "LG_COMPARE"])
                        for label, fid in ((a, row.field_a_id), (b, row.field_b_id)) if fid is not None]
            if evidence:
                claims[row.nutrient] = Claim(text=text, evidence=evidence)
        return Comparison(product_a_id=a_id, product_b_id=b_id, differences=rows,
                          claims=list(claims.values()),
                          member_summaries=[self._member(a, b, pid, claims) for pid in profiles])

    def compare_products(self, product_a_id, product_b_id, profile_id):
        args = CompareArgs(product_a_id=product_a_id, product_b_id=product_b_id, profile_id=profile_id)
        return self._compare(args.product_a_id, args.product_b_id, [] if profile_id is None else [profile_id])

    def family_summary(self, product_a_id, product_b_id):
        args = CompareArgs(product_a_id=product_a_id, product_b_id=product_b_id, profile_id=None)
        if len(self._profiles) < 2:
            raise DomainError("Family comparison requires at least two profiles")
        return self._compare(args.product_a_id, args.product_b_id, list(self._profiles))
