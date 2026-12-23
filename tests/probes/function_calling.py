"""Manual native tool-calling probe using only a synthetic fixture."""

import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import platform
import re
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4

from dotenv import dotenv_values
from jsonschema import Draft202012Validator, ValidationError
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    DefaultAsyncHttpxClient,
)
from referencing.exceptions import Unresolvable


ROOT = Path(__file__).resolve().parents[2]
TOOL_NAME = "lookup_ingredients"
FIXTURE_ARGS = {"product_id": "synthetic_probe_product", "query": None}
MODEL_ID = re.compile(r"qwen[A-Za-z0-9._-]{0,90}")
FINISH_REASONS = {"stop", "length", "tool_calls", "content_filter", "function_call"}


class ProbeFailure(Exception):
    """A fixed diagnostic that is safe to include in the report."""


class ArgumentFailure(ProbeFailure):
    def __init__(self, category, path, message, **details):
        super().__init__(message)
        self.diagnostic = {
            "category": category, "path": path, "message": message, **details
        }


def load_config():
    env_file = ROOT / ".env"
    defaults = dotenv_values(ROOT / ".env.example")
    defaults.pop("MODEL_API_KEY")
    values = dotenv_values(env_file, encoding="utf-8-sig", interpolate=False)
    missing = {key: value for key, value in defaults.items() if key not in values}
    if missing:
        with env_file.open("a+b") as config:
            if config.tell():
                config.seek(-1, os.SEEK_END)
                if config.read(1) != b"\n":
                    config.write(b"\n")
            config.write("".join(f"{key}={value}\n" for key, value in missing.items()).encode())
        values.update(missing)
    if values["MODEL_BASE_URL"] != defaults["MODEL_BASE_URL"]:
        raise ProbeFailure("MODEL_BASE_URL does not match the requested DashScope endpoint")
    key = values.get("MODEL_API_KEY") or os.environ.get("MODEL_API_KEY")
    if not key:
        raise ProbeFailure("MODEL_API_KEY is missing or empty")
    model = values["TEXT_MODEL"] or ""
    if not MODEL_ID.fullmatch(model) or key in model:
        raise ProbeFailure("TEXT_MODEL is missing or is not a Qwen model ID")
    budgets = []
    for name, cap in (("MODEL_TIMEOUT_SECONDS", 30), ("REQUEST_DEADLINE_SECONDS", 90)):
        try:
            seconds = float(values[name])
        except (TypeError, ValueError):
            raise ProbeFailure(f"{name} must be a positive number") from None
        if not math.isfinite(seconds) or seconds <= 0:
            raise ProbeFailure(f"{name} must be a positive number")
        budgets.append(min(seconds, cap))
    return values["MODEL_BASE_URL"], key, model, *budgets


def load_contract():
    contract = json.loads((ROOT / "schemas" / "contract.json").read_bytes())
    Draft202012Validator.check_schema(contract)
    validator = Draft202012Validator(contract)
    args = validator.evolve(schema={"$ref": "#/$defs/LookupArgs"})
    result = validator.evolve(schema={
        "type": "array", "items": {"$ref": "#/$defs/IngredientNote"}
    })
    parameters = deepcopy(contract["$defs"]["LookupArgs"])
    # The provider receives standalone parameters; local validation uses the original ref.
    product_id = parameters["properties"]["product_id"]
    id_ref = product_id.pop("$ref")
    if id_ref != "#/$defs/Id" or product_id:
        raise ProbeFailure("Unexpected product_id reference or sibling constraints")
    parameters["properties"]["product_id"] = deepcopy(contract["$defs"]["Id"])
    return args, result, {"type": "function", "function": {
        "name": TOOL_NAME,
        "description": (
            "Read ingredients from the synthetic probe fixture only. "
            "query=null means look up ALL ingredients of the product. "
            "For a specific keyword, query must be a string of 1–100 characters. "
            "An empty string is invalid. No real food lookup is supported."
        ),
        "parameters": parameters,
    }}


def lookup_fixture(args):
    if args != FIXTURE_ARGS:
        raise ProbeFailure("Tool arguments do not select the synthetic fixture")
    return [{
        "field_id": "synthetic_probe_field",
        "kind": "explanation",
        "text": f"SYNTHETIC_TEST_{uuid4().hex}",
        "rule_ids": [],
    }]


def validate_call(call, args_validator, record):
    if call.type != "function" or call.function.name != TOOL_NAME:
        raise ProbeFailure("Unexpected tool type or name")
    record["tool_name"] = TOOL_NAME
    if not call.id or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", call.id):
        raise ProbeFailure("Missing or invalid tool_call_id")
    record["tool_call_id_valid"] = True
    record["expected_synthetic_arguments"] = FIXTURE_ARGS
    args = decode_arguments(call.function.arguments)
    record["received_argument_shape"] = argument_shape(args)
    try:
        args_validator.validate(args)
    except ValidationError as error:
        raise describe_schema_error(error) from None
    except Unresolvable as error:
        raise ArgumentFailure(
            "schema_engine", "$", "LookupArgs could not resolve a local Schema reference",
            exception=type(error).__name__,
        ) from None
    except Exception as error:
        raise ArgumentFailure(
            "schema_engine", "$", "LookupArgs validator could not evaluate the arguments",
            exception=type(error).__name__,
        ) from None
    record["lookup_args_valid"] = True
    return args


def decode_arguments(raw):
    def reject_non_json_constant(_):
        raise ValueError("Non-JSON numeric constant")

    if not isinstance(raw, str):
        raise ArgumentFailure("json_parse", "$", "Tool arguments are not JSON text")
    try:
        return json.loads(raw, parse_constant=reject_non_json_constant)
    except json.JSONDecodeError as error:
        raise ArgumentFailure(
            "json_parse", "$", error.msg, line=error.lineno, column=error.colno,
            offset=error.pos,
        ) from None
    except ValueError:
        raise ArgumentFailure("json_parse", "$", "Invalid JSON numeric value") from None


def argument_shape(args):
    # Log only known fixture values and structural metadata for unexpected values.
    if not isinstance(args, dict):
        return {"root_type": type(args).__name__}
    shape = {"extra_field_count": len(args.keys() - FIXTURE_ARGS.keys())}
    for field, expected in FIXTURE_ARGS.items():
        if field not in args:
            shape[field] = {"present": False}
            continue
        value = args[field]
        shape[field] = {"type": type(value).__name__}
        if value == expected:
            shape[field]["value"] = expected
        elif isinstance(value, str):
            shape[field]["length"] = len(value)
            if field == "query":
                shape[field]["is_string_null"] = value == "null"
    return shape


def describe_schema_error(error):
    # ValidationError.message can embed untrusted argument values or property names.
    path = "$" + "".join(
        f".{item}" if isinstance(item, str) and item in FIXTURE_ARGS else ".[redacted]"
        for item in error.absolute_path
    )
    rule = error.validator
    if rule == "required":
        missing = [name for name in error.validator_value if name not in error.instance]
        return ArgumentFailure(
            "args_schema", path, "Missing required LookupArgs properties",
            rule=rule, missing_paths=[f"{path}.{name}" for name in missing],
        )
    messages = {
        "additionalProperties": "LookupArgs does not allow extra properties",
        "pattern": "Expected 1–64 ASCII letters, digits, underscores or hyphens",
        "type": f"Expected JSON type {error.validator_value}",
        "anyOf": "Expected JSON null or a string from 1 to 100 characters",
    }
    return ArgumentFailure(
        "args_schema", path, messages.get(rule, "Value does not satisfy LookupArgs"),
        rule=rule,
        failed_branches=[item.validator for item in error.context],
    )


def check_offline():
    args, result, tool = load_contract()
    provider_args = Draft202012Validator(tool["function"]["parameters"])
    cases = (
        ("valid_null", FIXTURE_ARGS, True),
        ("valid_string", {**FIXTURE_ARGS, "query": "synthetic_term"}, True),
        ("missing_query", {"product_id": FIXTURE_ARGS["product_id"]}, False),
        ("unexpected_property", {**FIXTURE_ARGS, "extra": False}, False),
        ("wrong_query_type", {**FIXTURE_ARGS, "query": 7}, False),
        ("invalid_product_id", {**FIXTURE_ARGS, "product_id": "invalid id"}, False),
    )
    for name, example, valid in cases:
        if args.is_valid(example) != valid or provider_args.is_valid(example) != valid:
            raise ProbeFailure(f"Unexpected validation result for {name}")
        print(f"{name}: {'accepted' if valid else 'rejected'} by both Schemas")
    result.validate(lookup_fixture(FIXTURE_ARGS))

    broken_ref = args.evolve(schema={"$ref": "#/$defs/DoesNotExist"})
    for raw, validator, expected in (
        ("{", args, "json_parse"),
        ('{"product_id":"synthetic_probe_product"}', args, "args_schema"),
        (json.dumps(FIXTURE_ARGS), broken_ref, "schema_engine"),
    ):
        call = SimpleNamespace(
            type="function", id="synthetic_call",
            function=SimpleNamespace(name=TOOL_NAME, arguments=raw),
        )
        record = {}
        try:
            validate_call(call, validator, record)
        except ArgumentFailure as error:
            if error.diagnostic["category"] != expected:
                raise ProbeFailure(f"Expected {expected} diagnostic") from None
            print(json.dumps({**record, "diagnostic": error.diagnostic}))
        else:
            raise ProbeFailure(f"Missing {expected} diagnostic")
    print("Draft 2020-12 schema and synthetic fixture checked; zero model requests.")


async def run_live(record):
    try:
        args_validator, result_validator, tool = load_contract()
    except Exception as error:
        raise ArgumentFailure(
            "schema_engine", "$", "Could not load or configure the formal Schema",
            exception=type(error).__name__,
        ) from None
    record["draft_2020_12_valid"] = True
    base_url, key, model, call_timeout, total_timeout = load_config()
    record["requested_model"] = model
    record["per_request_timeout_seconds"] = call_timeout
    record["deadline_seconds"] = total_timeout
    messages = [{"role": "user", "content": (
        "Synthetic test only. Look up ALL ingredients of the test product "
        "synthetic_probe_product using lookup_ingredients. "
        "After the tool returns, reply with only the exact text field of its first item."
    )}]
    deadline = perf_counter() + total_timeout
    async with AsyncOpenAI(
        base_url=base_url,
        api_key=key,
        max_retries=0,
        timeout=call_timeout,
        http_client=DefaultAsyncHttpxClient(follow_redirects=False),
    ) as client:
        async def request(stage):
            timeout = min(call_timeout, deadline - perf_counter())
            if timeout <= 0:
                raise ProbeFailure("Overall deadline expired")
            event = {"stage": stage, "usage": None, "finish_reason": None, "model": None}
            record["requests"].append(event)
            started = perf_counter()
            try:
                async with asyncio.timeout(timeout):
                    response = await client.chat.completions.create(
                        model=model,
                        messages=messages,
                        tools=[tool],
                        tool_choice="auto",
                        extra_body={"enable_thinking": False},
                        max_tokens=512,
                        timeout=timeout,
                    )
            finally:
                event["seconds"] = round(perf_counter() - started, 3)
            if response.model and MODEL_ID.fullmatch(response.model) and key not in response.model:
                event["model"] = response.model
            if response.usage:
                event["usage"] = {
                    name: getattr(response.usage, name)
                    for name in ("prompt_tokens", "completion_tokens", "total_tokens")
                }
            if len(response.choices) != 1:
                raise ProbeFailure("Expected exactly one completion choice")
            choice = response.choices[0]
            if choice.finish_reason in FINISH_REASONS:
                event["finish_reason"] = choice.finish_reason
            return choice

        first = await request("tool_selection")
        calls = first.message.tool_calls or []
        record["tool_call_count"] = len(calls)
        if len(calls) != 1:
            raise ProbeFailure("Expected exactly one native tool call")
        call = calls[0]
        args = validate_call(call, args_validator, record)
        result = lookup_fixture(args)
        record["tool_arguments"] = args
        result_validator.validate(result)
        record["local_tool_executed_and_result_valid"] = True

        messages.extend([
            {
                "role": "assistant",
                "content": first.message.content,
                "tool_calls": [{
                    "id": call.id,
                    "type": "function",
                    "function": {"name": TOOL_NAME, "arguments": call.function.arguments},
                }],
            },
            {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)},
        ])
        record["matching_tool_call_id_in_followup"] = True
        final = await request("tool_result_followup")
        record["tool_result_followup_received"] = True
        answer = (final.message.content or "").strip()
        if final.finish_reason != "stop" or final.message.tool_calls:
            raise ProbeFailure("Follow-up did not finish with a final text answer")
        if answer != result[0]["text"]:
            raise ProbeFailure("Final answer did not reproduce the synthetic tool marker")
        record["final_response"] = answer


def main():
    # SDK and dotenv diagnostics may otherwise include request or config details.
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Allow up to two billable requests")
    options = parser.parse_args()
    if not options.live:
        check_offline()
        return 0

    record = {
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "passed": False,
        "requests": [],
        "cost": None,
    }
    started = perf_counter()
    try:
        asyncio.run(run_live(record))
        record["passed"] = True
    except ArgumentFailure as error:
        record["failure"] = error.diagnostic
    except ProbeFailure as error:
        record["failure"] = str(error)
    except (TimeoutError, APITimeoutError):
        record["failure"] = "Request timed out"
    except APIStatusError as error:
        record["failure"] = f"API returned HTTP {error.status_code}"
        if error.code in (
            "InvalidApiKey", "ModelNotFound", "AccessDenied", "InvalidParameter",
            "Arrearage", "Throttling.RateQuota", "invalid_api_key", "model_not_found",
        ):
            record["provider_error_code"] = error.code
    except APIConnectionError:
        record["failure"] = "Could not connect to the model endpoint"
    except Exception as error:
        record["failure"] = f"Probe failed ({type(error).__name__})"
    record["elapsed_seconds"] = round(perf_counter() - started, 3)
    print(json.dumps(record, indent=2))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
