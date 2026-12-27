"""Pure admission checks and ASGI calls with no provider configured."""
from starlette.exceptions import HTTPException
from fastapi.testclient import TestClient
import pytest
from app.main import Admission, create_app
from app.config import load_settings


def test_limits():
    gate = Admission(None, capacity=2)
    gate.enter("a",0)
    gate.enter("b",0)
    with pytest.raises(HTTPException) as caught:
        gate.enter("a",1)
    assert caught.value.status_code == 429
    gate.active = 0
    with pytest.raises(HTTPException):
        gate.enter("c",599)
    gate.enter("c",600)
    assert len(gate.windows)==1
    for _ in range(9):
        gate.active = 0
        gate.enter("c",601)
    with pytest.raises(HTTPException):
        gate.enter("c",1199)
    gate.enter("c",1200)


@pytest.mark.parametrize("limit,count",[(None,10),(2,2),(0,0)])
def test_asgi_admission(limit,count):
    config = load_settings(None, {} if limit is None else {"MODEL_REQUEST_LIMIT":str(limit)})
    app=create_app(config)
    with TestClient(app) as client:
        for i in range(count+1):
            path="analyze" if i%2 else "labels/parse"
            r=client.post("/api/v1/"+path,headers={"X-Forwarded-For":f"192.0.2.{i}"})
            assert r.status_code==(422 if i<count else 429)
        assert r.json()["code"]=="rate_limited"
        assert app.state.admission.active==0 and app.state.model_gate._value==2
        assert client.get("/healthz").status_code==client.get("/api/v1/catalog").status_code==200
    with pytest.raises(ValueError):
        load_settings(None, {"MODEL_REQUEST_LIMIT":"-1"})


@pytest.mark.parametrize("limit,active,requests,expected",[
    (1,0,0,"额度已用完"),(None,2,0,"同时处理"),(None,0,9,"请求次数")])
def test_admission_after_mock_parse(limit,active,requests,expected):
    from test_labels import FakeModel, image_bytes
    from test_agent import payload
    mock=FakeModel()
    config=load_settings(None,{} if limit is None else {"MODEL_REQUEST_LIMIT":str(limit)})
    app=create_app(config,model_client=mock)
    with TestClient(app) as client:
        for _ in range(requests):
            assert client.post("/api/v1/analyze").status_code==422
        parsed=client.post("/api/v1/labels/parse",data=dict(request_id="parse",product_id="A",previous_label=""),
                           files={"images":("label.png",image_bytes(),"image/png")})
        assert parsed.status_code==200
        app.state.admission.active=active
        result=client.post("/api/v1/analyze",json=payload(task="follow_up",question="热量多少？",
                           labels=[parsed.json()["label"]]))
        assert result.status_code==429 and expected in result.json()["message"]
        assert result.json()["retryable"]==(limit is None)
        assert len(mock.calls)==1


def test_source_table_capacity_is_not_concurrency():
    app = create_app(load_settings(None, {}))
    app.state.admission = Admission(None, capacity=1)
    from time import monotonic
    app.state.admission.enter("other", monotonic())
    app.state.admission.active = 0
    with TestClient(app) as client:
        response = client.post("/api/v1/analyze")
    assert response.status_code == 429
    assert "来源记录已满" in response.json()["message"]


@pytest.mark.parametrize("endpoint", ["parse", "analyze"])
def test_provider_rate_limit_is_sanitized_and_distinct(endpoint):
    from test_agent import httpx2, payload, sdk
    from test_labels import post
    from test_model_client import client_for

    attempts = []

    def handler(request):
        attempts.append(True)
        return httpx2.Response(429, json={"error": {"message": "PRIVATE_BODY"}},
                               headers={"x-provider-secret": "PRIVATE_HEADER"})

    model = client_for(handler) if endpoint == "parse" else sdk(handler)
    with TestClient(create_app(load_settings(None, {}), model_client=model)) as client:
        response = post(client) if endpoint == "parse" else client.post("/api/v1/analyze", json=payload())
    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited" and response.json()["retryable"]
    assert "模型供应商" in response.json()["message"]
    assert "PRIVATE" not in response.text and "x-provider-secret" not in response.headers
    assert len(attempts) == (2 if endpoint == "parse" else 1)
