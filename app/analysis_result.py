"""Assemble deterministic reports, then publish only verified draft items."""

from fastapi.responses import JSONResponse

from app.contracts import AnalysisResult, Clarification, LabelVersion, ProductReport
from app.text_protocol import validator


NOTICE = (
    "本工具仅依据上传或手动更正的食品标签及有限知识库辅助筛查，不是检测、医疗或监管合规工具。"
    "标签缺失、识别错误及未标示的交叉接触均可能影响结果；暂未检出不代表安全。"
    "请核对实际包装及厂商信息，涉及个人食物过敏、疾病或用药问题请咨询合格专业人员。"
)
REGIONS = {
    "ingredients": "完整配料表及相关子配料来源",
    "declarations": "配料表附近的致敏及可能含有声明",
    "nutrition": "营养成分表的数值、单位、计量基准及每份量",
    "name": "包装正面的商品名称，确认图片属于同一商品",
    "other": "包装上的冲突信息，确认图片属于同一商品",
}


def clarify(run, label, report, profiles):
    observations = {f.field_id: f.observation for f in label.fields}
    sections = {o.section for o in observations.values()}
    unclear = run.context.unclear_sections(label.product_id)
    for section in ("ingredients", "declarations", "nutrition"):
        if getattr(label.sections, section) != "readable" or section not in sections:
            unclear.add(section)
    unclear.update(i.section for i in label.issues if i.section != "other" or i.code == "conflict")
    for profile in profiles:
        for item in profile.screening:
            if item.status == "unknown":
                unclear.update(observations[f].section for f in item.field_ids)
    regions = REGIONS.copy()
    if run.term:
        unclear &= {"ingredients", "name", "other"}
    else:
        if any(v.value_status == "unavailable" for v in report.nutrition_values):
            unclear.add("nutrition")
        if any(o.basis == "per_serving" and (not o.serving_amount or not o.serving_unit)
               for o in observations.values()):
            unclear.add("nutrition")
        focus = {n for p in run.req.profiles for n in p.nutrition_focus}
        question = run.req.question or ""
        options = sorted(run.knowledge.nutrition_options, key=lambda o: -len(o["label"]))
        for option in options:
            if option["label"] in question:
                focus.add(option["id"])
                question = question.replace(option["label"], "")
        missing = focus - {o.nutrient for o in observations.values()}
        if missing:
            unclear.add("nutrition")
            names = "、".join(o["label"] for o in options if o["id"] in missing)
            regions["nutrition"] = f"营养成分表，确认是否标有{names}及其计量基准"
    return [Clarification(product_id=label.product_id, section=s,
                          question=f"请核对或补拍商品 {label.product_id} 的{region}。")
            for s, region in regions.items() if s in unclear]


def reports(run):
    req = run.req
    products, profiles, questions, versions = [], [], [], []
    for label in req.labels:
        run.budget.remaining()
        pid = label.product_id
        versions.append(LabelVersion(product_id=pid, revision=label.revision))
        notes, values, members = {}, [], {}
        for (name, params), result in run.facts.items():
            args = dict(params)
            if args.get("product_id") != pid:
                continue
            if name == "lookup_ingredients":
                for note in result:
                    if args["query"] == run.term or note.field_id not in notes:
                        notes[note.field_id] = note
            elif name == "normalize_nutrition":
                values = result
            elif name == "screen_profile":
                if (result.product_id, result.profile_id) != (pid, args["profile_id"]):
                    raise ValueError("Misbound profile")
                members[result.profile_id] = result
        report = ProductReport(product_id=pid, ingredient_notes=list(notes.values()), nutrition_values=values)
        products.append(report)
        profiles.extend(members[m] for m in run.members if m in members)
        questions.extend(clarify(run, label, report, members.values()))

    comparison = run.family or run.facts.get(run.comparison_key)
    expected = [] if req.mode == "family" and run.family is None else run.members
    if comparison and ([comparison.product_a_id, comparison.product_b_id] != run.products
                       or [m.profile_id for m in comparison.member_summaries] != expected):
        raise ValueError("Misbound comparison")
    return AnalysisResult(
        request_id=req.request_id, task=req.task, mode=req.mode, label_versions=versions,
        status="partial", product_reports=products,
        profile_reports=profiles, comparison=comparison, claims=[], clarifications=questions,
        notice=NOTICE, trace=[],
    )


def result_status(run, result, degraded):
    if not any(label.fields for label in run.req.labels):
        return "needs_input"
    if degraded or run.missing or run.failed or result.clarifications:
        return "partial"
    if any(i.status == "unknown" for p in result.profile_reports for i in p.screening):
        return "partial"
    if result.comparison and any(d.status == "unavailable" for d in result.comparison.differences):
        return "partial"
    if run.term and not any(n.rule_ids for p in result.product_reports for n in p.ingredient_notes):
        return "partial"
    if run.req.task == "follow_up" and not result.claims:
        return "partial"
    return "complete"


def assemble(run, result, draft, degraded):
    # A verified, more concise question can replace only the same product/region.
    questions = {(q.product_id, q.section): q for q in result.clarifications}
    questions.update({(q.product_id, q.section): q for q in draft.clarifications})
    result.clarifications = list(questions.values())
    result.claims = draft.claims
    result.status = result_status(run, result, degraded)
    result.trace = run.trace
    payload = result.model_dump(mode="json")
    AnalysisResult.model_validate(payload)
    validator("AnalysisResult").validate(payload)
    return JSONResponse(payload)
