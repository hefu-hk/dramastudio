"""分阶段剧集编排：动态分镜、正式视频与兼容完整流程。

- draft：剧本→主体识别→分镜→画面→配音→静态动态分镜，不生成正式视频；
- production：保留已有剧本/分镜/画面/配音，只补正式视频并合成；
- full：保留原一键全流程，兼容既有调用。
单 Job 复用各 services handler，阶段进度写回 job.result.stages；单镜失败不中断，
402 停止后续媒体调用，缺画面时不合成。
"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models import Character, Episode, Job, Shot, User
from . import compose as compose_mod
from . import media, script_gen, storyboard_gen, subject_gen

STAGES = ("script", "storyboard", "images", "videos", "tts", "compose")


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _heartbeat(session: Session, job_id: int | None) -> None:
    """流水线整体可能超过看门狗 30 分钟阈值：每镜头刷新 updated_at 续命。"""
    if not job_id:
        return
    job = session.get(Job, job_id)
    if job:
        job.updated_at = _now()
        session.commit()


def _progress(session: Session, job_id: int | None, episode_id: int,
              stages: dict, extra: dict) -> None:
    """把阶段进度合并写回 job.result（JSON 列整体替换以触发变更检测）。"""
    if not job_id:
        return
    job = session.get(Job, job_id)
    if not job:
        return
    result = dict(job.result or {})
    result.update(extra)
    result["episode_id"] = episode_id
    result["stages"] = dict(stages)
    job.result = result
    session.commit()


def run_pipeline(session: Session, payload: dict) -> dict:
    eid = payload["episode_id"]
    job_id = payload.get("job_id")
    episode = session.get(Episode, eid)
    if not episode:
        raise ValueError("剧集不存在")

    workflow = payload.get("workflow") or "full"
    if workflow not in ("full", "draft", "production"):
        raise ValueError("不支持的流水线类型")
    stages = {k: "waiting" for k in STAGES}
    errors: dict = {}
    warnings: list[str] = []
    stats = {"shots": 0, "images": 0, "videos": 0, "tts": 0}
    extra = {"workflow": workflow, "stats": stats, "errors": errors,
             "warnings": warnings, "missing": [], "export": None}
    stopped = False

    def stop_for_billing(error: Exception) -> bool:
        nonlocal stopped
        if getattr(error, "status_code", None) != 402:
            return False
        stopped = True
        extra["stopped_by"] = "billing_limit"
        extra["stopped_message"] = str(error)[:300]
        return True

    def mark(stage: str, status: str) -> None:
        stages[stage] = status
        _progress(session, job_id, eid, stages, extra)

    script_res: dict = {}
    sb_res: dict = {}
    if workflow == "production":
        shots = (session.query(Shot).filter_by(episode_id=eid)
                 .order_by(Shot.seq, Shot.id).all())
        stats["shots"] = len(shots)
        for stage in ("script", "storyboard", "images", "tts"):
            mark(stage, "skipped")
    else:
        # 1) 剧本（失败即中断：没有剧本后续无意义）
        mark("script", "running")
        script_res = script_gen.generate_script(session, payload)
        _heartbeat(session, job_id)
        mark("script", "done")

        # 没有主体库时先做一次文本识别，不自动生成额外参考图。
        existing_subjects = (session.query(Character)
                             .filter_by(project_id=episode.project_id).count())
        if not existing_subjects:
            try:
                subject_res = subject_gen.extract_subjects(session, payload)
                extra["subjects"] = {k: subject_res.get(k, 0)
                                     for k in ("created", "updated", "count")}
            except Exception as e:  # noqa: BLE001 主体识别降级不阻断分镜
                if getattr(e, "status_code", None) == 402:
                    raise
                warnings.append(f"主体识别未成功，已继续基础分镜：{str(e)[:160]}")
            _heartbeat(session, job_id)

        # 2) 分镜（失败即中断）
        mark("storyboard", "running")
        sb_res = storyboard_gen.generate_storyboard(session, payload)
        _heartbeat(session, job_id)
        mark("storyboard", "done")

        shots = (session.query(Shot).filter_by(episode_id=eid)
                 .order_by(Shot.seq, Shot.id).all())
        stats["shots"] = len(shots)

        # 3) 逐镜头生图；单镜失败继续。
        if shots:
            mark("images", "running")
            for s in shots:
                if s.video_asset_id and not s.image_asset_id:
                    continue
                try:
                    media.gen_image_for_shot(session, {**payload, "shot_id": s.id})
                    stats["images"] += 1
                except Exception as e:  # noqa: BLE001
                    errors.setdefault("images", {})[str(s.seq)] = str(e)[:200]
                    if stop_for_billing(e):
                        _heartbeat(session, job_id)
                        break
                _heartbeat(session, job_id)
            mark("images", "failed" if errors.get("images") else "done")

    # 4) 动态分镜不生成正式视频；正式制作只补尚无视频的镜头。
    vids = [s for s in shots if s.enabled and s.image_asset_id and not s.video_asset_id]
    if workflow == "draft":
        mark("videos", "skipped")
    elif vids and not stopped:
        mark("videos", "running")
        for s in vids:
            try:
                media.gen_video_for_shot(session, {**payload, "shot_id": s.id})
                stats["videos"] += 1
            except Exception as e:  # noqa: BLE001
                errors.setdefault("videos", {})[str(s.seq)] = str(e)[:200]
                if stop_for_billing(e):
                    _heartbeat(session, job_id)
                    break
            _heartbeat(session, job_id)
        mark("videos", "failed" if errors.get("videos") else "done")
    else:
        mark("videos", "skipped")

    # 5) 逐镜头配音（仅有台词镜头；单镜失败继续）
    voiced = [s for s in shots if (s.dialogue or "").strip()]
    if workflow == "production":
        pass
    elif voiced and not stopped:
        mark("tts", "running")
        for s in voiced:
            try:
                media.gen_tts_for_shot(session, {**payload, "shot_id": s.id})
                stats["tts"] += 1
            except Exception as e:  # noqa: BLE001
                errors.setdefault("tts", {})[str(s.seq)] = str(e)[:200]
                if stop_for_billing(e):
                    _heartbeat(session, job_id)
                    break
            _heartbeat(session, job_id)
        mark("tts", "failed" if errors.get("tts") else "done")
    else:
        mark("tts", "skipped")

    # 6) 合成：全部启用镜头都有画面才执行，否则跳过并报缺画面镜号
    enabled = [s for s in shots if s.enabled]
    missing = [s.seq for s in enabled
               if not (s.image_asset_id or s.video_asset_id)]
    extra["missing"] = missing
    if stopped or not enabled or missing:
        mark("compose", "skipped")
    else:
        mark("compose", "running")
        try:
            res = compose_mod.compose_episode(
                session, {**payload, "episode_id": eid})
            extra["export"] = {"asset_id": res.get("asset_id"),
                               "url": res.get("url")}
            mark("compose", "done")
        except Exception as e:  # noqa: BLE001
            errors.setdefault("compose", {})["overall"] = str(e)[:300]
            mark("compose", "failed")

    return {
        "episode_id": eid,
        "workflow": workflow,
        "stages": stages,
        "stats": stats,
        "errors": errors,
        "warnings": warnings,
        "subjects": extra.get("subjects"),
        "partial": bool(errors) or stopped,
        "missing": missing,
        "export": extra["export"],
        "stopped_by": extra.get("stopped_by"),
        "stopped_message": extra.get("stopped_message"),
        "script": {"version": script_res.get("version"),
                   "chars": script_res.get("chars")},
        "storyboard": sb_res,
    }
