"""Manual only. One formal in-process API request per invocation, no automatic chaining."""

import argparse
import asyncio
import base64
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import logging
from pathlib import Path
import sys
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from openai import DefaultAsyncHttpxClient
from PIL import Image

from app.contracts import AnalysisResult, AnalyzeRequest, Error, GenerationDraft, ParseResponse
from app.knowledge import KnowledgeRepository
from app.label_validation import strict_json, validate_label
from app.model_client import CompleteStream, ModelClient, ModelFailure
from app.text_protocol import validator
from app.tools import TOOL_ARGS
from app.verifier import supported_claims

E109_KNOWLEDGE = "v1.1"  # Pin the historical live experiment.


SAMPLE = ROOT.parent / "LabelGuard_samples" / "day3_long_label_01"
PRODUCT = "day3_long_label_01"
ORIGINAL_SHA256 = "40b92804fd7780ec42c42549e471f3a6861b35fef23696cf30cb8a6dbb459f19"
CROP_SHA256 = "0a377e2302142963217bc348daa7303e172613bfc12027a80e435527e7c23e99"
E109_PARSE_SHA256 = "1d02eae5a9cde4f86176f86ffe1f055cb0d94678dcebd995845abc71a8b32d66"
PROFILE = dict(profile_id="demo_1", allergen_focus=["milk"], ingredient_focus=["白砂糖"],
               nutrition_focus=["sugar"])


def require(condition):
    if not condition:
        raise ValueError("Local check failed")


def validate(cls, obj):
    validator(cls.__name__).validate(obj)
    return cls.model_validate(obj)


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)


def checked_parse(obj, run, digest):
    parsed = validate(ParseResponse, obj)
    label = validate_label(parsed.label, PRODUCT)
    require(parsed.request_id == run and label.revision == 1)
    require(len(label.sources) == 1 and label.sources[0].sha256 == digest)
    return parsed


def safe_name(call):
    name = call["function"]["name"]
    return name if name in TOOL_ARGS else "unregistered"


def positions(claims, options):
    return [options.index(c) + 1 if c in options else None for c in claims]


class Observer(ModelClient):
    """Observe adapter results and the actual serialized text request before transport."""

    def __init__(self, settings, stage, attempts, label=None):
        super().__init__(settings, http_client_factory=self.transport)
        self.stage = stage
        self.attempts = attempts
        self.field_numbers = {f.field_id: i for i, f in enumerate(label.fields, 1)} if label else {}
        self.calls = {}
        self.options = []

    def transport(self):
        return DefaultAsyncHttpxClient(follow_redirects=False, event_hooks={
            "request": [self.outbound], "response": [self.inbound],
        })

    async def inbound(self, response):
        self.attempts[-1]["provider_http"] = response.status_code

    def describe(self, rank, claim):
        refs = claim["evidence"]
        rules = {r for ref in refs for r in ref["rule_ids"]}
        if "LG_MATCH" in rules:
            kind = "screening"
        elif "LG_NORMALIZE" in rules:
            kind = "nutrition"
        else:
            kind = "ingredient_explanation" if rules else "ingredient_fact"
        return dict(rank=rank, kind=kind, fields=[
            self.field_numbers.get(fid) for ref in refs for fid in ref["field_ids"]])

    async def outbound(self, request):
        event = self.attempts[-1]
        if event.get("transport_started"):
            raise ModelFailure()
        event["transport_started"] = True
        if self.stage == "parse":
            return
        body = json.loads(request.content)
        event["tool_choice"] = body.get("tool_choice")
        event["response_format"] = body.get("response_format", {}).get("type")
        event["registered"] = [safe_name(t) for t in body.get("tools", [])]
        messages = body["messages"]
        returned = []
        echoed = {}
        for m in messages:
            if m["role"] == "assistant":
                echoed.update({c["id"]: c for c in m.get("tool_calls", [])})
            elif m["role"] == "tool":
                cid = m["tool_call_id"]
                alias, original = self.calls.get(cid, (None, None))
                result = strict_json(m["content"])
                returned.append(dict(call=alias, id_and_call_match=bool(alias and echoed.get(cid) == original),
                                     tool_error=isinstance(result, dict) and "error" in result,
                                     result_type=type(result).__name__,
                                     items=len(result) if isinstance(result, list) else None))
        event["tool_history"] = returned
        context = strict_json(messages[-1]["content"])
        self.options = context.get("allowed", {}).get("claims", [])
        event["correction"] = "errors" in context
        event["program_results"] = [r["name"] for r in context.get("program_results", [])
                                    if r.get("name") in TOOL_ARGS]
        event["candidate_order"] = [self.describe(i, c) for i, c in enumerate(self.options, 1)]

    async def _chat(self, model, messages, timeout, tools=None):
        visual = isinstance(messages[0]["content"], list)
        require(visual == (self.stage == "parse"))
        event = dict(attempt=len(self.attempts)+1, transport_started=False, provider_http=None, timeout_seconds=timeout,
                     model=None, usage=None, adapter_status="interrupted", native_calls=[])
        self.attempts.append(event)
        start = monotonic()
        observed = None
        try:
            observed = await super()._chat(model, messages, timeout, tools)
            event["adapter_status"] = "returned"
            if not visual and not observed.tool_calls and len(self.attempts) > 1:
                try:
                    draft = GenerationDraft.model_validate(strict_json(observed.text))
                    event["draft_positions"] = positions([c.model_dump() for c in draft.claims], self.options)
                except (ValueError, RecursionError):
                    event["draft_invalid"] = True
            for c in observed.tool_calls:
                alias = f"c{len(self.calls)+1}"
                event["native_calls"].append(dict(call=alias, name=safe_name(c),
                                                  duplicate_id=c["id"] in self.calls))
                self.calls[c["id"]] = alias, c
            return observed
        except ModelFailure as exc:
            observed = exc
            event["adapter_status"] = f"error_{exc.status}"
            raise
        finally:
            event["elapsed_ms"] = int((monotonic() - start)*1000)
            if observed is not None:
                event["model"] = observed.model
                event["usage"] = observed.usage.model_dump() if observed.usage else None


class SingleVision(Observer):
    """One attempt, including failures before a usable draft."""

    allow_vision_retry = False

    def __init__(self, settings, evidence):
        super().__init__(settings, "parse", evidence["attempts"])
        self.evidence = evidence
        self.sent = False
        self.start = None
        self.progress = dict(
            requested_model=settings.vision_model, model=None, usage=None, usage_received=False,
            request_start_ms=None, send_ms=None, headers_ms=None, first_event_ms=None,
            first_content_ms=None, last_content_ms=None, last_event_ms=None,
            stream_closed_ms=None, request_end_ms=None,
            event_count=0, content_chars=0, whitespace_chars=0, line_feeds=0, carriage_returns=0,
            finish_reason=None, done=False, exception_type=None,
            observer_error=None,
        )
        monitor = self

        class TimedStream(CompleteStream):
            def on_event(self, done):
                monitor.observe(monitor.event, done)

            async def close(self):
                await super().close()
                monitor.progress["stream_closed_ms"] = monitor.ms()

        self.stream_cls = TimedStream

    def ms(self):
        return round((monotonic() - self.start) * 1000, 3)

    def observe(self, callback, *args):
        try:
            callback(*args)
        except Exception as error:
            self.progress["observer_error"] = type(error).__name__

    def event(self, done):
        p = self.progress
        p["last_event_ms"] = self.ms()
        if not p["event_count"]:
            p["first_event_ms"] = p["last_event_ms"]
        p["event_count"] += 1
        p["done"] |= done

    def on_chunk(self, chunk, actual_model, usage):
        self.observe(self.chunk, chunk, actual_model, usage)

    def chunk(self, chunk, actual_model, usage):
        p = self.progress
        p["model"] = actual_model
        if usage is not None:
            p["usage_received"] = True
            p["usage"] = usage.model_dump()
        for choice in chunk.choices:
            if choice.finish_reason in ("stop", "length", "content_filter", "tool_calls", "function_call"):
                p["finish_reason"] = choice.finish_reason
            content = choice.delta.content
            if content:
                p["last_content_ms"] = self.ms()
                if p["first_content_ms"] is None:
                    p["first_content_ms"] = p["last_content_ms"]
                p["content_chars"] += len(content)
                p["whitespace_chars"] += sum(ch.isspace() for ch in content)
                p["line_feeds"] += content.count("\n")
                p["carriage_returns"] += content.count("\r")

    async def outbound(self, request):
        if self.sent:
            raise ModelFailure()
        self.sent = True
        self.progress["send_ms"] = self.ms()
        await super().outbound(request)

    async def inbound(self, response):
        self.progress["headers_ms"] = self.ms()
        await super().inbound(response)

    async def _chat(self, model, messages, timeout, tools=None):
        if self.attempts or self.sent:
            raise ModelFailure()
        p = self.progress
        p["request_start_ms"] = self.ms()
        p["timeout_seconds"] = timeout
        try:
            return await super()._chat(model, messages, timeout, tools)
        except (Exception, asyncio.CancelledError) as exc:
            p["exception_type"] = getattr(exc, "source_type", type(exc).__name__)
            raise
        finally:
            p["request_end_ms"] = self.ms()
            if self.attempts:
                self.attempts[0].update(p)

    def timed_image(self, raw, mime):
        # Wrap the route's one real call, never re-encode a second copy for measurement.
        from app.images import prepare_image
        info = self.evidence["image"] = dict(before=None, after=None)
        with Image.open(io.BytesIO(raw)) as image:
            info["before"] = dict(format=image.format, bytes=len(raw), width=image.width, height=image.height)
        if self.evidence.get("experiment") in {"E1-08", "E1-09"}:
            require(mime == "image/png" and info["before"]["format"] == "PNG")
            info["before"]["sha256"] = sha256(raw).hexdigest()
            require(info["before"]["sha256"] == CROP_SHA256)
        info["start_ms"] = self.ms()
        try:
            prepared = prepare_image(raw, mime)
        finally:
            info["end_ms"] = self.ms()
            info["elapsed_ms"] = round(info["end_ms"] - info["start_ms"], 3)
        url = prepared.data_url
        offset = url.index(",") + 1
        padding = 2 if url.endswith("==") else int(url.endswith("="))
        size = (len(url) - offset) // 4 * 3 - padding
        # Read just the encoded PNG header for the actual post-orientation dimensions.
        with Image.open(io.BytesIO(base64.b64decode(url[offset:offset+128]))) as image:
            info["after"] = dict(format=image.format, bytes=size, width=image.width, height=image.height)
        if self.evidence.get("experiment") in {"E1-08", "E1-09"}:
            require(prepared.sha256 == CROP_SHA256 and url.startswith("data:image/png;base64,"))
            info["after"]["sha256"] = sha256(base64.b64decode(url[offset:], validate=True)).hexdigest()
        return prepared


def synthetic_request(request_id):
    fixtures = strict_json((ROOT / "tests/fixtures/contract_synthetic.json").read_bytes())
    raw, = [f["data"] for f in fixtures if f["synthetic"] and f["definition"] == "AnalyzeRequest"]
    raw["request_id"] = request_id
    request = validate(AnalyzeRequest, raw)
    require(request.mode == "personal" and request.task == "analyze" and len(request.labels) == 1)
    return raw, validate_label(request.labels[0])


def execute(stage, run, folder, evidence):
    experiment = evidence.get("experiment")
    synthetic = experiment == "text-agent"
    retest = experiment == "E1-09-personal-p0p1"
    personal_e109 = retest or experiment == "E1-09-personal"
    cropped = personal_e109 or experiment in {"E1-08", "E1-09"}
    single = experiment in {"E1-06", "E1-08", "E1-09"}
    require(not personal_e109 or stage == "personal")
    require(not single or stage == "parse")
    if not synthetic:
        filename, mime = ("cropped_label.png", "image/png") if cropped else ("label.jpg", "image/jpeg")
        image = (SAMPLE / filename).read_bytes()
        digest = sha256(image).hexdigest()
    if cropped:
        evidence["image_sha256"] = digest
        require(digest == CROP_SHA256)
        original = (SAMPLE / "label.jpg").read_bytes()
        with Image.open(io.BytesIO(original)) as photo:
            evidence["original"] = dict(format=photo.format, width=photo.width, height=photo.height,
                                        bytes=len(original), sha256=sha256(original).hexdigest())
        require(evidence["original"]["sha256"] == ORIGINAL_SHA256)
    label = None
    if synthetic:
        require(stage == "personal")
        payload, label = synthetic_request(evidence["request_id"])
        evidence["label_origin"] = "synthetic:tests/fixtures/contract_synthetic.json"
        route = "/api/v1/analyze"
        kwargs = dict(json=payload)
    elif stage == "parse":
        route = "/api/v1/labels/parse"
        kwargs = dict(data=dict(request_id=run, product_id=PRODUCT, previous_label=""),
                      files={"images": (filename, image, mime)})
    else:
        source = SAMPLE / "probe_outputs" / "e1-09" if retest else folder
        raw = (source / "parse.private.json").read_bytes()
        prior = strict_json((source / "parse.evidence.json").read_bytes())
        require(prior["reviewable"] and prior["parse_sha256"] == sha256(raw).hexdigest())
        if personal_e109:
            require(prior["experiment"] == "E1-09" and prior["image_sha256"] == digest
                    and prior["parse_sha256"] == E109_PARSE_SHA256 and prior["run"] == prior["request_id"])
            run = prior["run"]
            require(KnowledgeRepository().knowledge_version == E109_KNOWLEDGE)
            require(not (folder / "personal.private.json").exists())
            evidence.update(run=run, parse_sha256=E109_PARSE_SHA256, knowledge_version=E109_KNOWLEDGE)
        parsed = checked_parse(strict_json(raw), run, digest)
        require(parsed.status != "needs_input")
        label = parsed.label
        route = "/api/v1/analyze"
        kwargs = dict(json=dict(request_id=evidence["request_id"], task="analyze", mode="personal",
                                labels=[label.model_dump()], profiles=[PROFILE], question=None, messages=[]))
        if personal_e109:
            validate(AnalyzeRequest, kwargs["json"])
            evidence.update(product_id=label.product_id, revision=label.revision)

    # Import the normal app/config only after explicit CLI opt-in and input checks.
    from app.main import app, create_app
    settings = app.state.settings
    model = settings.vision_model if stage == "parse" else settings.text_model
    require(settings.model_api_key.get_secret_value() and settings.model_base_url and model)
    measurement = nullcontext()
    if single:
        if experiment in {"E1-06", "E1-08"}:
            settings = replace(settings, vision_timeout_seconds=min(settings.vision_timeout_seconds, 30))
        require(model == "qwen4-max" and settings.vision_timeout_seconds == (60 if experiment == "E1-09" else 30)
                and settings.request_deadline_seconds == 90)
        evidence.update(image_sha256=digest, deadline_seconds=settings.request_deadline_seconds,
                        model_timeout_seconds=settings.vision_timeout_seconds, configured_model=model)
        observer = SingleVision(settings, evidence)
        measurement = patch("app.parse_route.prepare_image", observer.timed_image)
    else:
        if synthetic or personal_e109:
            require(model == "qwen3.7-plus" and settings.model_timeout_seconds == 30
                    and settings.request_deadline_seconds == 90)
            evidence.update(configured_model=model, model_timeout_seconds=settings.model_timeout_seconds,
                            deadline_seconds=settings.request_deadline_seconds)
        observer = Observer(settings, stage, evidence["attempts"], label)
    with measurement, TestClient(create_app(settings, model_client=observer),
                                 raise_server_exceptions=False, follow_redirects=False) as client:
        start = monotonic()
        if single:
            observer.start = start
        try:
            response = client.post(route, **kwargs)
        finally:
            evidence["api_ms"] = round((monotonic()-start)*1000, 3) if single else int((monotonic()-start)*1000)
            if personal_e109:
                evidence["tool_call_ids"] = {alias: cid for cid, (alias, _) in observer.calls.items()}
    evidence["api_http"] = response.status_code
    obj = strict_json(response.content)
    if response.status_code != 200:
        evidence["error"] = validate(Error, obj).code
        return False

    if stage == "parse":
        result = checked_parse(obj, run, digest)
        counts = Counter(f.observation.section for f in result.label.fields)
        if experiment == "E1-09":
            # Only summarize structure after a complete stream and a validated parse.
            texts = [f.observation.text for f in result.label.fields if f.observation.section == "ingredients"]
            evidence["structure"] = dict(
                field_counts=dict(counts), issues=len(result.label.issues),
                ingredient_text_chars=sum(map(len, texts)), longest_ingredient_text=max(map(len, texts), default=0),
                repeated_ingredient_texts=len(texts)-len(set(texts)))
        if not single or experiment == "E1-09":
            private = folder / "parse.private.json"
            save(private, obj)
            evidence["parse_sha256"] = sha256(private.read_bytes()).hexdigest()
        evidence.update(sections=result.label.sections.model_dump(), field_counts=dict(counts),
                        issues=[i.code for i in result.label.issues])
        evidence["has_ingredients" if single and experiment != "E1-09" else "reviewable"] = (
            result.status != "needs_input" and counts["ingredients"] > 0)
    else:
        result = validate(AnalysisResult, obj)
        require(result.request_id == evidence["request_id"] and result.task == "analyze"
                and result.mode == "personal" and len(result.label_versions) == 1
                and result.label_versions[0].product_id == label.product_id
                and result.label_versions[0].revision == label.revision)
        if personal_e109:
            save(folder / "personal.private.json", obj)
        # For analyze (no comparison/question), supported_claims is already in verifier order.
        context = SimpleNamespace(knowledge=KnowledgeRepository(), req=SimpleNamespace(labels=[label]),
                                  members=[kwargs["json"]["profiles"][0]["profile_id"]])
        full = [c.model_dump() for c in supported_claims(context, result)]
        evidence.update(candidate_total=len(full), candidate_sent=len(observer.options),
                        last_matches_first_20=observer.options == full[:20],
                        published_positions=positions(obj["claims"], observer.options),
                        clarification_count=len(result.clarifications))
    evidence["status"] = result.status
    evidence["trace"] = [e.model_dump(include={"kind", "name", "origin", "status", "duration_ms"})
                         for e in result.trace]
    if synthetic or personal_e109:
        attempts = evidence["attempts"]
        calls = {c["call"] for a in attempts for c in a["native_calls"]}
        history = [h for a in attempts for h in a.get("tool_history", [])]
        evidence.update(analysis_result_valid=True, native_count=len(calls),
                        results_matched=bool(calls) and calls == {h["call"] for h in history}
                        and all(h["id_and_call_match"] and not h["tool_error"] for h in history),
                        verifier_ok=any(e.kind == "verify" and e.status == "ok" for e in result.trace))
        return evidence["results_matched"] and evidence["verifier_ok"]
    return evidence.get("has_ingredients", evidence.get("reviewable", True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["parse", "personal"])
    target_run = parser.add_mutually_exclusive_group(required=True)
    target_run.add_argument("--run", type=UUID)
    target_run.add_argument("--e1-06", action="store_true", help="One metadata-only qwen4-max parse")
    target_run.add_argument("--e1-08", action="store_true", help="One metadata-only cropped PNG parse")
    target_run.add_argument("--e1-09", action="store_true", help="One 60s cropped PNG parse for private review")
    target_run.add_argument("--e1-09-personal", action="store_true",
                            help="Approved development analysis of the pinned E1-09 parse only")
    target_run.add_argument("--e1-09-personal-p0p1", action="store_true",
                            help="One isolated P0/P1 retest of the pinned E1-09 development Label")
    target_run.add_argument("--text-agent", action="store_true", help="Independent synthetic Label analysis")
    parser.add_argument("--live", action="store_true", required=True, help="Allow billable model requests")
    parser.add_argument("--reviewed", action="store_true", help="Human confirmed the current private parse")
    args = parser.parse_args()
    if args.text_agent and args.stage != "personal":
        parser.error("--text-agent permits personal only.")
    personal_e109 = args.e1_09_personal or args.e1_09_personal_p0p1
    if personal_e109 and args.stage != "personal":
        parser.error("E1-09 personal experiments permit personal only.")
    if args.reviewed != (args.stage == "personal" and not args.text_agent and not personal_e109):
        parser.error("Use --reviewed only and always for personal after manual review.")
    experiment = "E1-08" if args.e1_08 else "E1-06" if args.e1_06 else None
    if args.e1_09:
        experiment = "E1-09"
    if experiment and args.stage != "parse":
        parser.error(f"{experiment} permits parse only.")
    if args.text_agent:
        experiment = "text-agent"
    if args.e1_09_personal:
        experiment = "E1-09-personal"
    if args.e1_09_personal_p0p1:
        experiment = "E1-09-personal-p0p1"
    logging.disable(logging.CRITICAL)
    run = uuid4().hex if experiment else args.run.hex
    folder = SAMPLE / "probe_outputs" / (experiment.lower() if experiment else run)
    if args.e1_09_personal:
        folder = SAMPLE / "probe_outputs" / "e1-09"
    if args.stage == "parse" or args.text_agent or args.e1_09_personal_p0p1:
        folder.mkdir(parents=True, exist_ok=False)
    target = folder / (args.stage + ".evidence.json")
    evidence = dict(stage=args.stage, run=run,
                    request_id=run if args.stage == "parse" else uuid4().hex, attempts=[])
    if experiment:
        evidence["experiment"] = experiment
    else:
        evidence["started_utc"] = datetime.now(timezone.utc).isoformat()
    # Reserve before dispatch. Repeating the same command cannot start another billed request.
    with target.open("x", encoding="utf-8") as out:
        try:
            ok = execute(args.stage, run, folder, evidence)
        except Exception as exc:
            evidence["error"] = "local_or_contract_failure"
            evidence["exception_type"] = type(exc).__name__
            ok = False
        finally:
            evidence["api_requests"] = sum(a["transport_started"] for a in evidence["attempts"])
            json.dump(evidence, out, ensure_ascii=False, indent=2, allow_nan=False)
    print(target)
    print("status:", evidence.get("status", evidence.get("error")), "adapter attempts:", len(evidence["attempts"]))
    if not ok:
        print("STOP. Do not run dependent analysis or auto-retry.")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FileExistsError:
        sys.exit("Run/stage already exists. Stopped without overwriting evidence.")
    except Exception:
        sys.exit("Local preparation failed. Check run ID, inputs and configuration. Do not auto-retry.")
