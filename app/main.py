"""FastAPI 入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8099
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.auth_routes import public_router as auth_public_router
from app.api.admin_routes import router as admin_router
from app.api.auth_routes import router as auth_router
from app.api.routes import public_router as api_public_router
from app.api.routes import router
from app.background_workers import MaintenanceWorker, OutboxWorker
from app.config import settings
from app.platform import Platform

from app.logging_setup import bind_request, setup_logging

setup_logging(settings.log_level, settings.log_format)
logger = logging.getLogger("agentplatform")

# AgentScope 自带一个名为 "as" 的 logger，默认 INFO 级别。它的 skill loader 每轮
# 构造都会为空技能目录打一行日志，把控制台刷成噪音，所以这里只保留 warning
# 与 error。
logging.getLogger("as").setLevel(logging.WARNING)

WEB_DIR = Path(__file__).resolve().parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    platform = Platform()
    await platform.startup()
    app.state.platform = platform
    app.state.auth = platform.auth
    outbox_worker = OutboxWorker(platform)
    maintenance_worker = MaintenanceWorker(platform)
    await outbox_worker.start()
    await maintenance_worker.start()
    logger.info("console ready at http://%s:%s", settings.host, settings.port)
    try:
        yield
    finally:
        await outbox_worker.stop()
        await maintenance_worker.stop()
        await platform.shutdown()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Enterprise agent platform on AgentScope 2.x: tenancy, permissions, HITL, state, audit.",
    lifespan=lifespan,
)
@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    """为每个请求分配 request_id，并回写到响应头。"""
    rid = bind_request(request.headers.get("x-request-id"))
    try:
        response = await call_next(request)
    finally:
        pass
    response.headers["X-Request-Id"] = rid
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception) -> JSONResponse:  # type: ignore[no-untyped-def]
    logger.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "internal error", "error": str(exc)})


# 公开路由：会话探测 + 登录/注册/邀请码加入；其余接口一律要求已登录
app.include_router(auth_public_router, prefix="/api")
app.include_router(api_public_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(admin_router, prefix="/api")
app.include_router(router, prefix="/api")
app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")