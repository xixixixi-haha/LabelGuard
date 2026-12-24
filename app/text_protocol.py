"""Native Chat Completions protocol and one shared analysis/correction budget."""

import asyncio
from dataclasses import dataclass
import json
import re
from time import monotonic

from jsonschema import Draft202012Validator

from app.config import ROOT
from app.contracts import TraceEvent
from app.label_validation import new_id
from app.model_client import ModelFailure
from app.tools import TOOL_ARGS


FORMAL = Draft202012Validator(json.loads((ROOT / "schemas/contract.json").read_bytes()))


def validator(name):
    return FORMAL.evolve(schema={"$ref": "#/$defs/" + name})


def expand(node):
    if isinstance(node, list):
        return [expand(value) for value in node]
    if isinstance(node, dict):
        if "$ref" in node:
            return expand(FORMAL.schema["$defs"][node["$ref"].split("/")[-1]])
        return {key: expand(value) for key, value in node.items()}
    return node


DESCRIPTIONS = {
    "lookup_ingredients": "查当前商品配料和声明，完整检索显式传 query=null，释义传非空术语。",
    "normalize_nutrition": "按标签计量基准归一化营养值。",
    "screen_profile": "筛查一个当前商品和一位已选成员。",
    "compare_products": "按请求中的 A、B 顺序对比，通用或家庭传 profile_id=null，个人传成员 ID。",
}
TOOLS = [{"type": "function", "function": {
    "name": name, "description": DESCRIPTIONS[name],
    "parameters": expand(FORMAL.schema["$defs"][args.__name__]),
}} for name, args in TOOL_ARGS.items()]


def record(trace, kind, name, start, status="ok", *, origin="program", detail=None, reply=None):
    trace.append(TraceEvent(
        event_id=new_id("evt_"), kind=kind, name=name, status=status, origin=origin,
        duration_ms=int((monotonic() - start) * 1000), detail=detail,
        model=reply.model if reply else None, usage=reply.usage if reply else None,
    ))


@dataclass
class Budget:
    deadline: float
    trace: list
    attempts: int = 0
    rounds: int = 0
    calls: int = 0
    correction_used: bool = False

    def remaining(self):
        seconds = self.deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError
        return seconds

    def stop(self, reason):
        raise ModelFailure(reason=reason)

    def accept(self, batch, seen):
        # Validate every envelope before dispatching even the first call.
        if self.rounds >= 2 or self.calls + len(batch) > 16:
            self.stop("tool_budget")
        self.rounds += 1
        self.calls += len(batch)
        for call in batch:
            identifier = call.get("id")
            function = call.get("function")
            if (not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identifier)
                    or identifier in seen or call.get("type") != "function"
                    or not isinstance(function, dict) or not isinstance(function.get("name"), str)
                    or function["name"] not in TOOL_ARGS or not isinstance(function.get("arguments"), str)):
                self.stop("invalid_tool_call")
            seen.add(identifier)

    async def request(self, state, messages, *, allow_tools=False, correction=False):
        self.remaining()
        if self.correction_used or self.attempts >= (4 if correction else 3):
            self.stop("api_budget")
        if allow_tools and (correction or self.rounds >= 2 or self.calls >= 16):
            self.stop("tool_budget")
        async with state.model_gate:
            timeout = min(state.settings.model_timeout_seconds, self.remaining())
            self.attempts += 1
            self.correction_used = correction
            start = monotonic()
            reply = None
            status = "error"
            name = "correct" if correction else "select_tools" if allow_tools else "generate"
            try:
                async with asyncio.timeout(timeout):
                    reply = await state.model_client.text(list(messages), TOOLS if allow_tools else None, timeout)
                if monotonic() - start >= timeout:
                    raise TimeoutError
                if not allow_tools and reply.tool_calls:
                    raise ModelFailure(reason="invalid_tool_call")
                status = "ok"
                return reply
            except ModelFailure as error:
                reply = reply or error
                raise
            finally:
                record(self.trace, "model", name, start, status, reply=reply)
