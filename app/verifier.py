"""Request-scoped semantic allowlist derived solely from deterministic tool facts."""

from time import monotonic

from jsonschema import ValidationError as SchemaError

from app.analysis_result import reports
from app.contracts import Claim, EvidenceRef, GenerationDraft
from app.ingredient_rules import entries, unreliable
from app.knowledge import normalize_term
from app.label_validation import DomainError, strict_json
from app.nutrition import BASIS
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
        fields = {f.field_id: f for f in label.fields}
        for value in product.nutrition_values:
            if value.value_status != "available" or value.nutrient not in names:
                continue
            source = "按用户更正或录入信息，" if fields[value.field_id].origin == "user_edit" else ""
            text = (f"{source}商品 {pid} {BASIS[value.basis]}的{names[value.nutrient]}含量为 "
                    f"{value.value} {value.unit}。")
            if "LG_NORMALIZE" in value.rule_ids:
                yield statement(text, pid, [value.field_id], ["LG_NORMALIZE"])
        for note in product.ingredient_notes:
            field = fields[note.field_id]
            row = field.observation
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
            names = [o["label"] for o in run.knowledge.nutrition_options
                     if o["label"] in run.req.question]
            self.allowed.sort(key=lambda c: not any(n in c.text for n in names))
        self.questions = list(self.result.clarifications)
        for q in self.result.clarifications:
            self.questions.append(q.model_copy(update={"question": q.question.replace("核对或补拍", "核对")}))
        self.accepted = GenerationDraft(claims=[], clarifications=[])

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
        candidates = [c for c in self.allowed if c.text == claim.text]
        if not candidates:
            return "unsupported_statement"
        if claim not in candidates:
            return "inapplicable_evidence"
        return None

    def verify(self, reply, correction=False):
        start = monotonic()
        run = self.run
        run.budget.remaining()
        run.messages.append({"role": "assistant", "content": reply.text})
        errors = []
        self.accepted = GenerationDraft(claims=[], clarifications=[])
        if not run.context.matches_snapshot(run.req.labels, run.req.profiles):
            raise DomainError("Changed request snapshot")
        if not run.checks_ready:
            errors.append("missing_checks")
        try:
            raw = strict_json(reply.text)
            validator("GenerationDraft").validate(raw)
            draft = GenerationDraft.model_validate(raw)
        except (ValueError, SchemaError, RecursionError):
            record(run.trace, "fallback", "invalid_draft", start, "error")
            errors.append("invalid_draft")
        else:
            for claim in draft.claims:
                reason = self.claim_error(claim)
                if reason:
                    errors.append(reason)
                elif claim not in self.accepted.claims:
                    self.accepted.claims.append(claim)
            for q in draft.clarifications:
                if q not in self.questions:
                    errors.append("unsupported_clarification")
                elif q not in self.accepted.clarifications:
                    self.accepted.clarifications.append(q)
            if correction and not draft.claims and not draft.clarifications:
                errors.append("empty_correction")
        errors = list(dict.fromkeys(errors))
        record(run.trace, "verify", "reverify" if correction else "verify", start,
               "error" if errors else "ok", detail=",".join(errors) or None)
        return errors
