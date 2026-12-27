"""Offline HTTP behavior only; synthetic failures never enter production routes."""

import json
from pathlib import Path
import socket

from fastapi import HTTPException
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
import pytest

from app.config import load_settings
from app.contracts import Catalog, Error
from app.main import create_app


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas/contract.json").read_bytes())
ERROR_VALIDATOR = Draft202012Validator({
    "$ref": "#/$defs/Error", "$defs": SCHEMA["$defs"],
})


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    original_connect = socket.socket.connect

    def blocked(*args, **kwargs):
        raise AssertionError("Offline HTTP tests must not connect to external services")

    def connect(sock, address):
        # Windows asyncio creates an internal loopback socket pair. TestClient
        # itself uses ASGI in memory; this exception only permits that plumbing.
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return original_connect(sock, address)
        return blocked()

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", blocked)


@pytest.fixture
def service():
    return create_app(load_settings(env_file=None, environ={}))


@pytest.fixture
def client(service):
    with TestClient(service, raise_server_exceptions=False) as http:
        yield http


def assert_error(response, status, code, retryable=False):
    assert response.status_code == status
    assert response.headers["content-type"] == "application/json"
    payload = response.json()
    ERROR_VALIDATOR.validate(payload)
    Error.model_validate(payload)
    assert payload["code"] == code
    assert payload["request_id"] is None
    assert payload["retryable"] is retryable
    return payload


def test_health_without_model_configuration(client, service):
    assert not service.state.settings.model_api_key.get_secret_value()
    assert service.state.settings.model_base_url == ""
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_workbench_and_styles_load_without_results(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'name="viewport"' in response.text
    assert "通用速查" in response.text
    assert '<script type="module" src="/static/app.js"></script>' in response.text
    modules = {}
    for module in ("app", "api", "render", "state", "images", "crop", "navigation", "agent", "reports",
                   "profiles", "trace", "selection", "references", "validation", "schema"):
        script = client.get(f"/static/{module}.js")
        modules[module] = script.text
        assert script.status_code == 200
        assert "javascript" in script.headers["content-type"]
        assert all(token not in script.text for token in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval("))
    schema = json.loads(modules["schema"].split("export const definitions = ")[1].strip().removesuffix(";"))
    for key, definition in schema.items():
        assert definition == SCHEMA["$defs"][key]
    for root in ("Catalog", "ParseResponse", "Label", "AnalysisResult", "AnalyzeRequest"):
        assert root in schema
    refs = json.loads(modules["references"].split("export const references = ")[1].strip().removesuffix(";"))
    for key, filename, identifier, fields in [
        ("sources", "sources.json", "source_id", ["title", "url", "locator"]),
        ("rules", "knowledge.json", "rule_id", ["locator", "source_ids", "conditions"]),
    ]:
        rows = json.loads((ROOT / "data" / filename).read_bytes())
        if key == "rules":
            rows = rows["rules"]
        assert refs[key] == {r[identifier]: {k: r[k] for k in fields} for r in rows}
    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")


def test_no_real_evaluation(client):
    payload = assert_error(client.get("/api/v1/evaluation/latest"), 404, "not_found")
    assert "尚无实际运行" in payload["message"]


def test_catalog_offline(client):
    response = client.get("/api/v1/catalog")
    assert response.status_code == 200
    data = response.json()
    Draft202012Validator({"$ref": "#/$defs/Catalog", "$defs": SCHEMA["$defs"]}).validate(data)
    catalog = Catalog.model_validate(data)
    assert [item.example_id for item in catalog.examples] == ["weight-control-yogurt", "allergen-noodles"]
    for item in catalog.examples:
        product, = item.products
        assert product.slot == "A"
        path, = product.image_paths
        assert path == f"/static/examples/{item.example_id}.webp"
        image = client.get(path)
        assert image.status_code == 200 and image.headers["content-type"] == "image/webp"
    knowledge = json.loads((ROOT / "data/knowledge.json").read_bytes())
    for field in ("allergen_options", "nutrition_options"):
        assert data[field] == knowledge[field]
        assert len(data[field]) == 8
    assert [(p.profile_id, p.nickname, p.is_demo, p.allergen_focus, p.ingredient_focus, p.nutrition_focus)
            for p in catalog.demo_profiles] == [
        ("demo_1", "演示成员·乳成分关注", True, ["milk"], ["白砂糖"], ["sugar"]),
        ("demo_2", "演示成员·花生/大豆关注", True, ["peanut", "soy"], [], ["sodium"]),
        ("demo_3", "演示成员·蛋/谷物关注", True, ["egg", "gluten_cereals"], [], ["protein", "fat"]),
    ]


@pytest.mark.parametrize("broken", ["knowledge.json", "sources.json", "demo_profiles.json"])
def test_catalog_corrupt_data(client, tmp_path, monkeypatch, broken):
    for name in ("knowledge.json", "sources.json", "demo_profiles.json"):
        (tmp_path / name).write_bytes(b"{" if name == broken else (ROOT / "data" / name).read_bytes())
    monkeypatch.setattr("app.main.DATA_DIR", tmp_path)
    assert_error(client.get("/api/v1/catalog"), 500, "schema_error")


def test_analyze_requires_json_input(client):
    assert_error(client.post("/api/v1/analyze"), 422, "invalid_input")


def test_parse_requires_form_input(client):
    assert_error(client.post("/api/v1/labels/parse"), 422, "invalid_input")


@pytest.mark.parametrize("path", [
    "/absent", "/static/absent.css", "/static/../config.py",
    "/.env", "/docs/新建 文本文档.txt", "/schemas/contract.json",
])
def test_missing_and_private_resources_are_not_served(client, path):
    assert_error(client.get(path), 404, "not_found")


def test_method_not_allowed_is_formal_error(client):
    assert_error(client.post("/healthz"), 405, "invalid_input")


@pytest.mark.parametrize("status,code,retryable", [
    (400, "invalid_input", False), (413, "too_large", False),
    (429, "rate_limited", True), (502, "provider_unavailable", True),
    (503, "provider_unavailable", True), (504, "timeout", True),
])
def test_http_error_details_are_sanitized(service, status, code, retryable):
    @service.get("/synthetic-error")
    async def synthetic_error():
        raise HTTPException(status, detail="SYNTHETIC_PRIVATE_PROVIDER_BODY")

    with TestClient(service) as http:
        response = http.get("/synthetic-error")
    assert_error(response, status, code, retryable)
    assert "SYNTHETIC_PRIVATE" not in response.text


def test_input_validation_is_sanitized(service):
    @service.get("/synthetic-input")
    async def synthetic_input(value: int):
        return {"value": value}

    with TestClient(service) as http:
        response = http.get("/synthetic-input", params={"value": "SYNTHETIC_PRIVATE_INPUT"})
    assert_error(response, 422, "invalid_input")
    assert "SYNTHETIC_PRIVATE" not in response.text


def test_internal_exception_is_sanitized(service):
    @service.get("/synthetic-failure")
    async def synthetic_failure():
        raise RuntimeError("SYNTHETIC_PRIVATE_EXCEPTION")

    with TestClient(service, raise_server_exceptions=False) as http:
        response = http.get("/synthetic-failure")
    assert_error(response, 500, "internal_error")
    assert "SYNTHETIC_PRIVATE" not in response.text
    assert "Traceback" not in response.text


def test_invalid_response_is_not_returned(service):
    @service.get("/synthetic-output", response_model=Error)
    async def synthetic_output():
        return {"secret": "SYNTHETIC_PRIVATE_OUTPUT"}

    with TestClient(service, raise_server_exceptions=False) as http:
        response = http.get("/synthetic-output")
    assert_error(response, 500, "schema_error")
    assert "SYNTHETIC_PRIVATE" not in response.text
