"""Pinned SDK integration over a fake transport, never a live provider."""

import asyncio
import json

import httpx2
from pydantic import SecretStr
import pytest

from app.config import Settings
from app.images import PreparedImage
from app.model_client import ModelClient, ModelFailure


def settings():
    return Settings(model_base_url="https://synthetic.invalid/v1", model_api_key=SecretStr("SYNTHETIC_TEST_KEY"),
                    vision_model="configured_vision_id")


def sse(text="{}", finish="stop", done=True, usage=True):
    def chunk(choices, **kwargs):
        return "data: " + json.dumps(dict(id="synthetic", object="chat.completion.chunk", created=1,
                                          model="actual_synthetic_model", choices=choices, **kwargs)) + "\n\n"
    result = chunk([dict(index=0, delta={"content": text}, finish_reason=None)])
    if finish:
        result += chunk([dict(index=0, delta={}, finish_reason=finish)])
    if usage:
        result += chunk([], usage={"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})
    if done:
        result += "data: [DONE]\n\n"
    return result.encode()


def client_for(handler):
    return ModelClient(settings(), lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(handler), follow_redirects=False))


def execute(client, timeout=1):
    return asyncio.run(client.vision([("source_supplied", PreparedImage("a" * 64, "data:image/png;base64,AA=="))], timeout))


def test_exact_probe_parameters_and_actual_model_usage():
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        return httpx2.Response(200, content=sse(), headers={"content-type": "text/event-stream"})
    reply = execute(client_for(handler))
    assert reply.text == "{}" and reply.model == "actual_synthetic_model"
    assert reply.usage.input_tokens == 11 and reply.usage.output_tokens == 7
    assert reply.usage.cost is None and reply.usage.cost_kind == "unavailable"
    request = seen[0]
    assert request["model"] == "configured_vision_id"
    assert request["enable_thinking"] is False
    assert request["response_format"] == {"type": "json_object"}
    assert request["stream"] is True and request["stream_options"] == {"include_usage": True}
    assert request["max_tokens"] == 8192
    assert "source_supplied" in request["messages"][0]["content"][0]["text"]


@pytest.mark.parametrize("finish,done", [("length", True), (None, True), ("stop", False), ("content_filter", True)])
def test_truncation_missing_stop_and_missing_done_fail_even_if_json_valid(finish, done):
    with pytest.raises(ModelFailure) as caught:
        execute(client_for(lambda req: httpx2.Response(200, content=sse(finish=finish, done=done))))
    assert caught.value.status == 502 and caught.value.retry is False


def test_absent_usage_is_unknown_and_absent_model_not_substituted():
    body = sse(usage=False).replace(b'"actual_synthetic_model"', b'""')
    reply = execute(client_for(lambda req: httpx2.Response(200, content=body)))
    assert reply.usage is None and reply.model is None


@pytest.mark.parametrize("status,expected,retry", [(429, 429, True), (502, 502, True), (503, 502, True), (504, 504, False), (401, 502, False)])
def test_sdk_does_not_implicitly_retry_and_exceptions_are_sanitized(status, expected, retry):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx2.Response(status, json={"error": {"message": "SYNTHETIC_PRIVATE_PROVIDER_BODY"}})
    with pytest.raises(ModelFailure) as caught:
        execute(client_for(handler))
    assert len(calls) == 1
    assert caught.value.status == expected and caught.value.retry is retry
    assert "SYNTHETIC_PRIVATE" not in str(caught.value)


def test_actual_transport_timeout_is_not_retried():
    calls = []
    async def handler(request):
        calls.append(request)
        await asyncio.sleep(1)
        return httpx2.Response(200, content=sse())
    with pytest.raises(ModelFailure) as caught:
        # Allow SDK setup to finish before timing out inside the 1 s mock transport.
        execute(client_for(handler), timeout=0.2)
    assert caught.value.status == 504 and caught.value.retry is False
    assert len(calls) == 1


class InterruptedBody(httpx2.AsyncByteStream):
    async def __aiter__(self):
        yield sse(done=False)
        raise httpx2.ReadError("SYNTHETIC_PRIVATE_STREAM_FAILURE")


def test_stream_interruption_never_publishes_partial_json():
    with pytest.raises(ModelFailure) as caught:
        execute(client_for(lambda req: httpx2.Response(200, stream=InterruptedBody())))
    assert caught.value.status == 502 and caught.value.retry is False
    assert "SYNTHETIC_PRIVATE" not in str(caught.value)


def test_provider_key_echo_is_rejected():
    with pytest.raises(ModelFailure):
        execute(client_for(lambda req: httpx2.Response(200, content=sse(text='{"text":"SYNTHETIC_TEST_KEY"}'))))


def test_non_json_sse_fails_without_raw_exception_body():
    with pytest.raises(ModelFailure) as caught:
        execute(client_for(lambda req: httpx2.Response(200, content=b"data: SYNTHETIC_PRIVATE_INVALID\n\n")))
    assert "SYNTHETIC_PRIVATE" not in str(caught.value)
