"""Shared error primitives with a coded error channel for the frontend."""
from fastapi import Request
from fastapi.responses import JSONResponse


class CodedHTTPException(Exception):
    """HTTP error that carries a machine-readable `code` alongside `detail`."""

    def __init__(self, status_code: int, detail: str, code: str):
        self.status_code = status_code
        self.detail = detail
        self.code = code
        super().__init__(detail)


async def coded_exception_handler(request: Request, exc: CodedHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code},
    )
