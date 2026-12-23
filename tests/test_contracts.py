"""Synthetic structural contract cases only. No model, image or network calls."""

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from pydantic import TypeAdapter, ValidationError
import pytest

from app import contracts


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas/contract.json").read_bytes())
DEFINITIONS = SCHEMA["$defs"]
APPENDIX = json.loads((ROOT / "tests/fixtures/contract_synthetic.json").read_bytes())


def resolve(schema):
    if "$ref" in schema:
        return DEFINITIONS[schema["$ref"].removeprefix("#/$defs/")]
    return schema


def synthetic_value(schema):
    schema = resolve(schema)
    if "anyOf" in schema:
        return synthetic_value(schema["anyOf"][0])
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema["type"]
    if kind == "object":
        return {key: synthetic_value(value) for key, value in schema["properties"].items()}
    if kind == "array":
        return [synthetic_value(schema["items"]) for _ in range(schema["minItems"])]
    if kind == "string":
        if "pattern" in schema:
            return "a" * (64 if "64}" in schema["pattern"] else 1)
        return "测" * schema.get("minLength", 1)
    if kind in {"integer", "number"}:
        return schema.get("minimum", 0)
    return {"null": None, "boolean": False}[kind]


def candidates(schema):
    """Finite JSON-tree boundary inputs, including values Pydantic might coerce."""
    schema = resolve(schema)
    yield "synthetic_base", synthetic_value(schema)
    for index, value in enumerate((None, True, False, 0, 1, 1.0, 1.5, -1, "1", "", [], {})):
        yield f"type_{index}", value
    if "anyOf" in schema:
        for index, branch in enumerate(schema["anyOf"]):
            for label, value in candidates(branch):
                yield f"union_{index}_{label}", value
        return
    if "enum" in schema:
        for index, value in enumerate(schema["enum"]):
            yield f"enum_{index}", value
        yield "invalid_enum", "SYNTHETIC_INVALID_ENUM"
    if schema.get("type") == "string":
        for key in ("minLength", "maxLength"):
            if key in schema:
                for offset in (-1, 0, 1):
                    length = schema[key] + offset
                    if length >= 0:
                        yield f"{key}_{offset}", "测" * length
        if "pattern" in schema:
            for index, value in enumerate((
                "a", "a" * 64, "a" * 65, "a-b_0", "bad id", "中文",
                "a\n", "a" * 64 + "\n", "A" * 64, "g" * 64,
            )):
                yield f"pattern_{index}", value
    if schema.get("type") == "array":
        for key in ("minItems", "maxItems"):
            for offset in (-1, 0, 1):
                length = schema[key] + offset
                if length >= 0:
                    yield f"{key}_{offset}", [
                        synthetic_value(schema["items"]) for _ in range(length)
                    ]
        yield "bad_array_item", [None]
    if schema.get("type") in {"number", "integer"}:
        yield "fractional_number", 0.25
        yield "large_json_integer", 10**80
        for key in ("minimum", "maximum"):
            if key in schema:
                for offset in (-1, 0, 1):
                    yield f"{key}_{offset}", schema[key] + offset


def contract_cases():
    for name, schema in DEFINITIONS.items():
        for label, data in candidates(schema):
            yield pytest.param(name, data, id=f"{name}-{label}")
        if schema.get("type") != "object":
            continue
        base = synthetic_value(schema)
        for field, field_schema in schema["properties"].items():
            missing = deepcopy(base)
            del missing[field]
            yield pytest.param(name, missing, id=f"{name}-{field}-missing_required")
            for label, value in candidates(field_schema):
                data = deepcopy(base)
                data[field] = value
                yield pytest.param(name, data, id=f"{name}-{field}-{label}")
        extra = {**base, "synthetic_extra": False}
        yield pytest.param(name, extra, id=f"{name}-extra_property")


@lru_cache
def adapter(name):
    return TypeAdapter(contracts.CONTRACT_TYPES[name])


@lru_cache
def validator(name):
    return Draft202012Validator(SCHEMA).evolve(schema={"$ref": f"#/$defs/{name}"})


def check_parity(name, data, expected=None):
    formal_valid = validator(name).is_valid(data)
    if expected is not None:
        assert formal_valid is expected
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
    for method, value in (
        (adapter(name).validate_python, data),
        (adapter(name).validate_json, payload),
    ):
        try:
            parsed = method(value)
        except ValidationError:
            assert not formal_valid, f"{name}: Pydantic rejected a Schema-valid input"
        else:
            assert formal_valid, f"{name}: Pydantic accepted a Schema-invalid input"
            serialized = adapter(name).dump_python(parsed, mode="json")
            assert validator(name).is_valid(serialized)
            assert serialized == data  # integer 1 and mathematically integral 1.0 agree


def test_all_formal_definitions_covered():
    Draft202012Validator.check_schema(SCHEMA)
    assert set(contracts.CONTRACT_TYPES) == set(DEFINITIONS)
    for name, schema in DEFINITIONS.items():
        model = contracts.CONTRACT_TYPES[name]
        if schema.get("type") == "object":
            assert set(model.model_fields) == set(schema["properties"])
            assert all(field.is_required() for field in model.model_fields.values())
            assert model.model_config["extra"] == "forbid"


@pytest.mark.parametrize("name,data", list(contract_cases()))
def test_synthetic_structural_parity(name, data):
    check_parity(name, data)


@pytest.mark.parametrize("fixture", APPENDIX, ids=[item["definition"] for item in APPENDIX])
def test_appendix_b_synthetic_examples(fixture):
    assert fixture["synthetic"] is True
    check_parity(fixture["definition"], fixture["data"], expected=True)


def test_synthetic_catalog_with_no_examples():
    catalog = synthetic_value(DEFINITIONS["Catalog"])
    catalog["examples"] = []
    check_parity("Catalog", catalog, expected=True)


def test_nested_extra_field_rejected():
    request = deepcopy(APPENDIX[1]["data"])
    request["labels"][0]["fields"][0]["observation"]["synthetic_extra"] = True
    check_parity("AnalyzeRequest", request, expected=False)


@pytest.mark.parametrize("revision,valid", [
    (1, True), (1.0, True), (1.5, False), ("1", False), (True, False), (0, False),
])
def test_json_schema_integer_semantics(revision, valid):
    check_parity("LabelVersion", {"product_id": "synthetic", "revision": revision}, valid)


def test_cross_field_constraints_are_explicitly_pending():
    # This is structurally legal and semantically illegal. Neither structural
    # validator should silently claim to enforce the pending request rules.
    request = deepcopy(APPENDIX[1]["data"])
    request["task"] = "compare"  # still only one product
    request["mode"] = "general"  # still contains a profile
    check_parity("AnalyzeRequest", request, expected=True)
