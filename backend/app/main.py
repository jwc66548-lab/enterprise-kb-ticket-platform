"""FastAPI 应用入口。"""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import get_logger, request_id_ctx, setup_logging
from app.services.container import build_container
from app.services.seed import seed_demo

logger = get_logger("app.main")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        container = build_container(settings)
        app.state.container = container
        if settings.seed_demo:
            try:
                seed_demo(container)
            except Exception:
                logger.exception("演示数据初始化失败（不影响服务启动）")
        logger.info(
            "服务启动完成",
            extra={
                "env": settings.env,
                "llm": container.llm.provider,
                "embedding": container.embedder.model_key,
                "cache": container.cache.backend,
                "database": "sqlite" if settings.is_sqlite else "postgresql",
            },
        )
        try:
            yield
        finally:
            container.close()
            logger.info("服务已关闭")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "企业知识库智能问答与工单协同平台后端：文档入库、混合检索（向量 + BM25 + Rerank）、"
            "RAG 流式问答与引用溯源、工单流转、平台指标。"
        ),
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        response = None
        try:
            response = await call_next(request)
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            if response is not None:
                response.headers["X-Request-ID"] = request_id
                if request.url.path.startswith(settings.api_prefix) and not request.url.path.endswith("/health"):
                    logger.info(
                        "http",
                        extra={
                            "method": request.method,
                            "path": request.url.path,
                            "status": response.status_code,
                            "duration_ms": duration_ms,
                        },
                    )
            request_id_ctx.reset(token)

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)

    @app.get("/", include_in_schema=False)
    async def root():
        return {
            "name": settings.app_name,
            "version": __version__,
            "docs": "/docs",
            "health": f"{settings.api_prefix}/health",
        }

    return app


app = create_app()
