"""統一錯誤格式（Spec 3）：{"error": {"code", "message", "details"}}。"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("radio.api")

CODES = {400: "VALIDATION_ERROR", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND",
         405: "METHOD_NOT_ALLOWED", 409: "CONFLICT", 410: "AUDIO_EXPIRED",
         416: "RANGE_NOT_SATISFIABLE", 500: "INTERNAL_ERROR"}


class ApiError(Exception):
    def __init__(self, status: int, message: str, details: dict | None = None,
                 code: str | None = None, headers: dict | None = None):
        self.status, self.message, self.details = status, message, details or {}
        self.code = code or CODES.get(status, "ERROR")
        self.headers = headers


def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError):
        return JSONResponse(error_body(e.code, e.message, e.details), e.status, headers=e.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        msg = e.detail if isinstance(e.detail, str) else "error"
        return JSONResponse(error_body(CODES.get(e.status_code, "ERROR"), msg),
                            e.status_code, headers=getattr(e, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _val(_: Request, e: RequestValidationError):
        loc = e.errors()[0].get("loc", []) if e.errors() else []
        return JSONResponse(error_body("VALIDATION_ERROR", "參數錯誤",
                                       {"field": str(loc[-1]) if loc else None}), 400)

    @app.exception_handler(Exception)
    async def _any(_: Request, e: Exception):
        log.exception("unhandled error")
        return JSONResponse(error_body("INTERNAL_ERROR", "伺服器錯誤"), 500)
