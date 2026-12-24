"""素材：个人独立创作、项目复用、签名文件流、限额上传、重命名与删除。"""
from fastapi import APIRouter, Depends, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import Asset, Episode, Project, Shot, ShotReference, User
from ..security import verify_asset_sig
from ..services.media import asset_for_project, asset_path, save_asset
from ..uploads import check_upload_rate, read_upload, valid_media
from .deps import (accessible_project_ids, audit, create_job, get_current_user,
                   get_db, own_asset, own_episode, own_project, resolve_org,
                   standalone_asset)

router = APIRouter(prefix="/api/assets", tags=["assets"])

_ALLOWED_EXT = {".png": "image", ".jpg": "image", ".jpeg": "image",
                ".mp4": "video", ".wav": "audio", ".mp3": "audio"}


def _personal(user: User):
    return Asset.project_id.is_(None) & (Asset.user_id == user.id)


def _out(asset: Asset, projects: dict[int, str] | None = None) -> dict:
    data = asset.to_dict()
    data["scope"] = "project" if asset.project_id else "personal"
    data["project_title"] = (projects or {}).get(asset.project_id)
    return data


@router.get("")
def list_assets(kind: str | None = None, episode_id: int | None = None,
                project_id: int | None = None, shot_id: int | None = None,
                scope: str = "", include_personal: bool = False, q: str = "",
                page: int = 1, page_size: int = 24,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    project_ids = accessible_project_ids(db, user)
    personal = _personal(user)
    query = db.query(Asset).filter(or_(Asset.project_id.in_(project_ids or [0]), personal))
    if project_id:
        own_project(db, user, project_id)
        query = query.filter(or_(Asset.project_id == project_id, personal)
                             if include_personal else Asset.project_id == project_id)
    if scope == "personal":
        query = query.filter(personal)
    elif scope == "project":
        query = query.filter(Asset.project_id.is_not(None))
    if episode_id:
        own_episode(db, user, episode_id)
        query = query.filter(Asset.episode_id == episode_id)
    if shot_id:
        query = query.filter(Asset.shot_id == shot_id)
    if kind in ("image", "video", "audio", "refvideo"):
        query = query.filter(Asset.kind == kind)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            Asset.path.like(like) |
            Asset.meta["title"].as_string().like(like) |
            Asset.meta["filename"].as_string().like(like) |
            Asset.meta["prompt"].as_string().like(like))
    total = query.count()
    rows = (query.order_by(Asset.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    projects = dict(db.query(Project.id, Project.title)
                    .filter(Project.id.in_({a.project_id for a in rows if a.project_id} or [0])).all())
    return {"items": [_out(a, projects) for a in rows], "total": total,
            "page": page, "page_size": page_size}


def _file_response(a: Asset):
    try:
        path = asset_path(a.path)
    except ValueError as e:
        raise HTTPException(404, "素材路径无效") from e
    if not path.is_file():
        raise HTTPException(404, "素材文件缺失")
    return FileResponse(path, media_type=a.mime)


@router.get("/{aid}/file")
def asset_file(aid: int, expires: int | None = None, sig: str | None = None,
               authorization: str = Header(default=""), db: Session = Depends(get_db)):
    a = db.get(Asset, aid)
    if not a:
        raise HTTPException(404, "素材不存在")
    if expires is not None or sig is not None:
        if not verify_asset_sig(aid, expires or 0, sig or ""):
            raise HTTPException(403, "链接无效或已过期")
    else:
        user = get_current_user(authorization=authorization, db=db)
        own_asset(db, user, aid)
    return _file_response(a)


@router.get("/{aid}/public")
def asset_public(aid: int, expires: int, sig: str, db: Session = Depends(get_db)):
    if not verify_asset_sig(aid, expires, sig):
        raise HTTPException(403, "链接无效或已过期")
    a = db.get(Asset, aid)
    if not a or a.kind not in ("image", "refvideo", "video"):
        raise HTTPException(404, "素材不存在")
    return _file_response(a)


@router.post("/upload")
async def upload_asset(file: UploadFile, episode_id: int | None = None,
                       project_id: int | None = None, shot_id: int | None = None,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """上传个人素材或指定项目/剧集素材；个人原件之后可加入多个项目。"""
    episode = None
    if episode_id:
        episode = own_episode(db, user, episode_id)
        if project_id and episode.project_id != project_id:
            raise HTTPException(400, "project_id 与剧集归属不一致")
        project_id = episode.project_id
    elif project_id:
        own_project(db, user, project_id)
    shot = None
    if shot_id:
        if not episode_id:
            raise HTTPException(400, "指定镜头时必须同时指定 episode_id")
        shot = db.get(Shot, shot_id)
        if not shot or shot.episode_id != episode_id:
            raise HTTPException(400, "shot_id 不属于该剧集")
    name = (file.filename or "").lower()
    ext = next((e for e in _ALLOWED_EXT if name.endswith(e)), None)
    if not ext:
        raise HTTPException(400, "仅支持 png / jpg / mp4 / mp3 / wav")
    check_upload_rate(user.id)
    data = await read_upload(file, 50 * 1024 * 1024)
    if not valid_media(data, ext):
        raise HTTPException(400, "文件内容与扩展名不符或格式已损坏")
    meta = {"uploaded": True, "filename": file.filename or ""}
    if ext in (".mp3", ".wav"):
        meta["bgm"] = True
    if not project_id:
        meta["standalone"] = True
    asset = save_asset(db, kind=_ALLOWED_EXT[ext], data=data, ext=ext,
                       shot=shot, episode_id=episode_id, project_id=project_id,
                       user_id=user.id, meta=meta)
    db.commit()
    db.refresh(asset)
    return _out(asset)


class AssetGenerateIn(BaseModel):
    kind: str
    prompt: str = Field("", max_length=20000)
    text: str = Field("", max_length=20000)
    duration_sec: float = Field(5, ge=1, le=60)
    ratio: str = "16:9"
    voice: str = Field("", max_length=64)
    emotion: str = Field("", max_length=16)
    source_asset_id: int | None = None


@router.post("/generate")
def generate_asset(body: AssetGenerateIn, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    if body.kind not in ("image", "video", "audio"):
        raise HTTPException(400, "kind 只能是 image / video / audio")
    if body.kind in ("image", "video") and not body.prompt.strip():
        raise HTTPException(400, "请输入画面或视频提示词")
    if body.kind == "audio" and not body.text.strip():
        raise HTTPException(400, "请输入配音文本")
    if body.ratio not in ("16:9", "9:16", "1:1"):
        raise HTTPException(400, "ratio 只能是 16:9 / 9:16 / 1:1")
    if body.source_asset_id:
        source = own_asset(db, user, body.source_asset_id)
        if source.kind != "image":
            raise HTTPException(400, "参考素材必须是图片")
        if body.kind != "video":
            raise HTTPException(400, "当前独立生成仅视频支持参考图片")
    payload = body.model_dump(exclude_none=True)
    payload["v_mode"] = "i2v" if body.source_asset_id else "t2v"
    job = create_job(db, "gen_asset", payload, org_id=resolve_org(db, user, None),
                     user_id=user.id)
    return {"job_id": job.id}


class PromptOptimizeIn(BaseModel):
    kind: str
    prompt: str = Field("", max_length=20000)
    source_asset_id: int | None = None


@router.post("/prompt/optimize")
def optimize_prompt(body: PromptOptimizeIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if body.kind not in ("image", "video"):
        raise HTTPException(400, "提示词优化仅支持图片或视频")
    prompt = body.prompt.strip()
    if body.source_asset_id:
        source = own_asset(db, user, body.source_asset_id)
        if source.kind != "image":
            raise HTTPException(400, "参考素材必须是图片")
        prompt = prompt or str((source.meta or {}).get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(400, "请先输入画面描述；上传图片本身不会被用于视觉分析")
    payload = {"kind": body.kind, "prompt": prompt}
    job = create_job(db, "optimize_asset_prompt", payload,
                     org_id=resolve_org(db, user, None), user_id=user.id)
    return {"job_id": job.id}


class AssetDownloadIn(BaseModel):
    asset_ids: list[int] = Field(min_length=1, max_length=100)


@router.post("/download.zip")
def download_assets(body: AssetDownloadIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """鉴权后打包用户选中的素材；最多 100 个、原始文件合计 500MB。"""
    import os
    import tempfile
    import zipfile
    from pathlib import Path
    from starlette.background import BackgroundTask

    assets = []
    total = 0
    for aid in dict.fromkeys(body.asset_ids):
        asset = own_asset(db, user, aid)
        path = asset_path(asset.path)
        if not path.is_file():
            raise HTTPException(404, f"素材 #{aid} 文件缺失")
        total += path.stat().st_size
        if total > 500 * 1024 * 1024:
            raise HTTPException(413, "批量下载原始文件合计不能超过 500MB，请分批下载")
        assets.append((asset, path))
    tmp = tempfile.NamedTemporaryFile(prefix="dramastudio-assets-", suffix=".zip", delete=False)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as bundle:
            for asset, path in assets:
                bundle.write(path, f"{asset.id:06d}_{Path(path).name}")
        tmp.close()
    except Exception:
        tmp.close()
        os.unlink(tmp.name)
        raise
    return FileResponse(tmp.name, media_type="application/zip", filename="dramastudio-assets.zip",
                        background=BackgroundTask(os.unlink, tmp.name))


class AssetAttachIn(BaseModel):
    project_id: int


@router.post("/{aid}/attach")
def attach_asset(aid: int, body: AssetAttachIn,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    source = own_asset(db, user, aid)
    project = own_project(db, user, body.project_id)
    if not standalone_asset(source):
        raise HTTPException(400, "只有个人独立素材可以加入其他项目")
    asset = asset_for_project(db, source, project.id)
    db.commit()
    audit(db, user, "asset.attach", str(asset.id), f"project={project.id}",
          org_id=project.org_id)
    return _out(asset, {project.id: project.title})


class AssetPatch(BaseModel):
    title: str = Field("", max_length=128)


@router.patch("/{aid}")
def patch_asset(aid: int, body: AssetPatch,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = own_asset(db, user, aid)
    meta = dict(a.meta or {})
    meta["title"] = body.title.strip()
    a.meta = meta
    db.commit()
    return _out(a)


@router.delete("/{aid}")
def delete_asset(aid: int, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    a = own_asset(db, user, aid)
    used = (db.query(Shot)
            .filter((Shot.image_asset_id == aid) | (Shot.video_asset_id == aid) |
                    (Shot.audio_asset_id == aid) | (Shot.ref_video_asset_id == aid) |
                    (Shot.sfx_asset_id == aid)).first())
    if used:
        raise HTTPException(409, f"素材正被第{used.seq}镜引用，请先重新生成该镜头资产")
    reference = (db.query(ShotReference).join(Shot, Shot.id == ShotReference.shot_id)
                 .filter(ShotReference.asset_id == aid).first())
    if reference:
        raise HTTPException(409, "素材正被镜头参考关系引用，请先在视频编辑面板移除参考")
    from ..models import Character
    for c in db.query(Character).filter(Character.ref_image_asset_id == aid).all():
        c.ref_image_asset_id = None
    if (a.meta or {}).get("bgm") and a.episode_id:
        for e in db.query(Episode).filter(Episode.id == a.episode_id).all():
            if (e.settings or {}).get("bgm_asset_id") == aid:
                settings = dict(e.settings or {})
                settings.pop("bgm_asset_id", None)
                e.settings = settings
    relative = a.path
    db.delete(a)
    db.commit()
    from ..services import cleanup
    cleanup.remove_files(db, [relative])
    return {"ok": True}
