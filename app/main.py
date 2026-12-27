"""Same-origin HTTP service."""

import asyncio
import mimetypes
from collections import deque
from time import monotonic
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.config import Settings, load_settings
from app.contracts import AnalysisResult, Catalog, Error, ParseResponse
from app.knowledge import DATA_DIR, KnowledgeLoadError, KnowledgeRepository
from app.label_validation import strict_json
from app.agent import analyze_request
from app.model_client import ModelClient
from app.parse_route import parse_request


STATIC = Path(__file__).resolve().parent / "static"
# Some Windows installations lack a WebP mapping for StaticFiles.
mimetypes.add_type("image/webp", ".webp")

# Do not forward exception details, request bodies or provider messages.
HTTP_ERRORS = {
    400: ("invalid_input", "请求无效。", False),
    404: ("not_found", "请求的资源不存在。", False),
    405: ("invalid_input", "此路径不支持该请求方法。", False),
    413: ("too_large", "请求超过允许的大小。", False),
    422: ("invalid_input", "请求不符合输入契约。", False),
    429: ("rate_limited", "请求受限，暂时无法确认具体原因。请稍后重试。", True),
    500: ("internal_error", "服务内部错误。", False),
    502: ("provider_unavailable", "模型服务不可用。", True),
    503: ("provider_unavailable", "模型服务暂不可用。", True),
    504: ("timeout", "请求超时，请稍后重试。", True),
}


def error_response(status: int, code: str, message: str, retryable: bool):
    # Reuse the strict formal model, including its enum and length validation.
    payload = Error(request_id=None, code=code, message=message, retryable=retryable)
    return JSONResponse(status_code=status, content=payload.model_dump(mode="json"))


class AdmissionDenied(HTTPException):
    # Keep provider errors and arbitrary exception detail out of the response.
    reasons = {
        "budget": "本服务的模型请求额度已用完，请联系服务管理员。",
        "busy": "当前同时处理的请求已达上限，请稍后重试。",
        "capacity": "服务的访问来源记录已满，请稍后重试。",
        "frequency": "短时间内请求次数已达上限，请稍后重试。",
    }

    def __init__(self, reason):
        self.reason = reason
        super().__init__(429)


class Admission:
    """Single event loop. Count both model endpoints in one rolling peer window."""
    def __init__(self, limit, capacity=4096):
        self.remaining = limit
        self.capacity = capacity
        self.windows = {}
        self.active = 0

    def enter(self, peer, now):
        if self.remaining == 0:
            raise AdmissionDenied("budget")
        if self.active >= 2:
            raise AdmissionDenied("busy")
        if len(self.windows) >= self.capacity:
            self.windows = {ip: times for ip, times in self.windows.items() if times[-1] > now - 600}
            if peer not in self.windows and len(self.windows) >= self.capacity:
                raise AdmissionDenied("capacity")
        times = self.windows.setdefault(peer, deque())
        while times and times[0] <= now - 600:
            times.popleft()
        if len(times) >= 10:
            raise AdmissionDenied("frequency")
        times.append(now)
        if self.remaining is not None:
            self.remaining -= 1
        self.active += 1


async def admit(request: Request):
    gate = request.app.state.admission
    gate.enter(request.client.host if request.client else "unknown", monotonic())
    try:
        yield
    finally:
        gate.active -= 1


def create_app(settings: Settings | None = None, *, model_client=None) -> FastAPI:
    service = FastAPI(title="LabelGuard", docs_url=None, redoc_url=None, openapi_url=None)
    service.state.settings = settings if settings is not None else load_settings()
    service.state.model_client = model_client if model_client is not None else ModelClient(service.state.settings)
    service.state.admission = Admission(service.state.settings.model_request_limit)
    service.state.model_gate = asyncio.Semaphore(2)
    service.state.image_gate = asyncio.Semaphore(2)
    service.state.analysis_gate = asyncio.Semaphore(2)

    @service.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code, message, retryable = HTTP_ERRORS.get(exc.status_code, HTTP_ERRORS[500])
        if isinstance(exc, AdmissionDenied):
            message = AdmissionDenied.reasons[exc.reason]
            retryable = exc.reason != "budget"
        elif exc.status_code == 429 and exc.detail == "provider_rate_limited":
            message = "模型供应商暂时限制了请求，请稍后重试。"
        return error_response(exc.status_code, code, message, retryable)

    @service.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        return error_response(422, *HTTP_ERRORS[422])

    @service.exception_handler(ResponseValidationError)
    async def invalid_output(request: Request, exc: ResponseValidationError):
        return error_response(500, "schema_error", "服务输出不符合数据契约。", False)

    @service.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        return error_response(500, *HTTP_ERRORS[500])

    @service.get("/")
    async def workbench():
        return FileResponse(STATIC / "index.html")

    @service.get("/healthz")
    async def health():
        return {"status": "ok"}

    @service.get("/api/v1/evaluation/latest")
    async def latest_evaluation():
        return error_response(404, "not_found", "尚无实际运行并校验可公开的评测结果。", False)

    @service.get("/api/v1/catalog", response_model=Catalog)
    def catalog():
        try:
            knowledge = KnowledgeRepository(DATA_DIR)
            result = Catalog(
                allergen_options=[dict(item) for item in knowledge.allergen_options],
                nutrition_options=[dict(item) for item in knowledge.nutrition_options],
                demo_profiles=strict_json((DATA_DIR / "demo_profiles.json").read_text(encoding="utf-8")),
                examples=[
                    {
                        "example_id": "weight-control-yogurt",
                        "title": "减脂热量分析",
                        "products": [{"slot": "A", "image_paths": ["/static/examples/weight-control-yogurt.webp"]}],
                    },
                    {
                        "example_id": "allergen-noodles",
                        "title": "过敏原风险筛查",
                        "products": [{"slot": "A", "image_paths": ["/static/examples/allergen-noodles.webp"]}],
                    },
                ],
            )
            allergens = {item.id for item in result.allergen_options}
            nutrients = {item.id for item in result.nutrition_options}
            for index, profile in enumerate(result.demo_profiles, 1):
                if (not profile.is_demo or profile.profile_id != f"demo_{index}"
                        or not set(profile.allergen_focus) <= allergens
                        or not set(profile.nutrition_focus) <= nutrients):
                    raise ValueError("Invalid demo profile")
            return result
        except (KnowledgeLoadError, OSError, ValueError, RecursionError):
            return error_response(500, "schema_error", "本地知识库或演示档案读取校验失败。", False)

    service.add_api_route("/api/v1/labels/parse", parse_request, methods=["POST"], dependencies=[Depends(admit)], response_model=ParseResponse)
    service.add_api_route("/api/v1/analyze", analyze_request, methods=["POST"], dependencies=[Depends(admit)], response_model=AnalysisResult)
    service.mount("/static", StaticFiles(directory=STATIC), name="static")
    return service


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = app.state.settings
    uvicorn.run(app, host=settings.app_host, port=settings.app_port, proxy_headers=False, access_log=False)
