"""分集：CRUD、合成设置（settings 合并）、BGM 生成/上传/列表。"""
from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import DATA_DIR
from ..models import Asset, Episode, Project, ReviewLink, Shot, User
from ..services.media import save_asset
from .deps import (create_job, get_current_user, get_db, own_episode, own_project,
                   resolve_org)

router = APIRouter(prefix="/api", tags=["episodes"])


class EpisodeIn(BaseModel):
    title: str = ""


class EpisodePatch(BaseModel):
    title: str | None = None
    status: str | None = None
    # 合成设置浅合并：{"aspect": "9:16", "bgm_asset_id": 3, "bgm_volume": 0.3,
    #                "subtitle": {"enabled": true, "size": "中", "with_speaker": true}}
    settings: dict | None = None


class BgmGenIn(BaseModel):
    style: str = "悬疑"


class PipelineIn(BaseModel):
    idea: str = Field("", max_length=2000)
    genre: str = Field("", max_length=64)
    style_hint: str = Field("", max_length=256)
    language: str = Field("", max_length=16)
    structure: str = Field("", max_length=32)  # 爆款结构模板 key（script_gen.STRUCTURES）
    aspect: str = Field("", max_length=8)      # 16:9 | 9:16 | 1:1（写入剧集合成设置）
    title: str = Field("", max_length=128)
    workflow: str = "full"                    # full=完整流程；draft=不含正式视频的动态分镜


class ProductionIn(BaseModel):
    aspect: str = Field("", max_length=8)


class LocalizationIn(BaseModel):
    language: str = Field("", max_length=8)


@router.post("/projects/{pid}/pipeline")
def create_pipeline(pid: int, body: PipelineIn,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """一键成片：建新剧集并创建 gen_pipeline 编排任务（剧本→分镜→媒体→合成）。

    剧本+分镜两步在创建时预检配额；媒体各阶段在流水线内按镜头数整批预检。
    任务创建即固定 uid/mode 计费路由（deps.create_job），排队期间变更不影响计费。"""
    p = own_project(db, user, pid)
    idea = body.idea.strip()
    if not idea:
        raise HTTPException(400, "请先填写创意")
    if body.aspect and body.aspect not in ("16:9", "9:16", "1:1"):
        raise HTTPException(400, "aspect 只能是 16:9 / 9:16 / 1:1")
    if body.workflow not in ("full", "draft"):
        raise HTTPException(400, "workflow 只能是 full 或 draft")
    from ..services.script_gen import STRUCTURES
    if body.structure and body.structure not in STRUCTURES:
        raise HTTPException(400, "structure 只能是：" + " / ".join(k for k in STRUCTURES if k))
    org = resolve_org(db, user, p)
    has_reviewable = (db.query(Shot.id).join(Episode, Shot.episode_id == Episode.id)
                      .join(Project, Episode.project_id == Project.id)
                      .filter(Project.owner_id == user.id).first())
    last = (db.query(Episode).filter_by(project_id=pid)
            .order_by(Episode.index.desc()).first())
    index = (last.index + 1) if last else 1
    e = Episode(project_id=pid, index=index,
                title=body.title.strip() or f"第{index}集",
                language=body.language.strip() or "zh",
                settings={"aspect": body.aspect} if body.aspect else None)
    db.add(e)
    db.flush()
    payload = {"episode_id": e.id, "idea": idea,
               "genre": body.genre.strip() or (p.genre or ""),
               "style_hint": body.style_hint.strip() or (p.style or ""),
               "language": body.language.strip(),
               "structure": body.structure.strip(), "workflow": body.workflow,
               "aspect": body.aspect, "org_id": org}
    job = create_job(db, "gen_pipeline", payload, org_id=org, user_id=user.id)
    job.payload = {**job.payload, "job_id": job.id}   # 供处理器回写进度/心跳
    db.commit()
    return {"job_id": job.id, "episode_id": e.id,
            "is_first_reviewable": not has_reviewable}


@router.post("/episodes/{eid}/production")
def create_production(eid: int, body: ProductionIn | None = None,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """动态分镜确认后，仅为尚无视频的启用镜头生成正式视频并合成。"""
    e = own_episode(db, user, eid)
    body = body or ProductionIn()
    if body.aspect and body.aspect not in ("16:9", "9:16", "1:1"):
        raise HTTPException(400, "aspect 只能是 16:9 / 9:16 / 1:1")
    shots = (db.query(Shot).filter_by(episode_id=eid, enabled=True)
             .order_by(Shot.seq, Shot.id).all())
    pending = [s for s in shots if s.image_asset_id and not s.video_asset_id]
    if not pending:
        raise HTTPException(400, "没有可生成正式视频的镜头，请先完成分镜画面")
    from ..services.review import current_visual_id
    unapproved = [s for s in pending
                  if s.review_status != "approved" or s.approved_asset_id != current_visual_id(s)]
    if unapproved:
        seqs = "、".join(str(s.seq) for s in unapproved)
        raise HTTPException(409, f"镜头 {seqs} 尚未通过当前画面的审阅，请先审阅后再制作")
    if body.aspect:
        e.settings = {**(e.settings or {}), "aspect": body.aspect}
    p = db.get(Project, e.project_id)
    org = resolve_org(db, user, p)
    payload = {"episode_id": eid, "workflow": "production",
               "aspect": body.aspect, "org_id": org}
    job = create_job(db, "gen_pipeline", payload, org_id=org, user_id=user.id)
    job.payload = {**job.payload, "job_id": job.id}
    db.commit()
    seconds = sum(float(s.duration_sec or 4) for s in pending)
    return {"job_id": job.id, "episode_id": eid,
            "shots": len(pending), "seconds": round(seconds, 1)}


@router.post("/episodes/{eid}/localizations")
def create_localization(eid: int, body: LocalizationIn,
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """创建关联语言版本；只调用文本本地化，不自动生成配音或正式视频。"""
    origin = own_episode(db, user, eid)
    language = body.language.strip().lower()
    if language not in ("zh", "en", "ja", "ko"):
        raise HTTPException(400, "language 目前仅支持 zh / en / ja / ko")
    root_id = origin.source_episode_id or origin.id
    if origin.id == root_id and (origin.language or "zh") == language:
        raise HTTPException(400, "目标语言与源剧集相同")
    existing = (db.query(Episode).filter_by(source_episode_id=root_id, language=language)
                .order_by(Episode.id).first())
    if existing:
        raise HTTPException(409, "该语言版本已存在，请在剧集列表中打开")
    settings = {k: v for k, v in (origin.settings or {}).items()
                if k in ("aspect", "subtitle", "intro_card", "outro_card",
                         "ai_label", "loudnorm", "bgm_volume")}
    target = Episode(project_id=origin.project_id, index=origin.index,
                     title=origin.title, source_episode_id=root_id, language=language,
                     localization_status="generating", status="draft", settings=settings)
    db.add(target)
    db.flush()
    project = db.get(Project, origin.project_id)
    org = resolve_org(db, user, project)
    payload = {"episode_id": target.id, "origin_episode_id": origin.id,
               "language": language, "org_id": org}
    job = create_job(db, "gen_localization", payload, org_id=org, user_id=user.id)
    db.commit()
    return {"job_id": job.id, "episode_id": target.id, "language": language}


@router.get("/episodes/{eid}/localizations")
def list_localizations(eid: int, user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    origin = own_episode(db, user, eid)
    root_id = origin.source_episode_id or origin.id
    rows = (db.query(Episode).filter((Episode.id == root_id) |
                                     (Episode.source_episode_id == root_id))
            .order_by(Episode.id).all())
    from sqlalchemy import func
    counts = dict(db.query(Shot.episode_id, func.count(Shot.id))
                  .filter(Shot.episode_id.in_([e.id for e in rows] or [0]))
                  .group_by(Shot.episode_id).all())
    return [{"id": e.id, "title": e.title, "language": e.language or "zh",
             "localization_status": e.localization_status,
             "shot_count": counts.get(e.id, 0)} for e in rows]


@router.get("/projects/{pid}/episodes")
def list_episodes(pid: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    own_project(db, user, pid)
    es = (db.query(Episode).filter(Episode.project_id == pid)
          .order_by(Episode.index).all())
    from sqlalchemy import func
    counts = dict(db.query(Shot.episode_id, func.count(Shot.id))
                  .filter(Shot.episode_id.in_([e.id for e in es] or [0]))
                  .group_by(Shot.episode_id).all())
    out = []
    for e in es:
        d = e.to_dict()
        d["shot_count"] = counts.get(e.id, 0)
        out.append(d)
    return out


@router.post("/projects/{pid}/episodes")
def create_episode(pid: int, body: EpisodeIn,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_project(db, user, pid)
    last = (db.query(Episode).filter(Episode.project_id == pid)
            .order_by(Episode.index.desc()).first())
    e = Episode(project_id=pid, index=(last.index + 1) if last else 1,
                title=body.title or f"第{(last.index + 1) if last else 1}集")
    db.add(e)
    db.commit()
    db.refresh(e)
    return e.to_dict()


@router.get("/episodes/{eid}")
def get_episode(eid: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    e = own_episode(db, user, eid)
    d = e.to_dict()
    d["project"] = db.get(Project, e.project_id).to_dict()
    d["shot_count"] = db.query(Shot).filter(Shot.episode_id == eid).count()
    return d


@router.patch("/episodes/{eid}")
def patch_episode(eid: int, body: EpisodePatch,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    e = own_episode(db, user, eid)
    patch = body.model_dump(exclude_none=True)
    if "status" in patch and patch["status"] not in ("draft", "producing", "done"):
        raise HTTPException(400, "剧集状态无效")
    if "settings" in patch:
        settings = patch.pop("settings")
        if settings.get("aspect") not in (None, "16:9", "9:16", "1:1"):
            raise HTTPException(400, "画面比例无效")
        volume = settings.get("bgm_volume")
        if volume is not None and not isinstance(volume, (int, float)):
            raise HTTPException(400, "BGM 音量无效")
        if volume is not None and not 0 <= float(volume) <= 1:
            raise HTTPException(400, "BGM 音量须在 0-1 之间")
        bgm_id = settings.get("bgm_asset_id")
        if bgm_id:
            bgm = db.get(Asset, bgm_id)
            if not bgm or bgm.kind != "audio" or bgm.episode_id != eid:
                raise HTTPException(400, "BGM 必须属于当前剧集")
        merged = dict(e.settings or {})
        merged.update(settings)
        e.settings = merged
    for k, v in patch.items():
        setattr(e, k, v)
    db.commit()
    db.refresh(e)
    return e.to_dict()


@router.delete("/episodes/{eid}")
def delete_episode(eid: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    e = own_episode(db, user, eid)
    from ..services import cleanup
    if cleanup.has_active_episode_job(db, eid):
        raise HTTPException(409, "剧集仍有进行中任务，请等待任务结束后再删除")
    if db.query(Episode).filter_by(source_episode_id=eid).first():
        raise HTTPException(409, "该源剧集已有语言版本，请先删除或保留对应版本")
    db.query(ReviewLink).filter_by(episode_id=eid).delete(synchronize_session=False)
    paths = cleanup.delete_episode(db, e)
    db.commit()
    cleanup.remove_files(db, paths)
    return {"ok": True}


# ---------------- BGM（背景音乐） ----------------

@router.get("/episodes/{eid}/bgm")
def list_bgm(eid: int, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    """可用 BGM 列表（生成的 + 上传的）与当前剧集设置。"""
    e = own_episode(db, user, eid)
    rows = (db.query(Asset)
            .filter(Asset.episode_id == eid, Asset.kind == "audio")
            .order_by(Asset.id.desc()).limit(200).all())
    return {"items": [a.to_dict() for a in rows if (a.meta or {}).get("bgm")],
            "settings": e.settings or {}}


@router.post("/episodes/{eid}/bgm/generate")
def generate_bgm(eid: int, body: BgmGenIn,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    e = own_episode(db, user, eid)
    org = resolve_org(db, user, db.get(Project, e.project_id))
    return {"job_id": create_job(db, "gen_bgm",
                                 {"episode_id": eid, "style": body.style}, org_id=org, user_id=user.id).id}


@router.post("/episodes/{eid}/bgm/upload")
async def upload_bgm(eid: int, file: UploadFile,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    name = (file.filename or "").lower()
    if name.endswith(".wav"):
        ext = ".wav"
    elif name.endswith(".mp3"):
        ext = ".mp3"
    else:
        raise HTTPException(400, "仅支持 mp3 / wav 格式")
    from ..uploads import check_upload_rate, read_upload, valid_media
    check_upload_rate(user.id)
    data = await read_upload(file, 50 * 1024 * 1024)
    if not valid_media(data, ext):
        raise HTTPException(400, "音频内容与扩展名不符或格式已损坏")
    asset = save_asset(db, kind="audio", data=data, ext=ext, episode_id=eid,
                       meta={"bgm": True, "uploaded": True, "filename": file.filename or ""})
    return asset.to_dict()


@router.get("/episodes/{eid}/assets.zip")
def export_assets_zip(eid: int, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """整集素材打包下载（启用镜头的图/视频/配音，按 镜N_类型 命名）。"""
    import tempfile, zipfile
    from pathlib import Path as _P

    e = own_episode(db, user, eid)
    shots = (db.query(Shot).filter(Shot.episode_id == eid)
             .order_by(Shot.seq, Shot.id).all())
    tmp = _P(tempfile.mkdtemp(prefix="ds-zip-")) / f"ep{eid}_assets.zip"
    count = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:   # 媒体已压缩，STORED 快
        for s in shots:
            if not s.enabled:
                continue
            for field, tag in (("image_asset_id", "图"), ("video_asset_id", "视频"),
                               ("audio_asset_id", "配音")):
                aid = getattr(s, field)
                if not aid:
                    continue
                a = db.get(Asset, aid)
                if not a:
                    continue
                fp = DATA_DIR / a.path
                if not fp.exists():
                    continue
                ext = fp.suffix or ".bin"
                z.write(fp, f"镜{s.seq:02d}_{tag}{ext}")
                count += 1
    if not count:
        raise HTTPException(404, "没有可打包的素材（启用镜头均无画面/配音）")
    return FileResponse(tmp, media_type="application/zip",
                        filename=f"episode_{eid}_素材.zip",
                        background=BackgroundTask(lambda: tmp.unlink(missing_ok=True)))
