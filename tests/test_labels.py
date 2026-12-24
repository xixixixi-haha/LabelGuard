"""Synthetic food facts and generated blank images: offline engineering tests only."""

import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
from time import monotonic

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from PIL import Image
from pydantic import ValidationError
import pytest
from starlette.exceptions import HTTPException

from app.config import Settings
from app.contracts import ParseResponse, Source
from app.images import BODY_BYTES, IMAGE_BYTES, PreparedImage, prepare_image
from app.label_validation import DomainError, validate_label
from app.labels import convert_draft, merge_label, parse_label_vision, parse_status, revise_label
from app.main import create_app
from app.model_client import ModelFailure, ModelReply


def image_bytes(color="white", fmt="PNG", **kwargs):
    with Image.new("RGB", (20, 30), color) as image:
        out = io.BytesIO()
        image.save(out, format=fmt, **kwargs)
        return out.getvalue()


def draft(ids, *, ingredient="合成配料甲", amount=2, basis="per_100g", name="合成测试食品"):
    return {
        "name": name,
        "sections": {"ingredients": "readable", "declarations": "readable", "nutrition": "readable"},
        "ingredients": [{"name": ingredient, "text": ingredient, "source_ids": ids}],
        "declarations": [{"name": "合成声明", "text": "合成声明原文", "source_ids": ids, "declaration_kind": "other"}],
        "nutrition": [{"name": "合成蛋白质", "text": "合成蛋白质原文", "source_ids": ids,
                       "nutrient": "protein", "amount": amount, "unit": "g", "basis": basis,
                       "serving_amount": None, "serving_unit": None, "nrv_percent": None}],
        "issues": [],
    }


class FakeModel:
    def __init__(self, behavior=None):
        self.behavior = behavior
        self.calls = []

    async def vision(self, images, timeout):
        self.calls.append((images, timeout))
        if self.behavior:
            result = self.behavior(images, len(self.calls))
            if asyncio.iscoroutine(result):
                return await result
            return result
        return ModelReply(json.dumps(draft([source_id for source_id, _ in images])), "synthetic_model")


def run_parse(model=None, previous=None, images=None, settings=None, deadline=None, trace=None, product="A"):
    settings = settings or Settings()
    images = images or [prepare_image(image_bytes(), "image/png")]
    return asyncio.run(parse_label_vision(product, images, previous, client=model or FakeModel(), settings=settings,
                                         deadline=deadline if deadline is not None else monotonic() + 5, trace=trace))


def label_from(value, source_id="s1", sha="a" * 64, previous=None):
    sources = [Source(source_id=source_id, sha256=sha)]
    name, fields, sections, issues = convert_draft(value, sources)
    return merge_label("A", sources, name, fields, sections, issues, previous)


def post(http, raws=None, previous="", product="A", **kwargs):
    return http.post("/api/v1/labels/parse", data={"request_id": "req", "product_id": product, "previous_label": previous},
                     files=[("images", ("synthetic.png", raw, "image/png")) for raw in (raws or [image_bytes()])], **kwargs)


def test_compact_conversion_response_formal_schema_and_unknown_usage():
    model = FakeModel()
    with TestClient(create_app(Settings(), model_client=model)) as http:
        response = post(http)
    assert response.status_code == 200, response.text
    result = ParseResponse.model_validate(response.json())
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas/contract.json").read_bytes())
    Draft202012Validator({"$ref": "#/$defs/ParseResponse", "$defs": schema["$defs"]}).validate(response.json())
    assert result.status == "complete"
    assert result.label.revision == 1
    assert len(model.calls) == 1
    assert len(result.label.fields) == 3
    assert result.label.fields[0].observation.amount is None
    assert result.label.fields[0].origin == "image"
    usage = next(e.usage for e in result.trace if e.kind == "model")
    assert usage.input_tokens is None and usage.output_tokens is None and usage.cost is None
    assert usage.cost_kind == "unavailable"
    assert all(e.duration_ms >= 0 for e in result.trace)


def test_total_draft_limit_and_controlled_metadata():
    value = draft(["s1"])
    value["ingredients"] *= 299  # 299+1+1, each array individually legal.
    with pytest.raises(DomainError):
        convert_draft(value, [Source(source_id="s1", sha256="a" * 64)])
    value = draft(["s1"])
    value["revision"] = 900
    with pytest.raises(ValidationError):
        convert_draft(value, [Source(source_id="s1", sha256="a" * 64)])


@pytest.mark.parametrize("section,key,value", [
    ("ingredients", "nutrient", "sugar"), ("ingredients", "declaration_kind", "contains"),
    ("declarations", "amount", 1), ("declarations", "declaration_kind", None),
    ("nutrition", "origin", "user_edit"),
])
def test_draft_cannot_smuggle_cross_section_or_controlled_fields(section, key, value):
    payload = draft(["s1"])
    payload[section][0][key] = value
    with pytest.raises(ValidationError):
        label_from(payload)


@pytest.mark.parametrize("kind", ["external_source", "empty_source", "duplicate_ref", "duplicate_source_id", "duplicate_hash", "duplicate_field", "issue_external", "image_empty", "wrong_product", "ingredient_nutrition", "declaration_null", "nutrition_null"])
def test_domain_rejects_invalid_provenance_and_semantics(kind):
    label = run_parse()
    value = label.model_dump()
    row = value["fields"][0]["observation"]
    if kind == "external_source":
        row["source_ids"] = ["foreign"]
    elif kind == "empty_source" or kind == "image_empty":
        row["source_ids"] = []
    elif kind == "duplicate_ref":
        row["source_ids"] *= 2
    elif kind == "duplicate_source_id":
        value["sources"].append(dict(source_id=value["sources"][0]["source_id"], sha256="b" * 64))
    elif kind == "duplicate_hash":
        value["sources"].append(dict(source_id="other", sha256=value["sources"][0]["sha256"]))
    elif kind == "duplicate_field":
        value["fields"].append(value["fields"][0])
    elif kind == "issue_external":
        value["issues"].append(dict(section="other", code="unclear", message="合成问题", source_ids=["foreign"]))
    elif kind == "wrong_product":
        value["product_id"] = "B"
    elif kind == "ingredient_nutrition":
        row["amount"] = 1
    elif kind == "declaration_null":
        value["fields"][1]["observation"]["declaration_kind"] = None
    elif kind == "nutrition_null":
        value["fields"][2]["observation"]["nutrient"] = None
    with pytest.raises(DomainError):
        validate_label(value, "A")


@pytest.mark.parametrize("refs", [[], ["foreign"], ["s1", "s1"]])
def test_draft_source_refs_restricted_to_actual_new_batch(refs):
    with pytest.raises(DomainError):
        label_from(draft(refs))


def test_draft_issue_cannot_reference_old_image():
    value = draft(["s1"])
    value["issues"] = [dict(section="other", code="unclear", message="合成问题", source_ids=["old"])]
    with pytest.raises(DomainError):
        label_from(value)


def test_unknown_nutrition_normalizes_without_inventing_sugar_or_servings():
    value = draft(["s1"])
    value["nutrition"][0].update(nutrient=None, basis=None, amount=None, unit=None)
    label = label_from(value)
    row = label.fields[2].observation
    assert row.nutrient == "other" and row.basis == "unknown"
    assert row.amount is row.unit is row.serving_amount is row.serving_unit is None
    assert label.sections.nutrition == "partial"
    assert not any(f.observation.nutrient == "sugar" for f in label.fields)


def test_batch_and_previous_duplicates_do_not_call_model_twice():
    image = prepare_image(image_bytes(), "image/png")
    model, trace = FakeModel(), []
    first = run_parse(model=model, images=[image, image], trace=trace)
    assert len(model.calls) == 1 and len(model.calls[0][0]) == 1
    assert len(first.sources) == 1
    again_trace = []
    again = run_parse(model=model, previous=first, images=[image, image], trace=again_trace)
    assert again == first and again.revision == 1 and len(model.calls) == 1
    assert any(e.kind == "reuse" and e.status == "skipped" for e in again_trace)


def test_new_sources_single_request_revision_once_dedup_and_stable_fields():
    previous = run_parse()
    model = FakeModel()
    result = run_parse(model=model, previous=previous, images=[prepare_image(image_bytes("red"), "image/png"), prepare_image(image_bytes("blue"), "image/png")])
    assert len(model.calls) == 1 and len(model.calls[0][0]) == 2
    assert result.revision == 2 and len(result.sources) == 3 and len(result.fields) == 3
    assert [f.field_id for f in previous.fields] == [f.field_id for f in result.fields]
    assert all(len(f.observation.source_ids) == 3 for f in result.fields)


def test_nutrition_different_basis_is_independent_and_conflicts_keep_both():
    first = label_from(draft(["s1"]))
    second = label_from(draft(["s2"], amount=3, basis="per_100ml"), "s2", "b" * 64, first)
    assert len([f for f in second.fields if f.observation.section == "nutrition"]) == 2
    assert not any(i.code == "conflict" for i in second.issues)
    third = label_from(draft(["s3"], amount=4), "s3", "c" * 64, second)
    assert third.sections.nutrition == "partial"
    assert any(i.code == "conflict" and i.section == "nutrition" for i in third.issues)
    assert sorted(f.observation.amount for f in third.fields if f.observation.section == "nutrition") == [2, 3, 4]


def test_ingredient_and_identity_conflict_never_automatically_clear():
    first = label_from(draft(["s1"]))
    second = label_from(draft(["s2"], ingredient="合成配料乙", name="不同的合成商品"), "s2", "b" * 64, first)
    assert second.name == first.name
    assert second.sections.ingredients == "partial"
    assert {i.section for i in second.issues if i.code == "conflict"} >= {"name", "ingredients"}
    third = label_from(draft(["s3"]), "s3", "c" * 64, second)
    assert all(i in third.issues for i in second.issues)
    assert parse_status(third) == "partial"


def test_conflicting_ingredient_tables_in_one_batch():
    value = draft(["s1"])
    value["ingredients"].append(dict(name="合成乙", text="合成乙", source_ids=["s2"]))
    sources = [Source(source_id="s1", sha256="a" * 64), Source(source_id="s2", sha256="b" * 64)]
    name, fields, sections, issues = convert_draft(value, sources)
    result = merge_label("A", sources, name, fields, sections, issues)
    assert any(i.section == "ingredients" and i.code == "conflict" for i in result.issues)


def test_missing_region_can_be_filled_without_clearing_other_conflicts():
    value = draft(["s1"])
    value["nutrition"] = []
    value["sections"]["nutrition"] = "missing"
    first = label_from(value)
    assert first.sections.nutrition == "missing"
    second = label_from(draft(["s2"]), "s2", "b" * 64, first)
    assert second.sections.nutrition == "readable"
    assert not any(i.section == "nutrition" for i in second.issues)


def test_user_correction_original_text_stability_manual_add_and_validation_only():
    first = run_parse()
    field = first.fields[0]
    observation = field.observation.model_dump()
    observation.update(name="人工合成更正", text="人工合成更正")
    manual = observation | {"source_ids": [], "name": "手工合成项", "text": "手工合成项"}
    result = revise_label(first, updates={field.field_id: observation}, additions=[manual])
    assert result.revision == 2 and result.fields[0].field_id == field.field_id
    assert result.fields[0].origin == "user_edit"
    assert result.fields[0].original_text == field.original_text
    assert result.fields[0].observation.source_ids == field.observation.source_ids
    assert result.fields[-1].origin == "user_edit" and result.fields[-1].original_text is None
    assert result.fields[-1].observation.source_ids == []
    assert validate_label(result) == result
    assert revise_label(result).revision == 2
    # Supplementary image reproduces pre-edit OCR: correction remains with an explicit conflict.
    merged = run_parse(previous=result, images=[prepare_image(image_bytes("blue"), "image/png")])
    assert merged.fields[0] == result.fields[0]
    assert any(i.code == "conflict" and i.section == "ingredients" for i in merged.issues)


def test_conflict_only_clears_after_explicit_consistent_correction():
    first = label_from(draft(["s1"]))
    second = label_from(draft(["s2"], amount=4, ingredient="合成乙"), "s2", "b" * 64, first)
    nutrition_index = next(i for i, item in enumerate(second.issues) if item.section == "nutrition")
    with pytest.raises(DomainError):
        revise_label(second, resolved_issue_indices=[nutrition_index])
    updates = {}
    for field in second.fields:
        if field.observation.section == "nutrition":
            updates[field.field_id] = field.observation.model_dump() | {"amount": 3, "text": "人工合成核对"}
    corrected = revise_label(second, updates=updates, resolved_issue_indices=[nutrition_index])
    assert not any(i.code == "conflict" and i.section == "nutrition" for i in corrected.issues)
    assert any(i.code == "conflict" and i.section == "ingredients" for i in corrected.issues)


@pytest.mark.parametrize("kind", ["unknown_update", "fake_manual_source", "edit_drop_source", "bad_cross_field"])
def test_revision_helper_rejects_bad_edits(kind):
    label = run_parse()
    value = label.fields[0].observation.model_dump()
    with pytest.raises((DomainError, ValidationError)):
        if kind == "unknown_update":
            revise_label(label, updates={"missing": value})
        elif kind == "fake_manual_source":
            revise_label(label, additions=[value])
        elif kind == "edit_drop_source":
            revise_label(label, updates={label.fields[0].field_id: value | {"source_ids": []}})
        else:
            revise_label(label, updates={label.fields[0].field_id: value | {"amount": 1}})


@pytest.mark.parametrize("fmt,mime", [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_image_formats_original_hash_and_metadata_removal(fmt, mime):
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "SYNTHETIC_PRIVATE_EXIF"
    raw = image_bytes(fmt=fmt, exif=exif)
    result = prepare_image(raw, mime)
    assert result.sha256 == hashlib.sha256(raw).hexdigest()
    output = base64.b64decode(result.data_url.split(",")[1])
    with Image.open(io.BytesIO(output)) as image:
        assert image.size == (30, 20)
        assert not image.getexif()
    assert b"SYNTHETIC_PRIVATE" not in output


@pytest.mark.parametrize("kind,status", [("mime", 422), ("broken", 422), ("unsupported", 422), ("animation", 422), ("size", 413), ("pixels", 413), ("side", 413)])
def test_image_input_limits(kind, status, monkeypatch):
    raw, mime = image_bytes(), "image/png"
    if kind == "mime":
        mime = "image/jpeg"
    elif kind == "broken":
        raw = raw[:40]
    elif kind == "unsupported":
        raw = image_bytes(fmt="BMP")
    elif kind == "animation":
        out = io.BytesIO()
        with Image.new("RGB", (2, 2), "red") as a, Image.new("RGB", (2, 2), "blue") as b:
            a.save(out, format="PNG", save_all=True, append_images=[b])
        raw = out.getvalue()
    elif kind == "size":
        raw = b"x" * (IMAGE_BYTES + 1)
    elif kind == "pixels":
        monkeypatch.setattr("app.images.MAX_PIXELS", 100)
    elif kind == "side":
        monkeypatch.setattr("app.images.MAX_SIDE", 10)
    with pytest.raises(HTTPException) as caught:
        prepare_image(raw, mime)
    assert caught.value.status_code == status


def test_model_not_configured_is_503_without_network():
    with TestClient(create_app(Settings())) as http:
        result = post(http)
    assert result.status_code == 503 and result.json()["code"] == "provider_unavailable"


@pytest.mark.parametrize("kind,expected,calls", [("timeout", 504, 1), ("transient", 502, 2), ("format", 502, 2), ("invalid_sources", 502, 2), ("bad_structure", 502, 2)])
def test_failures_retries_and_sanitized_error(kind, expected, calls):
    def behavior(images, _):
        if kind == "timeout":
            raise ModelFailure(504)
        if kind == "transient":
            raise ModelFailure(502, retry=True)
        if kind == "format":
            return ModelReply('{"unfinished": [')
        if kind == "invalid_sources":
            return ModelReply(json.dumps(draft(["foreign"])))
        return ModelReply('{"SYNTHETIC_PRIVATE_PROVIDER_BODY": "secret"}')
    model = FakeModel(behavior)
    with TestClient(create_app(Settings(), model_client=model)) as http:
        result = post(http)
    assert result.status_code == expected and len(model.calls) == calls
    assert set(result.json()) == {"request_id", "code", "message", "retryable"}
    assert "SYNTHETIC_PRIVATE" not in result.text


def test_one_format_retry_can_succeed_and_trace_records_both():
    model = FakeModel(lambda images, n: ModelReply("invalid" if n == 1 else json.dumps(draft([images[0][0]]))))
    trace = []
    result = run_parse(model=model, trace=trace)
    assert result.revision == 1
    assert [e.status for e in trace if e.kind == "model"] == ["error", "ok"]


def test_actual_call_timeout_and_remaining_budget_not_just_sdk_parameter():
    async def slow(images, n):
        await asyncio.sleep(1)
    model = FakeModel(slow)
    started = monotonic()
    with pytest.raises(HTTPException) as caught:
        run_parse(model=model, settings=Settings(vision_timeout_seconds=0.03))
    assert caught.value.status_code == 504 and len(model.calls) == 1
    assert monotonic() - started < 0.5
    model = FakeModel()
    with pytest.raises(HTTPException) as caught:
        run_parse(model=model, deadline=monotonic() - 1)
    assert caught.value.status_code == 504 and len(model.calls) == 0


def test_total_deadline_includes_model_queue_wait():
    service = create_app(Settings(request_deadline_seconds=0.04), model_client=FakeModel())
    service.state.model_gate = asyncio.Semaphore(0)
    started = monotonic()
    with TestClient(service) as http:
        result = post(http)
    assert result.status_code == 504 and monotonic() - started < 0.7
    assert not service.state.model_client.calls


def test_retry_cannot_exceed_remaining_budget():
    async def behavior(images, n):
        await asyncio.sleep(0.03)
        raise ModelFailure(502, retry=True)
    model = FakeModel(behavior)
    with pytest.raises(HTTPException) as caught:
        run_parse(model=model, deadline=monotonic() + 0.045)
    assert caught.value.status_code == 504
    assert len(model.calls) in {1, 2}
    if len(model.calls) == 2:
        assert model.calls[1][1] < model.calls[0][1]


def test_empty_content_degrades_without_fabrication():
    value = draft(["s1"])
    for section in ("ingredients", "declarations", "nutrition"):
        value[section] = []
    label = label_from(value)
    assert label.fields == [] and parse_status(label) == "needs_input"
    assert len(label.issues) == 3


@pytest.mark.parametrize("kind", ["bad_json", "wrong_product", "null_label", "extra_field", "url", "too_many_files", "duplicate_field"])
def test_http_rejects_invalid_form_before_model(kind):
    model = FakeModel()
    data = {"request_id": "req", "product_id": "A", "previous_label": ""}
    files = [("images", ("synthetic.png", image_bytes(), "image/png"))]
    if kind == "bad_json":
        data["previous_label"] = "{"
    elif kind == "wrong_product":
        data["previous_label"] = run_parse(product="B").model_dump_json()
    elif kind == "null_label":
        data["previous_label"] = "null"
    elif kind == "extra_field":
        data["extra"] = "value"
    elif kind == "url":
        files = [("images", (None, "https://example.invalid/private.png"))]
    elif kind == "too_many_files":
        files *= 4
    else:
        files.append(("product_id", (None, "B")))
    with TestClient(create_app(Settings(), model_client=model)) as http:
        response = http.post("/api/v1/labels/parse", data=data, files=files)
    assert response.status_code == 422, response.text
    assert len(model.calls) == 0


def test_http_oversized_body_rejected_from_header_and_actual_stream():
    service = create_app(Settings(), model_client=FakeModel())
    with TestClient(service) as http:
        response = post(http, headers={"content-length": str(BODY_BYTES + 1)})
        assert response.status_code == 413
    # ASGI directly, no content-length: limit must apply while reading, not after accumulation.
    async def execute():
        messages, sent = [], 0
        async def receive():
            nonlocal sent
            sent += 1
            return {"type": "http.request", "body": b"x" * (1024 * 1024), "more_body": True}
        async def send(message):
            messages.append(message)
        await service({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                       "scheme": "http", "path": "/api/v1/labels/parse", "raw_path": b"/api/v1/labels/parse", "query_string": b"",
                       "headers": [(b"content-type", b"multipart/form-data; boundary=test")], "server": ("test", 80), "client": ("local", 1)}, receive, send)
        return messages, sent
    messages, count = asyncio.run(execute())
    assert messages[0]["status"] == 413 and count <= BODY_BYTES // (1024 * 1024) + 1
    assert not service.state.model_client.calls


def test_source_and_merged_field_caps_no_silent_truncation():
    label = run_parse()
    value = label.model_dump()
    value["sources"] += [dict(source_id=f"s{i}", sha256=str(i) * 64) for i in range(1, 6)]
    previous = validate_label(value)
    model = FakeModel()
    with pytest.raises(HTTPException) as caught:
        run_parse(model=model, previous=previous, images=[prepare_image(image_bytes("red"), "image/png")])
    assert caught.value.status_code == 413 and not model.calls
    value = label.model_dump()
    template = value["fields"][0]
    value["fields"] = [template | {"field_id": f"f{i}", "observation": template["observation"] | {"text": f"合成{i}"}} for i in range(300)]
    previous = validate_label(value)
    with pytest.raises(HTTPException) as caught:
        run_parse(previous=previous, images=[prepare_image(image_bytes("blue"), "image/png")])
    assert caught.value.status_code == 413


def test_a_and_b_remain_request_local():
    model = FakeModel()
    a = run_parse(model=model, product="A")
    b = run_parse(model=model, product="B")
    assert len(model.calls) == 2
    assert a.sources[0].sha256 == b.sources[0].sha256
    assert a.sources[0].source_id != b.sources[0].source_id
    assert a.product_id != b.product_id


@pytest.mark.parametrize("raw", ['{"name":null,"name":"duplicate"}', '{"amount":NaN}', '```json\n{}\n```', '{} trailing'])
def test_json_is_never_repaired_or_partially_extracted(raw):
    model = FakeModel(lambda images, n: ModelReply(raw))
    with pytest.raises(HTTPException) as caught:
        run_parse(model=model)
    assert caught.value.status_code == 502 and len(model.calls) == 2


def test_partial_serving_information_is_preserved_without_guessing():
    value = draft(["s1"], basis="per_serving")
    value["nutrition"][0].update(serving_unit="g", serving_amount=None)
    label = label_from(value)
    row = label.fields[2].observation
    assert row.serving_unit == "g" and row.serving_amount is None
    assert row.basis == "per_serving" and row.amount == 2


def test_removing_last_field_in_section_marks_missing_and_increments_revision():
    label = run_parse()
    result = revise_label(label, remove_field_ids=[label.fields[0].field_id])
    assert result.revision == 2 and result.sections.ingredients == "missing"
    assert any(i.section == "ingredients" and i.code == "missing" for i in result.issues)
    assert parse_status(result) == "partial"


def test_http_reuse_keeps_revision_and_calls_zero_more_times():
    model = FakeModel()
    with TestClient(create_app(Settings(), model_client=model)) as http:
        first = post(http).json()
        second = post(http, previous=json.dumps(first["label"]))
    assert second.status_code == 200
    assert second.json()["label"] == first["label"]
    assert len(model.calls) == 1
    assert all(e["kind"] != "model" for e in second.json()["trace"])


def test_http_per_image_limit_checked_during_multipart_and_memory_only(monkeypatch):
    from app.parse_route import MemoryMultipart
    files = []
    original = MemoryMultipart.on_headers_finished
    def track(parser):
        original(parser)
        if parser._current_part.file:
            files.append(parser._current_part.file.file)
    monkeypatch.setattr(MemoryMultipart, "on_headers_finished", track)
    model = FakeModel()
    with TestClient(create_app(Settings(), model_client=model)) as http:
        response = post(http, raws=[b"x" * (IMAGE_BYTES + 1)])
    assert response.status_code == 413 and not model.calls
    assert files and all(file.closed and not file._rolled for file in files)


def test_three_images_at_exact_batch_limit_are_accepted_once():
    model = FakeModel()
    raws = []
    for color in ("white", "red", "blue"):
        raw = image_bytes(color)
        raws.append(raw + b"\0" * (IMAGE_BYTES - len(raw)))
    with TestClient(create_app(Settings(), model_client=model)) as http:
        response = post(http, raws=raws)
    assert response.status_code == 200, response.text
    assert len(model.calls) == 1 and len(model.calls[0][0]) == 3
    assert len(response.json()["label"]["sources"]) == 3


def test_http_upload_wait_is_inside_total_deadline():
    service = create_app(Settings(request_deadline_seconds=0.02), model_client=FakeModel())
    async def execute():
        messages = []
        async def receive():
            await asyncio.sleep(1)
            return {"type": "http.request", "body": b"", "more_body": False}
        async def send(message):
            messages.append(message)
        await service({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                       "scheme": "http", "path": "/api/v1/labels/parse", "raw_path": b"/api/v1/labels/parse", "query_string": b"",
                       "headers": [(b"content-type", b"multipart/form-data; boundary=test")], "server": ("test", 80), "client": ("local", 1)}, receive, send)
        return messages
    started = monotonic()
    messages = asyncio.run(execute())
    assert messages[0]["status"] == 504 and monotonic() - started < 0.5
    assert not service.state.model_client.calls


def test_truncated_multipart_cannot_be_recognized_as_complete():
    import httpx2
    request = httpx2.Request("POST", "http://test/api/v1/labels/parse",
                            data={"request_id": "req", "product_id": "A", "previous_label": ""},
                            files=[("images", ("synthetic.png", image_bytes(), "image/png"))])
    raw = request.read()
    # Keep a finished image part but remove the closing multipart terminator.
    truncated = raw.rsplit(b"--", 2)[0] + b"\r\n"
    model = FakeModel()
    with TestClient(create_app(Settings(), model_client=model)) as http:
        result = http.post("/api/v1/labels/parse", content=truncated,
                           headers={"content-type": request.headers["content-type"]})
    assert result.status_code == 422 and not model.calls
