"""项目主体库：兼容角色路由，提供角色/场景/道具 CRUD、参考图与主体识别。"""
import json

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..models import Asset, Character, Project, ShotSubject, User
from ..services.media import asset_for_series, preview_character_voice, save_asset
from ..services.subject_gen import SUBJECT_KINDS
from .deps import (accessible_project_ids, create_job, get_current_user, get_db,
                   own_character, own_episode, own_project, resolve_org)

router = APIRouter(prefix="/api", tags=["characters"])


class CharacterIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: str = "character"
    description: str = ""
    image_prompt: str = Field("", max_length=20000)
    voice: str = ""


class CharacterPatch(BaseModel):
    name: str | None = Field(None, max_length=64)
    kind: str | None = None
    description: str | None = None
    image_prompt: str | None = Field(None, max_length=20000)
    voice: str | None = None


class SeriesImportIn(BaseModel):
    character_ids: list[int] = Field(min_length=1, max_length=50)
    include_profile: bool = False
    source_project_id: int | None = None


def _char_out(c: Character) -> dict:
    return c.to_dict()


def _valid_kind(kind: str) -> str:
    kind = (kind or "character").strip().lower()
    if kind not in SUBJECT_KINDS:
        raise HTTPException(400, "kind 只能是 character / scene / prop")
    return kind


def _check_duplicate(db: Session, project_id: int, kind: str, name: str,
                     exclude_id: int | None = None) -> None:
    query = db.query(Character).filter(Character.project_id == project_id,
                                       Character.kind == kind, Character.name == name)
    if exclude_id:
        query = query.filter(Character.id != exclude_id)
    if query.first():
        raise HTTPException(409, f"{kind} 类型下主体「{name}」已存在")


@router.get("/projects/{pid}/characters")
def list_characters(pid: int, kind: str | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    own_project(db, user, pid)
    query = db.query(Character).filter(Character.project_id == pid)
    if kind:
        query = query.filter(Character.kind == _valid_kind(kind))
    return [_char_out(c) for c in query.order_by(Character.id).all()]


@router.get("/characters/series-library")
def series_library(q: str = "", kind: str = "", page: int = 1, page_size: int = 30,
                   exclude_project_id: int | None = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """当前用户可访问项目中的可导入主体，不跨租户暴露数据。"""
    page, page_size = max(1, page), min(100, max(1, page_size))
    if exclude_project_id is not None:
        own_project(db, user, exclude_project_id)
    project_ids = accessible_project_ids(db, user)
    query = (db.query(Character).join(Project, Project.id == Character.project_id)
             .filter(Character.project_id.in_(project_ids or [0])))
    if exclude_project_id is not None:
        query = query.filter(Character.project_id != exclude_project_id)
    if kind:
        query = query.filter(Character.kind == _valid_kind(kind))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Character.name.like(like), Project.title.like(like)))
    total = query.with_entities(func.count(Character.id)).scalar() or 0
    rows = (query.order_by(Character.updated_at.desc(), Character.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    projects = {p.id: p for p in db.query(Project).filter(Project.id.in_(
        {c.project_id for c in rows} or [0])).all()}
    items = [{**_char_out(c), "project_title": projects[c.project_id].title,
              "project_style": projects[c.project_id].style,
              "project_glossary": projects[c.project_id].glossary or []} for c in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "has_more": page * page_size < total}


@router.post("/projects/{pid}/characters/import")
def import_series_characters(pid: int, body: SeriesImportIn,
                             user: User = Depends(get_current_user),
                             db: Session = Depends(get_db)):
    target = own_project(db, user, pid)
    ids = list(dict.fromkeys(body.character_ids))
    rows = (db.query(Character).filter(Character.id.in_(ids)).all())
    if len(rows) != len(ids):
        raise HTTPException(404, "部分主体不存在")
    by_id = {source.id: source for source in rows}
    rows = [by_id[source_id] for source_id in ids]
    allowed = set(accessible_project_ids(db, user))
    if any(c.project_id not in allowed for c in rows):
        raise HTTPException(403, "不能导入无权访问的项目主体")
    source_project = None
    if body.include_profile:
        source_ids = {source.project_id for source in rows}
        source_project_id = body.source_project_id
        if source_project_id is None and len(source_ids) == 1:
            source_project_id = next(iter(source_ids))
        if source_project_id is None:
            raise HTTPException(400, "从多个项目导入风格与术语时，请明确选择来源项目")
        if source_project_id not in source_ids:
            raise HTTPException(400, "风格与术语来源必须是选中主体所在的项目")
        source_project = db.get(Project, source_project_id)
    created, skipped = [], []
    pending_keys = set()
    try:
        for source in rows:
            key = (source.kind, source.name)
            exists = key in pending_keys or (db.query(Character).filter_by(
                project_id=pid, kind=source.kind, name=source.name).first())
            if exists:
                skipped.append({"id": source.id, "name": source.name})
                continue
            character = Character(project_id=pid, name=source.name, kind=source.kind,
                                  description=source.description, image_prompt=source.image_prompt,
                                  voice=source.voice if source.kind == "character" else "",
                                  video_asset_ref=source.video_asset_ref)
            if source.ref_image_asset_id:
                asset = db.get(Asset, source.ref_image_asset_id)
                if asset and asset.project_id == source.project_id:
                    character.ref_image_asset_id = asset_for_series(
                        db, asset, pid, user.id).id
            db.add(character)
            db.flush()
            pending_keys.add(key)
            created.append(character.id)
        if source_project:
            target.style = source_project.style
            merged = list(target.glossary or [])
            existing = {json.dumps(x, ensure_ascii=False, sort_keys=True) for x in merged}
            for item in source_project.glossary or []:
                key = json.dumps(item, ensure_ascii=False, sort_keys=True)
                if key not in existing:
                    merged.append(item)
                    existing.add(key)
            target.glossary = merged
        db.commit()
    except Exception:
        db.rollback()
        raise
    from .deps import audit
    audit(db, user, "series.import", target.title,
          f"导入 {len(created)} · 跳过 {len(skipped)} · 风格术语 {body.include_profile}")
    return {"created": created, "skipped": skipped, "count": len(created),
            "source_project_id": source_project.id if source_project else None}


@router.post("/projects/{pid}/characters")
def create_character(pid: int, body: CharacterIn,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_project(db, user, pid)
    values = body.model_dump()
    values["kind"] = _valid_kind(values["kind"])
    values["name"] = values["name"].strip()
    if not values["name"]:
        raise HTTPException(400, "主体名称不能为空")
    _check_duplicate(db, pid, values["kind"], values["name"])
    if values["kind"] != "character":
        values["voice"] = ""
    c = Character(project_id=pid, **values)
    db.add(c)
    db.commit()
    db.refresh(c)
    return _char_out(c)


@router.patch("/characters/{cid}")
def patch_character(cid: int, body: CharacterPatch,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = own_character(db, user, cid)
    patch = body.model_dump(exclude_none=True)
    if "kind" in patch:
        patch["kind"] = _valid_kind(patch["kind"])
    if "name" in patch:
        patch["name"] = patch["name"].strip()
        if not patch["name"]:
            raise HTTPException(400, "主体名称不能为空")
    kind = patch.get("kind", c.kind)
    name = patch.get("name", c.name)
    _check_duplicate(db, c.project_id, kind, name, c.id)
    if kind != "character":
        patch["voice"] = ""
        c.video_asset_ref = ""
    for k, v in patch.items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    return _char_out(c)


@router.delete("/characters/{cid}")
def delete_character(cid: int, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    c = own_character(db, user, cid)
    linked = (db.query(ShotSubject).filter(ShotSubject.subject_id == cid).first())
    if linked:
        raise HTTPException(409, "该主体仍被分镜引用，请先解除镜头主体关联")
    c.ref_image_asset_id = None
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.post("/episodes/{eid}/subjects/extract")
def extract_episode_subjects(eid: int, user: User = Depends(get_current_user),
                             db: Session = Depends(get_db)):
    e = own_episode(db, user, eid)
    org = resolve_org(db, user, db.get(Project, e.project_id))
    job = create_job(db, "extract_subjects", {"episode_id": eid},
                     org_id=org, user_id=user.id)
    return {"job_id": job.id}


@router.post("/characters/{cid}/image")
def gen_character_image(cid: int, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    c = own_character(db, user, cid)
    org = resolve_org(db, user, db.get(Project, c.project_id))
    return {"job_id": create_job(db, "gen_character_image",
                                 {"character_id": cid}, org_id=org, user_id=user.id).id}


@router.post("/characters/{cid}/image/upload")
async def upload_character_image(cid: int, file: UploadFile,
                                 user: User = Depends(get_current_user),
                                 db: Session = Depends(get_db)):
    """上传本地图片作为主体参考图。"""
    c = own_character(db, user, cid)
    name = (file.filename or "").lower()
    ext = next((x for x in (".png", ".jpg", ".jpeg", ".webp") if name.endswith(x)), None)
    if not ext:
        raise HTTPException(400, "仅支持 png / jpg / webp 图片")
    from ..uploads import check_upload_rate, read_upload, valid_media
    check_upload_rate(user.id)
    data = await read_upload(file, 20 * 1024 * 1024)
    if not valid_media(data, ext):
        raise HTTPException(400, "图片内容与扩展名不符或格式已损坏")
    asset = save_asset(db, kind="image", data=data, ext=ext, project_id=c.project_id,
                       meta={"character_id": c.id, "uploaded": True,
                             "filename": file.filename or ""})
    c.ref_image_asset_id = asset.id
    c.video_asset_ref = ""
    db.commit()
    return _char_out(c)


@router.post("/characters/{cid}/video-asset")
def create_character_video_asset(cid: int, user: User = Depends(get_current_user),
                                 db: Session = Depends(get_db)):
    """显式创建千帆虚拟角色素材；项目内共享，不对其他用户/应用公开。"""
    import time
    from ..config import load_config
    from ..gateway import get_gateway_for_payload
    from ..security import sign_asset
    c = own_character(db, user, cid)
    if c.kind != "character":
        raise HTTPException(400, "只有角色可以创建虚拟角色素材")
    if not c.ref_image_asset_id:
        raise HTTPException(400, "请先生成或上传角色参考图")
    public_base = (load_config().get("video", {}).get("public_base_url") or "").rstrip("/")
    if not public_base:
        raise HTTPException(400, "请先配置公网站点地址后再创建视频角色素材")
    gateway = get_gateway_for_payload(db, {"uid": user.id})
    if not hasattr(gateway, "ensure_video_asset"):
        raise HTTPException(400, "当前登录方式不支持创建视频角色素材")
    expires = int(time.time()) + 2 * 3600
    url = (f"{public_base}/api/assets/{c.ref_image_asset_id}/public"
           f"?expires={expires}&sig={sign_asset(c.ref_image_asset_id, expires)}")
    try:
        c.video_asset_ref = gateway.ensure_video_asset(c.name, url)
    except Exception as e:
        raise HTTPException(502, f"创建视频角色素材失败：{e}") from e
    db.commit()
    return _char_out(c)


@router.post("/characters/{cid}/voice-preview")
def character_voice_preview(cid: int, body: dict | None = None,
                            user: User = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    """角色音色试听：同步生成一小段音频，场景/道具无音色。"""
    from ..models import Job
    c = own_character(db, user, cid)
    if c.kind != "character":
        raise HTTPException(400, "只有角色支持音色试听")
    body = body or {}
    org = resolve_org(db, user, db.get(Project, c.project_id))
    try:
        data = preview_character_voice(db, str(body.get("text") or ""),
                                       c.voice or "", str(body.get("emotion") or ""),
                                       user_id=user.id)
    except Exception as e:
        raise HTTPException(502, f"试听失败：{e}")
    db.add(Job(type="gen_tts", status="done", payload={"preview": True},
               org_id=org, user_id=user.id))
    db.commit()
    ext = ".wav" if data[:4] == b"RIFF" else ".mp3"
    mime = "audio/wav" if ext == ".wav" else "audio/mpeg"
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f'inline; filename="preview{ext}"'})
