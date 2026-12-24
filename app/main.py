"""Same-origin HTTP service."""

import asyncio
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.config import Settings, load_settings
from app.contracts import AnalysisResult, Error, ParseResponse
from app.agent import analyze_request
from app.model_client import ModelClient
from app.parse_route import parse_request


STATIC = Path(__file__).resolve().parent / "static"

# Do not forward exception details, request bodies or provider messages.
HTTP_ERRORS = {
    400: ("invalid_input", "请求无效。", False),
    404: ("not_found", "请求的资源不存在。", False),
    405: ("invalid_input", "此路径不支持该请求方法。", False),
    413: ("too_large", "请求超过允许的大小。", False),
    422: ("invalid_input", "请求不符合输入契约。", False),
    429: ("rate_limited", "请求过于频繁，请稍后重试。", True),
    500: ("internal_error", "服务内部错误。", False),
    502: ("provider_unavailable", "模型服务不可用。", True),
    503: ("provider_unavailable", "模型服务暂不可用。", True),
    504: ("timeout", "请求超时，请稍后重试。", True),
}


def error_response(status: int, code: str, message: str, retryable: bool):
    # Reuse the strict formal model, including its enum and length validation.
    payload = Error(request_id=None, code=code, message=message, retryable=retryable)
    return JSONResponse(status_code=status, content=payload.model_dump(mode="json"))


def create_app(settings: Settings | None = None, *, model_client=None) -> FastAPI:
    service = FastAPI(title="LabelGuard", docs_url=None, redoc_url=None, openapi_url=None)
    service.state.settings = settings if settings is not None else load_settings()
    service.state.model_client = model_client if model_client is not None else ModelClient(service.state.settings)
    service.state.model_gate = asyncio.Semaphore(2)
    service.state.image_gate = asyncio.Semaphore(2)
    service.state.analysis_gate = asyncio.Semaphore(2)

    @service.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code, message, retryable = HTTP_ERRORS.get(exc.status_code, HTTP_ERRORS[500])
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

    # Explicit unavailable gates, not partial E2/E3 implementations. Inputs are
    # deliberately not parsed or sent to any provider at this stage.
    async def unavailable():
        return error_response(
            503, "provider_unavailable", "该业务接口尚未实现，当前仅提供 E1 基础骨架。", False
        )

    service.add_api_route("/api/v1/catalog", unavailable, methods=["GET"])
    service.add_api_route("/api/v1/labels/parse", parse_request, methods=["POST"], response_model=ParseResponse)
    service.add_api_route("/api/v1/analyze", analyze_request, methods=["POST"], response_model=AnalysisResult)
    service.mount("/static", StaticFiles(directory=STATIC), name="static")
    return service


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = app.state.settings
    uvicorn.run(app, host=settings.app_host, port=settings.app_port)
