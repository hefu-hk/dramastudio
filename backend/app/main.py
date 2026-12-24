"""DramaStudio API 入口。"""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from .config import FRONTEND_DIR, load_config
from .db import init_db
from .jobs import recover_stale_jobs, worker_loop
from .routers import (admin, apikeys, assets, auth, characters, content, episodes, hefu, jobs,
                      openapi, orgs, projects, review, samples, scripts, seo, settings, shots, texts)
from .routers.deps import ensure_platform_admin

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # 注意：启动时绝不 save_config(load_config())——任何一次解密/读取异常都会被
    # 这笔"规范化写盘"放大成密钥永久清空（2026-10-27 生产 client_secret/api_key
    # 被清空的根因）。配置只在 PUT /api/settings/gateway 时落盘。
    ensure_platform_admin()
    recover_stale_jobs()
    task = asyncio.create_task(worker_loop(), name="job-worker")
    yield
    task.cancel()


app = FastAPI(title="DramaStudio API", version="0.1.0", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)   # 生产不暴露 API 结构（D7）
# CORS：默认仅同源（D10）；开发/内网需要放开时在 data/config.json 的 cors_origins 配置
_cfg = load_config()
app.add_middleware(CORSMiddleware, allow_origins=_cfg.get("cors_origins") or [],
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Authorization", "Content-Type", "X-API-Key"])
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def security_headers(request, call_next):
    """安全响应头（D8）+ 前端静态资源 no-cache。"""
    resp = await call_next(request)
    p = request.url.path
    if p.startswith("/js/") or p.startswith("/css/") or p in ("/", "/index.html", "/home.html"):
        resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    resp.headers["Content-Security-Policy"] = "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'"
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return resp

for r in (auth.router, projects.router, characters.router, episodes.router,
          scripts.router, shots.router, assets.router, jobs.router, settings.router,
          orgs.router, admin.router, texts.router, apikeys.router, openapi.router,
          hefu.router, content.router, samples.router, seo.router, review.router):
    app.include_router(r)

app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
