"""异步任务 worker：轮转 Job 表，处理器在线程池执行（网关/ffmpeg 均为同步阻塞）。
Job 状态变化时向 WebSocket 订阅者发布通知（/api/jobs/ws），前端轮询作为兜底；
看门狗强制终止 running 超过 30 分钟的悬挂任务。"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from .db import SessionLocal, init_db
from .gateway.base import GatewayError
from .models import Job
from .services import compose, media, pipeline as pipeline_mod
from .services import localization, script_gen, storyboard_gen, subject_gen, text_gen


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

log = logging.getLogger("dramastudio.jobs")

HANDLERS = {
    "gen_script": script_gen.generate_script,
    "gen_outline_scripts": script_gen.generate_outline_scripts,
    "gen_storyboard": storyboard_gen.generate_storyboard,
    "extract_subjects": subject_gen.extract_subjects,
    "gen_video_prompt": media.gen_video_prompt_draft,
    "gen_image": media.gen_image_for_shot,
    "gen_video": media.gen_video_for_shot,
    "gen_tts": media.gen_tts_for_shot,
    "gen_asset": media.gen_standalone_asset,
    "optimize_asset_prompt": media.optimize_standalone_prompt,
    "gen_character_image": media.gen_character_image,
    "gen_bgm": media.gen_bgm_for_episode,
    "gen_text": text_gen.generate_text,
    "gen_localization": localization.localize_episode,
    "compose": compose.compose_episode,
    "gen_pipeline": pipeline_mod.run_pipeline,
}

_CONCURRENCY = 2
_sem = asyncio.Semaphore(_CONCURRENCY)
_tasks: set[asyncio.Task] = set()

# WebSocket 订阅者：每连接一个 (事件循环, 队列)，跨线程通知用 call_soon_threadsafe
_subscribers: set[tuple[asyncio.AbstractEventLoop, "asyncio.Queue[int]"]] = set()


def notify_job_update(job_id: int) -> None:
    """向所有 WS 订阅者广播 job 更新（连接关闭/队列满直接跳过，不影响 worker）。"""
    for sub in list(_subscribers):
        loop, q = sub
        try:
            if loop.is_closed():
                _subscribers.discard(sub)
                continue
            loop.call_soon_threadsafe(q.put_nowait, job_id)
        except Exception:
            _subscribers.discard(sub)


def subscribe_jobs() -> tuple:
    """WS 连接注册（须在事件循环内调用）；返回订阅句柄，断开时传给 unsubscribe_jobs。"""
    sub = (asyncio.get_running_loop(), asyncio.Queue(maxsize=200))
    _subscribers.add(sub)
    return sub


def unsubscribe_jobs(sub: tuple) -> None:
    _subscribers.discard(sub)


def _claim(job_id: int) -> bool:
    with SessionLocal() as s:
        claimed = s.execute(
            update(Job).where(Job.id == job_id, Job.status == "pending")
            .values(status="running", updated_at=_now())
        )
        s.commit()
        return claimed.rowcount == 1


def _execute(job_id: int) -> None:
    with SessionLocal() as s:
        job = s.get(Job, job_id)
        if not job:
            return
        try:
            from .models import Organization, User
            if job.user_id:
                owner = s.get(User, job.user_id)
                if not owner or owner.status != "active":
                    raise ValueError("任务执行账号不存在或已停用")
            if job.org_id:
                org = s.get(Organization, job.org_id)
                if not org or org.status != "active":
                    raise ValueError("任务所属组织不存在或已停用")
            handler = HANDLERS.get(job.type)
            if not handler:
                raise ValueError(f"未知任务类型 {job.type}")
            result = handler(s, job.payload or {})
            job.result = result or {}
            job.status = "done"
            job.error = ""
        except Exception as e:  # noqa: BLE001  任务失败要落库而不是打断 worker
            log.exception("job %s failed", job_id)
            job.status = "failed"
            message = str(e) if isinstance(e, GatewayError) else f"{type(e).__name__}: {e}"
            job.error = message[:1500]
        s.commit()


async def _claim_and_run(job_id: int) -> None:
    if not _claim(job_id):
        return
    notify_job_update(job_id)
    async with _sem:
        await asyncio.to_thread(_execute, job_id)
    notify_job_update(job_id)


async def worker_loop() -> None:
    while True:
        try:
            with SessionLocal() as s:
                pending = [j.id for j in s.query(Job)
                           .filter(Job.status == "pending").order_by(Job.id).limit(8).all()]
                _watchdog(s)
            for jid in pending:
                t = asyncio.create_task(_claim_and_run(jid))
                _tasks.add(t)
                t.add_done_callback(_tasks.discard)
        except Exception:  # noqa: BLE001
            log.exception("worker loop error")
        await asyncio.sleep(1.0)


def _watchdog(s) -> None:
    """看门狗：running 超过 30 分钟的 Job 强制标 failed（网关/线程偶发悬挂的兜底）。"""
    horizon = _now() - timedelta(minutes=30)
    stale = s.query(Job).filter(Job.status == "running",
                                Job.updated_at < horizon).all()
    for j in stale:
        j.status = "failed"
        j.error = "任务执行超过 30 分钟，已被看门狗终止（请重试；若为超长视频请调大网关超时）"
        log.warning("job %s watchdog-killed (running > 30min)", j.id)
    if stale:
        s.commit()


def recover_stale_jobs() -> None:
    """服务重启：把 running 的任务重置为 pending 重新执行。"""
    init_db()
    with SessionLocal() as s:
        s.execute(update(Job).where(Job.status == "running")
                  .values(status="pending", error="服务重启，任务已重新排队"))
        s.commit()
