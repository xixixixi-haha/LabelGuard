"""Offline day 3 probe checks with synthetic inputs and mocked HTTP."""

import asyncio
import base64
import io
import json
import sys
from hashlib import sha256
from time import monotonic

import httpx2
from PIL import Image
from pydantic import SecretStr
import pytest

from app.config import Settings
from app.images import prepare_image
from app.main import create_app
from app.model_client import ModelFailure, prompt_for
from probes import day3_live as probe
from test_labels import draft, image_bytes
from test_model_client import sse


@pytest.fixture
def synthetic(monkeypatch, tmp_path):
    settings = Settings(model_api_key=SecretStr("SYNTHETIC_TEST_KEY"), vision_model="qwen4-max",
                        model_base_url="https://synthetic.invalid/v1")
    monkeypatch.setattr("app.main.app", create_app(settings))
    monkeypatch.setattr(probe, "SAMPLE", tmp_path)
    monkeypatch.setattr(sys, "argv", ["day3_live.py", "parse", "--e1-06", "--live"])
    monkeypatch.setattr(probe.logging, "disable", lambda *args: None)
    exif = Image.Exif()
    exif[274] = 6
    raw = image_bytes(fmt="JPEG", exif=exif)
    (tmp_path / "label.jpg").write_bytes(raw)
    requests = []
    client_factory = probe.DefaultAsyncHttpxClient

    def execute(handler):
        def transport(**kwargs):
            async def fake(request):
                requests.append(json.loads(request.content))
                return handler(request)
            return client_factory(transport=httpx2.MockTransport(fake), **kwargs)

        monkeypatch.setattr(probe, "DefaultAsyncHttpxClient", transport)
        code = probe.main()
        folder = tmp_path / "probe_outputs" / "e1-06"
        target = folder / "parse.evidence.json"
        assert list(folder.iterdir()) == [target]
        text = target.read_text(encoding="utf-8")
        for forbidden in ("SYNTHETIC_TEST_KEY", "PRIVATE", "合成", "base64", "authorization",
                          "reasoning_content", "Extract only", "source_id"):
            assert forbidden not in text
        return code, json.loads(text)

    return execute, requests, settings, raw


def test_order_content_and_private_output(synthetic):
    execute, requests, _, raw = synthetic
    expected = prepare_image(raw, "image/jpeg")
    texts = []

    def handler(request):
        content = requests[0]["messages"][0]["content"]
        source = content[1]["text"].removeprefix("source_id=")
        text = json.dumps(draft([source]), ensure_ascii=False)
        texts.append(text)
        first = dict(id="test", object="chat.completion.chunk", created=1, model="actual_synthetic_model",
                     choices=[dict(index=0, delta=dict(content="", reasoning_content="PRIVATE"), finish_reason=None)])
        return httpx2.Response(200, headers={"X-Private": "PRIVATE"},
                               content=("data: "+json.dumps(first)+"\n\n").encode()+sse(text))

    code, result = execute(handler)
    assert len(requests) == 1 and code == 0, result
    req = requests[0]
    assert req["model"] == "qwen4-max" and req["max_tokens"] == 8192 and req["enable_thinking"] is False
    assert req["response_format"] == {"type": "json_object"} and req["stream"] is True
    assert req["stream_options"] == {"include_usage": True}
    content = req["messages"][0]["content"]
    assert content[0]["text"] == prompt_for([content[1]["text"].removeprefix("source_id=")])
    assert content[2]["image_url"]["url"] == expected.data_url
    assert result["image_sha256"] == expected.sha256
    image = result["image"]
    assert image["before"] == dict(format="JPEG", width=20, height=30, bytes=len(raw))
    assert image["after"] == dict(format="PNG", width=30, height=20,
                                  bytes=len(base64.b64decode(expected.data_url.split(",")[1])))
    assert image["elapsed_ms"] >= 0
    event, = result["attempts"]
    assert result["deadline_seconds"] == 90 and event["timeout_seconds"] == 30
    assert event["requested_model"] == "qwen4-max" and event["model"] == "actual_synthetic_model"
    assert event["event_count"] == 5 and event["content_chars"] == len(texts[0])
    assert event["finish_reason"] == "stop" and event["done"] and event["usage_received"]
    assert event["usage"]["input_tokens"] == 11 and event["exception_type"] is None
    order = [image["start_ms"], image["end_ms"]] + [event[k+"_ms"] for k in (
        "request_start", "send", "headers", "first_event", "first_content", "last_event",
        "stream_closed", "request_end")]
    assert order == sorted(order)
    with pytest.raises(FileExistsError):
        probe.main()
    assert len(requests) == 1


@pytest.mark.parametrize("status", [429, 502, 503, 307])
def test_retryable_and_redirect_never_resent(synthetic, status):
    execute, requests, _, _ = synthetic
    code, result = execute(lambda request: httpx2.Response(
        status, headers={"location": "https://synthetic.invalid/again"}, json={"error": {"message": "PRIVATE"}}))
    event, = result["attempts"]
    assert len(requests) == 1 and code == 1 and event["provider_http"] == status
    assert event["model"] is None and event["usage"] is None and not event["usage_received"]
    assert event["first_event_ms"] is None and event["first_content_ms"] is None
    assert event["exception_type"] == {429: "RateLimitError", 502: "InternalServerError",
                                       503: "InternalServerError", 307: "APIStatusError"}[status]


@pytest.mark.parametrize("text,finish,done", [("{}", "stop", True), ("{", "stop", True),
                                             ("{}", "length", True), ("{}", "stop", False)])
def test_rejected_output_does_not_restart(synthetic, text, finish, done):
    execute, requests, _, _ = synthetic
    code, result = execute(lambda request: httpx2.Response(200, content=sse(text, finish, done, False)))
    event, = result["attempts"]
    assert code == 1 and len(requests) == 1 and result["api_http"] == 502
    assert event["finish_reason"] == finish and event["done"] == done
    assert event["usage"] is None and not event["usage_received"]


@pytest.mark.parametrize("partial", [False, True])
def test_outer_cancellation_preserves_progress(synthetic, monkeypatch, partial):
    _, requests, settings, raw = synthetic
    evidence = {"attempts": []}

    class Paused(httpx2.AsyncByteStream):
        async def __aiter__(self):
            if partial:
                yield sse("合成", done=False)
            await asyncio.sleep(2)

    async def run():
        client = probe.SingleVision(settings, evidence)
        client.start = monotonic()
        active = asyncio.Event()

        async def handler(request):
            requests.append(True)
            active.set()
            return httpx2.Response(200, stream=Paused())

        factory = probe.DefaultAsyncHttpxClient
        monkeypatch.setattr(probe, "DefaultAsyncHttpxClient",
                            lambda **kw: factory(transport=httpx2.MockTransport(handler), **kw))
        images = [("synthetic", prepare_image(raw, "image/jpeg"))]
        task = asyncio.create_task(client.vision(images, 30))
        await asyncio.wait_for(active.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(ModelFailure):
            await client.vision(images, 30)

    asyncio.run(run())
    event, = evidence["attempts"]
    assert len(requests) == 1 and event["provider_http"] == 200
    assert event["exception_type"] == "CancelledError" and event["request_end_ms"] >= event["headers_ms"]
    assert not event["done"] and event["usage_received"] == partial
    if partial:
        assert event["content_chars"] == 2 and event["event_count"] == 3
        assert event["model"] == "actual_synthetic_model" and event["usage"]["output_tokens"] == 7
        assert event["finish_reason"] == "stop"
    else:
        assert event["model"] is None and event["usage"] is None and event["event_count"] == 0


def test_observer_fault_is_isolated(synthetic, monkeypatch):
    execute, requests, _, _ = synthetic

    def broken(*args):
        raise ValueError("PRIVATE")

    monkeypatch.setattr(probe.SingleVision, "chunk", broken)
    code, data = execute(lambda request: httpx2.Response(200, content=sse("invalid")))
    assert code == 1 and len(requests) == 1
    event, = data["attempts"]
    assert event["observer_error"] == "ValueError" and event["done"]


def test_interruption_after_content(synthetic):
    execute, requests, _, _ = synthetic

    class Interrupted(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield sse("合成", finish=None, done=False, usage=False)
            raise httpx2.ReadError("PRIVATE")

    code, data = execute(lambda request: httpx2.Response(200, stream=Interrupted()))
    event, = data["attempts"]
    assert code == 1 and len(requests) == 1 and event["provider_http"] == 200
    assert event["exception_type"] == "APIConnectionError"
    assert event["first_event_ms"] <= event["first_content_ms"] <= event["request_end_ms"]
    assert event["content_chars"] == 2 and not event["done"] and event["finish_reason"] is None
    assert event["model"] == "actual_synthetic_model" and event["usage"] is None


def test_transport_guard_and_absent_model(synthetic):
    execute, requests, settings, _ = synthetic
    code, data = execute(lambda request: httpx2.Response(
        200, content=sse("{}", usage=False).replace(b"actual_synthetic_model", b"")))
    event, = data["attempts"]
    assert code == 1 and len(requests) == 1 and event["model"] is None
    assert event["requested_model"] == "qwen4-max" and not event["usage_received"]

    async def duplicate_send():
        monitor = probe.SingleVision(settings, {"attempts": [{}]})
        monitor.start = monotonic()
        await monitor.outbound(None)
        with pytest.raises(ModelFailure):
            await monitor.outbound(None)

    asyncio.run(duplicate_send())


def test_preflight_rejects_different_configuration(synthetic, monkeypatch):
    execute, requests, _, _ = synthetic
    monkeypatch.setattr("app.main.app", create_app(Settings(model_api_key=SecretStr("SYNTHETIC_TEST_KEY"),
                        model_base_url="https://synthetic.invalid/v1", vision_model="other")))
    code, data = execute(lambda request: pytest.fail("No request permitted"))
    assert code == 1 and not data["attempts"] and not requests


@pytest.mark.parametrize("case", ["text", "vision", "cut", "mismatch", "retest", "bad_parse"])
def test_independent_live_entries(case, monkeypatch, tmp_path):
    from test_agent import call, sse as tool_stream, DRAFT

    settings = Settings(model_api_key=SecretStr("SYNTHETIC_TEST_KEY"), vision_model="qwen4-max",
                        text_model="qwen3.7-plus", model_base_url="https://synthetic.invalid/v1")
    monkeypatch.setattr("app.main.app", create_app(settings))
    monkeypatch.setattr(probe, "SAMPLE", tmp_path)
    monkeypatch.setattr(probe.logging, "disable", lambda *args: None)
    retest = case in {"retest", "bad_parse"}
    text = case == "text" or retest
    stage, experiment = ("personal", "text-agent") if text else ("parse", "e1-09")
    if retest:
        experiment = "e1-09-personal-p0p1"
    monkeypatch.setattr(sys, "argv", ["day3_live.py", stage, "--"+experiment, "--live"])
    if not text or retest:
        photo, png = image_bytes(fmt="JPEG"), image_bytes(fmt="PNG")
        (tmp_path / "label.jpg").write_bytes(photo)
        (tmp_path / "cropped_label.png").write_bytes(png)
        monkeypatch.setattr(probe, "ORIGINAL_SHA256", sha256(photo).hexdigest())
        monkeypatch.setattr(probe, "CROP_SHA256", "bad" if case == "mismatch" else sha256(png).hexdigest())
    if retest:
        monkeypatch.setattr(probe, "E109_KNOWLEDGE", "v1.4")
        from test_tools import product, field, decl
        source = tmp_path / "probe_outputs" / "e1-09"
        source.mkdir(parents=True)
        label = product(field("植脂末"), decl("含乳成分"), pid=probe.PRODUCT)
        label["sources"][0]["sha256"] = probe.CROP_SHA256
        probe.save(source / "parse.private.json", dict(request_id="synthetic", status="partial",
                                                       label=label, trace=[]))
        digest = sha256((source / "parse.private.json").read_bytes()).hexdigest()
        monkeypatch.setattr(probe, "E109_PARSE_SHA256", "bad" if case == "bad_parse" else digest)
        probe.save(source / "parse.evidence.json", dict(experiment="E1-09", run="synthetic",
                   request_id="synthetic", image_sha256=probe.CROP_SHA256, reviewable=True, parse_sha256=digest))
        probe.save(source / "personal.evidence.json", {"error": "synthetic prior failure"})
        before = {p.name: p.read_bytes() for p in source.iterdir()}
    requests = []
    fragment = '{\n  "ingredients":['

    async def fake(request):
        body = json.loads(request.content)
        requests.append(body)
        if text:
            native = dict(index=0, **call(args=dict(product_id=probe.PRODUCT if retest else "product_a", query=None)))
            data = (tool_stream(dict(tool_calls=[native]), finish="tool_calls") if len(requests) == 1
                    else tool_stream(dict(content=DRAFT)))
        else:
            content = body["messages"][0]["content"]
            source = content[1]["text"].removeprefix("source_id=")
            data = (sse(fragment, finish="length", usage=False) if case == "cut"
                    else sse(json.dumps(draft([source]), separators=(",", ":"))))
        return httpx2.Response(200, content=data)

    factory = probe.DefaultAsyncHttpxClient
    monkeypatch.setattr(probe, "DefaultAsyncHttpxClient",
                        lambda **kw: factory(transport=httpx2.MockTransport(fake), **kw))
    code = probe.main()
    folder = tmp_path / "probe_outputs" / experiment
    evidence = json.loads((folder / (stage+".evidence.json")).read_bytes())
    with pytest.raises(FileExistsError):
        probe.main()
    assert evidence["api_requests"] == len(requests)
    if retest:
        assert before == {p.name: p.read_bytes() for p in source.iterdir()}
    if case in {"mismatch", "bad_parse"}:
        assert code == 1 and not requests
        return
    assert evidence["deadline_seconds"] == 90
    assert all(a["timeout_seconds"] == (30 if text else 60) for a in evidence["attempts"])
    if text:
        assert code == 0 and len(requests) == 2, evidence
        assert all(r["model"] == "qwen3.7-plus" for r in requests)
        assert requests[0]["tool_choice"] == "auto" and evidence["native_count"] == 1
        assert evidence["results_matched"] and evidence["verifier_ok"] and evidence["analysis_result_valid"]
        if retest:
            assert evidence["run"] == "synthetic" and evidence["knowledge_version"] == "v1.4"
            assert evidence["attempts"][1]["response_format"] == "json_object"
            assert not evidence["attempts"][1]["registered"]
            assert evidence["tool_call_ids"] == {"c1": "call_1"}
            result = json.loads((folder / "personal.private.json").read_bytes())
            assert result["profile_reports"][0]["profile_id"] == "demo_1"
            assert result["label_versions"] == [{"product_id": probe.PRODUCT, "revision": 1}]
        else:
            assert evidence["label_origin"].startswith("synthetic:")
        return
    req, = requests
    assert req["max_tokens"] == 8192 and req["model"] == "qwen4-max" and "temperature" not in req
    assert req["enable_thinking"] is False and req["stream"]
    content = req["messages"][0]["content"]
    assert "no indentation" in content[0]["text"] and "nested parentheses" in content[0]["text"]
    final = base64.b64decode(content[2]["image_url"]["url"].split(",")[1])
    assert evidence["image"]["after"]["sha256"] == sha256(final).hexdigest()
    private = folder / "parse.private.json"
    event, = evidence["attempts"]
    if case == "cut":
        assert code == 1 and not private.exists() and "structure" not in evidence
        assert event["whitespace_chars"] == 3 and event["line_feeds"] == 1
        assert event["content_chars"] == len(fragment) and event["finish_reason"] == "length"
    else:
        assert code == 0 and evidence["structure"]["field_counts"]["ingredients"] == 1
        assert sha256(private.read_bytes()).hexdigest() == evidence["parse_sha256"]
        assert json.loads(private.read_bytes())["label"]["sources"][0]["sha256"] == probe.CROP_SHA256
