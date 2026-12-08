import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from secrets import compare_digest

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from payments.application.use_cases.create_payment import CreatePayment
from payments.application.use_cases.get_payment import GetPayment
from payments.controller.web.payments import router
from payments.infrastructure.storage.postgres import PostgresPaymentStorage


def create_app() -> FastAPI:
    api_key = os.environ.get("API_KEY", "").encode()
    if not api_key.strip():
        raise RuntimeError("Set API_KEY before starting the API")
    engine = create_async_engine(os.environ["DATABASE_URL"])

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    storage = PostgresPaymentStorage(async_sessionmaker(engine))
    app.state.create_payment = CreatePayment(storage)
    app.state.get_payment = GetPayment(storage)

    @app.middleware("http")
    async def validate_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        keys = request.headers.getlist("X-API-Key")
        if len(keys) != 1 or not compare_digest(keys[0].encode(), api_key):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        content_types = request.headers.getlist("Content-Type")
        if (
            len(content_types) != 1
            or content_types[0].partition(";")[0].strip().lower() != "application/json"
        ):
            return JSONResponse(
                {"detail": "Expected application/json"}, status_code=415
            )
        return await call_next(request)

    app.include_router(router)
    return app
