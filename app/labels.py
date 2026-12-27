"""Stateless label conversion, evidence-preserving merge and client edit support."""

import asyncio
from decimal import Decimal
import json
from time import monotonic

from pydantic import TypeAdapter, ValidationError
from starlette.exceptions import HTTPException

from app.contracts import Field, Id, Issue, Label, Observation, Source, TraceEvent, Usage, VisionDraft
from app.label_validation import (
    DomainError, NUTRITION_KEYS, new_id, strict_json, validate_label, validate_refs,
)
from app.model_client import ModelFailure


SECTIONS = ("ingredients", "declarations", "nutrition")


def event(trace, kind, name, started, status="ok", model=None, usage=None):
    trace.append(TraceEvent(
        event_id=new_id("evt_"), kind=kind, name=name, origin="program", status=status,
        duration_ms=max(0, int((monotonic() - started) * 1000)), model=model,
        usage=usage, detail=None,
    ))


def issue(section, code, message, refs=()):
    return Issue(section=section, code=code, message=message, source_ids=list(dict.fromkeys(refs)))


def convert_draft(value, sources):
    draft = VisionDraft.model_validate(value)
    if sum(len(getattr(draft, section)) for section in SECTIONS) > 300:
        raise DomainError("Draft exceeds total field limit")
    allowed = {source.source_id for source in sources}
    fields = []
    issues = list(draft.issues)
    for item in issues:
        validate_refs(item.source_ids, allowed)
    for section in SECTIONS:
        for item in getattr(draft, section):
            validate_refs(item.source_ids, allowed, required=True)
            values = dict.fromkeys(("declaration_kind", *NUTRITION_KEYS))
            values.update(item.model_dump())
            values["section"] = section
            if section == "nutrition":
                values["nutrient"] = values["nutrient"] or "other"
                values["basis"] = values["basis"] or "unknown"
                if item.nutrient is None or item.basis in {None, "unknown"} or item.amount is None or item.unit is None:
                    issues.append(issue(section, "unclear", "营养类型、数值、单位或基准不完整，请核对原表。", item.source_ids))
            fields.append(Field(field_id=new_id("fld_"), origin="image", original_text=item.text,
                                observation=Observation.model_validate(values)))
    sections = draft.sections.model_dump()
    for section in SECTIONS:
        rows = [field for field in fields if field.observation.section == section]
        if not rows:
            sections[section] = "missing"
            if not any(i.section == section and i.code == "missing" for i in issues):
                issues.append(issue(section, "missing", "未取得可核对的标签记录，请补拍或核对。"))
        elif sections[section] == "missing":
            sections[section] = "partial"
        if any(i.section == section and i.code != "missing" for i in issues) and rows:
            sections[section] = "partial"
    return draft.name, fields, sections, unique_issues(issues)


def unique_issues(issues, *, capacity_error=False):
    result = []
    for item in issues:
        if item not in result:
            result.append(item)
    if len(result) > 50:
        if capacity_error:
            raise HTTPException(413)
        raise DomainError("Issue limit exceeded")
    return result


def observation_key(observation):
    return json.dumps(observation.model_dump(exclude={"source_ids"}), sort_keys=True, ensure_ascii=False)


def nutrition_conflicts(fields):
    found = []
    for index, left in enumerate(fields):
        a = left.observation
        if a.section != "nutrition" or a.amount is None or a.unit is None or a.basis == "unknown":
            continue
        for right in fields[index + 1:]:
            b = right.observation
            if (b.section != "nutrition" or b.amount is None or b.unit is None or
                (a.nutrient, a.basis) != (b.nutrient, b.basis) or
                (a.nutrient == "other" and a.name != b.name) or
                (a.basis == "per_serving" and (a.serving_amount, a.serving_unit) != (b.serving_amount, b.serving_unit))):
                continue
            av, bv = Decimal(str(a.amount)), Decimal(str(b.amount))
            au, bu = a.unit, b.unit
            if au in {"g", "mg"} and bu in {"g", "mg"}:
                av *= Decimal("0.001") if au == "mg" else 1
                bv *= Decimal("0.001") if bu == "mg" else 1
                au = bu = "g"
            if au != bu or av != bv or (a.nrv_percent is not None and b.nrv_percent is not None and a.nrv_percent != b.nrv_percent):
                found.append(issue("nutrition", "conflict", "同一营养项目与基准存在不一致记录，请核对。", a.source_ids + b.source_ids))
    return found


def ingredient_conflicts(fields, readable_sources):
    lists = {}
    for field in fields:
        row = field.observation
        if row.section == "ingredients":
            for source in row.source_ids:
                if source in readable_sources:
                    lists.setdefault(source, set()).add((row.name, row.text))
    conflicts = []
    entries = list(lists.items())
    for index, (source_a, values_a) in enumerate(entries):
        for source_b, values_b in entries[index + 1:]:
            if values_a != values_b:
                conflicts.append(issue("ingredients", "conflict", "不同图片的可读配料记录不一致，需核对是否同一商品及完整配料表。", [source_a, source_b]))
    return conflicts


def merge_label(product_id, sources, name, fields, sections, issues, previous=None):
    merged_fields = [f.model_copy(deep=True) for f in previous.fields] if previous else []
    merged_issues = list(previous.issues) if previous else []
    previous_sections = previous.sections.model_dump() if previous else dict.fromkeys(SECTIONS, "missing")
    for field in fields:
        row = field.observation
        exact = next((old for old in merged_fields if observation_key(old.observation) == observation_key(row)), None)
        if exact:
            exact.observation.source_ids = list(dict.fromkeys(exact.observation.source_ids + row.source_ids))
            continue
        corrected = next((old for old in merged_fields if old.origin == "user_edit" and
                          old.observation.section == row.section and old.original_text == row.text), None)
        if corrected:
            merged_issues.append(issue(row.section, "conflict", "新图识别与用户更正不一致，保留两份证据并请核对。",
                                       corrected.observation.source_ids + row.source_ids))
        while field.field_id in {old.field_id for old in merged_fields}:
            field.field_id = new_id("fld_")
        merged_fields.append(field)
    for section in SECTIONS:
        # A readable replacement can fill a missing region, never clear conflicts.
        if sections[section] == "readable":
            merged_issues = [item for item in merged_issues if not (item.section == section and item.code == "missing")]
        old_status = previous_sections[section]
        previous_sections[section] = max((old_status, sections[section]), key={"missing": 0, "partial": 1, "readable": 2}.get)
    readable_sources = set()
    if sections["ingredients"] == "readable":
        readable_sources.update(s.source_id for s in sources)
    if previous and previous.sections.ingredients == "readable":
        readable_sources.update(s.source_id for s in previous.sources)
    merged_issues.extend(issues)
    merged_issues.extend(nutrition_conflicts(merged_fields))
    merged_issues.extend(ingredient_conflicts(merged_fields, readable_sources))
    if previous and previous.name and name and previous.name != name:
        merged_issues.append(issue("name", "conflict", "商品名称不一致，无法确认图片属于同一商品，请核对。",
                                   [s.source_id for s in previous.sources + sources]))
    for item in merged_issues:
        if item.section in SECTIONS:
            previous_sections[item.section] = "partial" if any(f.observation.section == item.section for f in merged_fields) else "missing"
    merged_issues = unique_issues(merged_issues, capacity_error=True)
    if len(merged_fields) > 300:
        raise HTTPException(413)
    payload = dict(product_id=product_id, revision=previous.revision + 1 if previous else 1,
                   name=(previous.name if previous and previous.name else name), sections=previous_sections,
                   sources=[s.model_dump() for s in ((previous.sources if previous else []) + sources)],
                   fields=[f.model_dump() for f in merged_fields], issues=[i.model_dump() for i in merged_issues])
    return validate_label(payload, product_id)


def parse_status(label):
    if not label.fields:
        return "needs_input"
    if label.issues or any(getattr(label.sections, section) != "readable" for section in SECTIONS):
        return "partial"
    return "complete"


async def parse_label_vision(product_id, new_images, previous_label, *, client, settings, deadline, trace=None):
    started = monotonic()
    if started >= deadline:
        raise HTTPException(504)
    trace = trace if trace is not None else []
    TypeAdapter(Id).validate_python(product_id)
    previous = validate_label(previous_label, product_id) if previous_label is not None else None
    if not 1 <= len(new_images) <= 3:
        raise HTTPException(422)
    hashes = {s.sha256 for s in previous.sources} if previous else set()
    occupied = {s.source_id for s in previous.sources} if previous else set()
    images, sources = [], []
    for image in new_images:
        if image.sha256 in hashes:
            event(trace, "reuse", "duplicate_image", started, "skipped")
            continue
        hashes.add(image.sha256)
        source_id = new_id("src_", occupied)
        occupied.add(source_id)
        sources.append(Source(source_id=source_id, sha256=image.sha256))
        images.append((source_id, image))
    if not images:
        event(trace, "reuse", "parse_label_vision", started, "skipped")
        return previous
    if len(hashes) > 6:
        raise HTTPException(413)
    # A caller with a single paid attempt may opt out of both retry paths.
    retry_allowed = getattr(client, "allow_vision_retry", True)
    for attempt in range(2):
        call_started = monotonic()
        timeout = min(settings.vision_timeout_seconds, deadline - call_started)
        if timeout <= 0:
            raise HTTPException(504)
        reply = None
        try:
            async with asyncio.timeout(timeout):
                reply = await client.vision(images, timeout)
            if monotonic() - call_started >= timeout:
                raise TimeoutError
            name, fields, sections, issues = convert_draft(strict_json(reply.text), sources)
            result = merge_label(product_id, sources, name, fields, sections, issues, previous)
            if monotonic() >= deadline:
                raise HTTPException(504)
        except (TimeoutError, ModelFailure) as error:
            event(trace, "model", "parse_label_vision", call_started, "error")
            if retry_allowed and isinstance(error, ModelFailure) and error.retry and attempt == 0:
                continue
            if isinstance(error, ModelFailure) and error.status == 429:
                raise HTTPException(429, detail="provider_rate_limited") from None
            raise HTTPException(error.status if isinstance(error, ModelFailure) else 504) from None
        except (ValueError, ValidationError):
            event(trace, "model", "parse_label_vision", call_started, "error",
                  model=reply.model if reply else None, usage=reply.usage if reply else None)
            if retry_allowed and attempt == 0:
                continue
            raise HTTPException(502) from None
        event(trace, "model", "parse_label_vision", call_started, model=reply.model,
              usage=reply.usage or Usage(input_tokens=None, output_tokens=None, cost=None, currency=None, cost_kind="unavailable"))
        if parse_status(result) != "complete":
            event(trace, "fallback", "incomplete_label", monotonic())
        event(trace, "tool", "parse_label_vision", started)
        return result


def revise_label(previous_label, *, updates=None, additions=(), remove_field_ids=(), resolved_issue_indices=()):
    """Pure helper for later client support, with explicit conservative issue resolution.

    This verifies request-local consistency, not client history or image authenticity.
    Conflict resolution requires explicit changes to implicated evidence and removal
    of the actual deterministic contradiction; unrelated issues are retained.
    """
    previous = validate_label(previous_label)
    updates = updates or {}
    label = previous.model_copy(deep=True)
    known = {f.field_id for f in label.fields}
    if not set(updates) <= known or not set(remove_field_ids) <= known or set(updates) & set(remove_field_ids):
        raise DomainError("Unknown or inconsistent edited field IDs")
    changed = set(remove_field_ids)
    label.fields = [f for f in label.fields if f.field_id not in remove_field_ids]
    for field in label.fields:
        if field.field_id in updates:
            replacement = Observation.model_validate(updates[field.field_id])
            if replacement != field.observation:
                if replacement.source_ids != field.observation.source_ids:
                    raise DomainError("Edits must retain available image sources")
                if field.original_text is None:
                    field.original_text = field.observation.text
                field.observation = replacement
                field.origin = "user_edit"
                changed.add(field.field_id)
    for value in additions:
        observation = Observation.model_validate(value)
        if observation.source_ids:
            raise DomainError("Manual additions must not claim image provenance")
        field_id = new_id("fld_", known)
        known.add(field_id)
        label.fields.append(Field(field_id=field_id, origin="user_edit", original_text=None, observation=observation))
        changed.add(field_id)
    resolved = set(resolved_issue_indices)
    if any(not isinstance(i, int) or not 0 <= i < len(label.issues) for i in resolved):
        raise DomainError("Unknown issue index")
    for index in resolved:
        target = label.issues[index]
        affected = [f for f in label.fields if f.observation.section == target.section and
                    (not target.source_ids or set(target.source_ids) & set(f.observation.source_ids))]
        prior_affected = [f for f in previous.fields if f.observation.section == target.section and
                          (not target.source_ids or set(target.source_ids) & set(f.observation.source_ids))]
        if target.section not in SECTIONS or not affected or not any(f.field_id in changed for f in affected + prior_affected):
            raise DomainError("Issue has no explicit correction")
        if target.code == "conflict":
            deterministic = target.message in {
                "同一营养项目与基准存在不一致记录，请核对。",
                "不同图片的可读配料记录不一致，需核对是否同一商品及完整配料表。",
            }
            if ((not deterministic and any(f.origin != "user_edit" for f in affected)) or
                nutrition_conflicts(affected) or ingredient_conflicts(affected, set(target.source_ids))):
                raise DomainError("Conflict remains unresolved")
        elif target.code in {"missing", "unclear", "missing_unit"}:
            if any(f.origin != "user_edit" for f in affected):
                raise DomainError("Missing region has not been explicitly corrected")
            if target.section == "nutrition" and any(f.observation.amount is None or f.observation.unit is None or f.observation.basis == "unknown" for f in affected):
                raise DomainError("Nutrition remains incomplete")
        else:
            raise DomainError("Issue cannot be resolved by a field edit")
    label.issues = [item for i, item in enumerate(label.issues) if i not in resolved]
    label.issues = unique_issues(label.issues + nutrition_conflicts(label.fields))
    for section in SECTIONS:
        if not any(f.observation.section == section for f in label.fields):
            setattr(label.sections, section, "missing")
            missing = issue(section, "missing", "未取得可核对的标签记录，请补拍或核对。")
            if missing not in label.issues:
                label.issues.append(missing)
        elif any(i.section == section for i in label.issues):
            setattr(label.sections, section, "partial" if any(f.observation.section == section for f in label.fields) else "missing")
        elif any(previous.issues[i].section == section for i in resolved):
            setattr(label.sections, section, "readable")
    if changed:
        label.revision += 1
    return validate_label(label)
