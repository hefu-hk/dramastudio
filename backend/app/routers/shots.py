from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import (Asset, Character, Comment, Episode, Project, Shot, ShotReference,
                      ShotSubject, User)
from .deps import (audit, create_job, get_current_user, get_db, own_asset, own_episode,
                   own_project, own_shot, resolve_org)
router = APIRouter(prefix="/api", tags=["storyboard"])

_CAMERAS = {"固定", "推近", "拉远", "左摇", "右摇", "上摇", "下摇", "跟随", "环绕"}


class ShotIn(BaseModel):
    scene_no: int = Field(1, ge=1, le=10000)
    shot_type: str = Field("中景", max_length=16)
    description: str = Field("", max_length=20000)
    speaker: str = Field("", max_length=64)
    dialogue: str = Field("", max_length=20000)
    duration_sec: float = Field(4.0, ge=1, le=60)
    camera: str = Field("固定", max_length=16)
    emotion: str = Field("", max_length=16)


class ShotPatch(BaseModel):
    seq: int | None = Field(None, ge=1, le=10000)
    scene_no: int | None = Field(None, ge=1, le=10000)
    shot_type: str | None = Field(None, max_length=16)
    description: str | None = Field(None, max_length=20000)
    speaker: str | None = Field(None, max_length=64)
    dialogue: str | None = Field(None, max_length=20000)
    duration_sec: float | None = Field(None, ge=1, le=60)
    camera: str | None = Field(None, max_length=16)
    emotion: str | None = Field(None, max_length=16)
    negative_prompt: str | None = Field(None, max_length=500)
    seed: int | None = Field(None, ge=-1, le=2147483647)   # -1 = 恢复随机（置空）
    enabled: bool | None = None
    image_prompt: str | None = Field(None, max_length=20000)
    image_mode: str | None = None
    video_prompt: str | None = Field(None, max_length=20000)
    video_mode: str | None = None
    subject_ids: list[int] | None = Field(None, max_length=50)


class ImageMode(BaseModel):
    mode: str = "auto"          # auto | t2i | i2i


class VideoMode(BaseModel):
    mode: str = "auto"          # auto | t2v | i2v | motion


class ReferenceItem(BaseModel):
    asset_id: int
    usage: str = "visual"


class ReferencesIn(BaseModel):
    references: list[ReferenceItem] = Field(default_factory=list, max_length=20)


class BatchIn(BaseModel):
    kind: str                       # image | video | tts
    shot_ids: list[int] | None = None   # 不传 = 全部符合条件的镜头
    force: bool = False             # true 时已有资产的镜头也重新生成
    mode: str = "auto"              # video 生成方式：auto | t2v | i2v（透传到任务 payload）


class ReorderIn(BaseModel):
    order: list[int]


class ExportIn(BaseModel):
    aspect: str | None = None       # 16:9 | 9:16 | 1:1，不传用剧集设置
    preview: bool = False           # true=静态画面动态分镜；不生成正式镜头视频


def _shots_out(db: Session, shots: list[Shot]) -> list[dict]:
    """批量装配镜头详情，保持与单镜头序列化一致，避免按镜头重复查询。"""
    from ..security import signed_asset_url
    from ..services.media import asset_path
    from ..services.subject_gen import subject_label

    shots = list(shots)
    if not shots:
        return []
    shot_ids = [s.id for s in shots]
    episodes = {e.id: e for e in db.query(Episode).filter(
        Episode.id.in_({s.episode_id for s in shots})).all()}
    projects = {p.id: p for p in db.query(Project).filter(Project.id.in_(
        {e.project_id for e in episodes.values()} or [0])).all()}
    characters = (db.query(Character).filter(Character.project_id.in_(list(projects) or [0]))
                  .order_by(Character.id).all())
    character_by_id = {c.id: c for c in characters}
    speakers = {}
    for c in characters:
        if c.kind == "character":
            speakers.setdefault((c.project_id, c.name), c)

    subjects_by_shot = {sid: [] for sid in shot_ids}
    links = (db.query(ShotSubject).filter(ShotSubject.shot_id.in_(shot_ids))
             .order_by(ShotSubject.shot_id, ShotSubject.id).all())
    for link in links:
        character = character_by_id.get(link.subject_id)
        if character:
            subjects_by_shot[link.shot_id].append(character)
    references_by_shot = {sid: [] for sid in shot_ids}
    reference_rows = (db.query(ShotReference).filter(ShotReference.shot_id.in_(shot_ids))
                      .order_by(ShotReference.shot_id, ShotReference.id).all())
    for reference in reference_rows:
        references_by_shot[reference.shot_id].append(reference)

    def prompt_subjects(shot: Shot) -> list[Character]:
        episode = episodes.get(shot.episode_id)
        project_id = episode.project_id if episode else None
        name = (shot.speaker or "").strip()
        speaker = speakers.get((project_id, name)) if name else None
        rows = list(subjects_by_shot[shot.id])
        if speaker and all(c.id != speaker.id for c in rows):
            rows.append(speaker)
        return rows

    asset_ids = set()
    for shot in shots:
        for column in ("image", "video", "audio", "ref_video", "sfx"):
            aid = getattr(shot, f"{column}_asset_id")
            if aid:
                asset_ids.add(aid)
        asset_ids.update(c.ref_image_asset_id for c in prompt_subjects(shot)
                         if c.ref_image_asset_id)
    asset_ids.update(r.asset_id for r in reference_rows)
    assets = {a.id: a for a in db.query(Asset).filter(Asset.id.in_(asset_ids or [0])).all()}

    out = []
    for shot in shots:
        data = shot.to_dict()
        from ..services.review import current_visual_id, review_stale
        data["current_visual_asset_id"] = current_visual_id(shot)
        data["review_stale"] = review_stale(shot)
        episode = episodes.get(shot.episode_id)
        project = projects.get(episode.project_id) if episode else None
        parts = []
        for subject in prompt_subjects(shot):
            if (subject.description or "").strip():
                parts.append(f"{subject_label(subject.kind)}「{subject.name}」："
                             f"{subject.description.strip()}")
        parts += [shot.description, f"{shot.shot_type}景别", "短剧剧集画面"]
        if project and (project.style or "").strip():
            parts.append(f"{project.style.strip()}风格")
        if (shot.negative_prompt or "").strip():
            parts.append(f"避免出现：{shot.negative_prompt.strip()}")
        default_prompt = "，".join(p for p in parts if p)
        data["effective_video_prompt"] = ((shot.video_prompt or "").strip() or default_prompt)
        data["effective_image_prompt"] = ((shot.image_prompt or "").strip() or default_prompt)
        for key, column in (("image", "image"), ("video", "video"),
                            ("audio", "audio"), ("refvideo", "ref_video"), ("sfx", "sfx")):
            aid = getattr(shot, f"{column}_asset_id")
            data[f"{key}_url"] = signed_asset_url(aid) if aid else None
        subjects = subjects_by_shot[shot.id]
        data["subjects"] = [c.to_dict() for c in subjects]
        data["subject_ids"] = [c.id for c in subjects]
        references = []
        linked_assets = set()
        for reference in references_by_shot[shot.id]:
            asset = assets.get(reference.asset_id)
            if asset:
                references.append({**asset.to_dict(), "usage": reference.usage,
                                   "reference_id": reference.id})
                linked_assets.add(asset.id)
        if shot.ref_video_asset_id and shot.ref_video_asset_id not in linked_assets:
            asset = assets.get(shot.ref_video_asset_id)
            if asset:
                references.append({**asset.to_dict(), "usage": "motion", "legacy": True})
        data["references"] = references
        existing = {r.asset_id for r in references_by_shot[shot.id]}
        if shot.image_asset_id:
            existing.add(shot.image_asset_id)
        suggested = []
        for subject in prompt_subjects(shot):
            aid = subject.ref_image_asset_id
            if not aid or aid in existing:
                continue
            asset = assets.get(aid)
            if (not asset or asset.kind != "image" or not project
                    or asset.project_id != project.id):
                continue
            try:
                available = asset_path(asset.path).is_file()
            except ValueError:
                available = False
            if not available:
                continue
            existing.add(aid)
            suggested.append({**asset.to_dict(), "usage": "visual", "suggested": True,
                              "subject_id": subject.id, "subject_name": subject.name})
        data["suggested_references"] = suggested
        out.append(data)
    return out


def _shot_out(db: Session, shot: Shot) -> dict:
    return _shots_out(db, [shot])[0]


def _set_shot_subjects(db: Session, shot: Shot, subject_ids: list[int]) -> None:
    episode = db.get(Episode, shot.episode_id)
    ids = list(dict.fromkeys(subject_ids))
    rows = (db.query(Character).filter(Character.id.in_(ids or [0]),
                                       Character.project_id == episode.project_id).all())
    if len(rows) != len(ids):
        raise HTTPException(400, "主体不存在或不属于当前项目")
    db.query(ShotSubject).filter_by(shot_id=shot.id).delete(synchronize_session=False)
    for subject_id in ids:
        db.add(ShotSubject(shot_id=shot.id, subject_id=subject_id))


@router.get("/episodes/{eid}/shots")
def list_shots(eid: int, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    shots = (db.query(Shot).filter(Shot.episode_id == eid)
             .order_by(Shot.seq, Shot.id).all())
    return _shots_out(db, shots)


@router.post("/episodes/{eid}/storyboard/generate")
def generate_storyboard(eid: int, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    e = own_episode(db, user, eid)
    org = resolve_org(db, user, db.get(Project, e.project_id))
    has_reviewable = (db.query(Shot.id).join(Episode, Shot.episode_id == Episode.id)
                      .join(Project, Episode.project_id == Project.id)
                      .filter(Project.owner_id == user.id).first())
    job = create_job(db, "gen_storyboard", {"episode_id": eid}, org_id=org, user_id=user.id)
    return {"job_id": job.id, "is_first_reviewable": not has_reviewable}


@router.post("/episodes/{eid}/sample-shots")
def add_sample_shots(eid: int, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """载入平台内置原创示例分镜：纯本地写库，不创建 Job、不调用任何模型网关，零生成/扣费。

    仅允许空剧集导入，避免覆盖已有分镜。
    """
    from ..services.sample_storyboard import SAMPLE_SHOTS
    e = own_episode(db, user, eid)
    if db.query(Shot.id).filter(Shot.episode_id == eid).first():
        raise HTTPException(409, "当前剧集已有镜头，请先清空镜头或新建剧集后再载入示例分镜")
    has_reviewable = (db.query(Shot.id).join(Episode, Shot.episode_id == Episode.id)
                      .join(Project, Episode.project_id == Project.id)
                      .filter(Project.owner_id == user.id).first())
    lang_key = (getattr(e, "language", None) or "zh").strip().lower()
    if lang_key not in SAMPLE_SHOTS:
        lang_key = "en" if lang_key.startswith("en") else "zh"
    items = [Shot(episode_id=eid, seq=i, review_status="unsubmitted", **row)
             for i, row in enumerate(SAMPLE_SHOTS[lang_key], start=1)]
    for s in items:
        db.add(s)
    db.commit()
    for s in items:
        db.refresh(s)
    audit(db, user, "episode.sample_shots", f"剧集 {eid}", f"{len(items)} 镜（内置示例，零模型调用）")
    return {"items": _shots_out(db, items), "count": len(items),
            "is_first_reviewable": not has_reviewable}


@router.post("/episodes/{eid}/shots")
def add_shot(eid: int, body: ShotIn, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    last = (db.query(Shot).filter(Shot.episode_id == eid)
            .order_by(Shot.seq.desc()).first())
    s = Shot(episode_id=eid, seq=(last.seq + 1) if last else 1, **body.model_dump())
    db.add(s)
    db.commit()
    db.refresh(s)
    return _shot_out(db, s)


@router.patch("/shots/{sid}")
def patch_shot(sid: int, body: ShotPatch,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = own_shot(db, user, sid)
    patch = body.model_dump(exclude_none=True)
    subject_ids = patch.pop("subject_ids", None)
    if "seed" in patch and patch["seed"] is not None and patch["seed"] < 0:
        patch["seed"] = None                    # -1 约定为恢复随机
    if "camera" in patch:
        cam = (patch["camera"] or "固定").strip() or "固定"
        patch["camera"] = cam if cam in _CAMERAS else "固定"
    if "image_mode" in patch and patch["image_mode"] not in ("auto", "t2i", "i2i"):
        raise HTTPException(400, "image_mode 只能是 auto / t2i / i2i")
    if "video_mode" in patch and patch["video_mode"] not in ("auto", "t2v", "i2v", "motion"):
        raise HTTPException(400, "video_mode 只能是 auto / t2v / i2v / motion")
    content_keys = {"scene_no", "shot_type", "description", "speaker", "dialogue",
                    "duration_sec", "camera", "emotion", "negative_prompt", "seed",
                    "image_prompt", "image_mode", "video_prompt", "video_mode"}
    content_changed = any(k in content_keys and getattr(s, k) != v
                          for k, v in patch.items())
    for k, v in patch.items():
        setattr(s, k, v)
    if subject_ids is not None:
        _set_shot_subjects(db, s, subject_ids)
    if ((subject_ids is not None or content_changed)
            and (s.review_status == "approved" or s.approved_asset_id)):
        from ..services.review import invalidate_shot_review
        invalidate_shot_review(s)
    db.commit()
    db.refresh(s)
    return _shot_out(db, s)


@router.post("/episodes/{eid}/shots/reorder")
def reorder_shots(eid: int, body: ReorderIn,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """时间线镜头重排：order 为完整的镜头 id 顺序，按位置重写 seq。"""
    own_episode(db, user, eid)
    shots = {s.id: s for s in db.query(Shot).filter(Shot.episode_id == eid).all()}
    if set(body.order) != set(shots) or len(body.order) != len(shots):
        raise HTTPException(400, "order 必须恰好包含该剧集全部镜头 id 各一次")
    for i, sid in enumerate(body.order, start=1):
        shots[sid].seq = i
    db.commit()
    return {"ok": True, "count": len(body.order)}


@router.post("/episodes/{eid}/batch")
def batch_generate(eid: int, body: BatchIn,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """批量生成：按 kind 为（全部或指定）镜头创建任务；默认只处理缺失的，force 可强制重生成。"""
    e = own_episode(db, user, eid)
    org = resolve_org(db, user, db.get(Project, e.project_id))
    if body.kind not in ("image", "video", "tts"):
        raise HTTPException(400, "kind 只能是 image / video / tts")
    if body.mode not in ("auto", "t2v", "i2v"):
        raise HTTPException(400, "mode 只能是 auto / t2v / i2v")
    shots = (db.query(Shot).filter(Shot.episode_id == eid)
             .order_by(Shot.seq, Shot.id).all())
    if body.shot_ids:
        wanted = set(body.shot_ids)
        shots = [s for s in shots if s.id in wanted]
    eligible = []
    for s in shots:
        has = (s.image_asset_id if body.kind == "image" else
               s.video_asset_id if body.kind == "video" else s.audio_asset_id)
        if body.kind == "image" and not has and s.video_asset_id:
            continue                       # 已有视频的镜头无需再补图
        if has and not body.force:
            continue
        if body.kind == "tts" and not (s.dialogue or "").strip():
            continue
        eligible.append(s)
    if body.kind == "video":
        from ..services.media import resolve_video_reference_ids
        for s in eligible:
            try:
                resolve_video_reference_ids(db, s, body.mode)
            except ValueError as e:
                raise HTTPException(400, f"第{s.seq}镜：{e}") from e
    jobs = []
    for s in eligible:
        payload = {"shot_id": s.id}
        if body.kind == "video":
            s.video_mode = body.mode
        if body.kind == "video" and body.mode != "auto":
            payload["v_mode"] = body.mode
        jobs.append(create_job(db, f"gen_{body.kind}", payload,
                               org_id=org, user_id=user.id).id)
    return {"job_ids": jobs, "count": len(jobs)}


@router.delete("/shots/{sid}/image-reference")
def detach_shot_image(sid: int, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """只解除镜头参考图，不删除项目素材库中的文件。"""
    s = own_shot(db, user, sid)
    s.image_asset_id = None
    if s.video_mode in ("i2v", "motion"):
        s.video_mode = "t2v"
    db.commit()
    return _shot_out(db, s)


@router.delete("/shots/{sid}")
def delete_shot(sid: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    s = own_shot(db, user, sid)
    db.query(ShotReference).filter_by(shot_id=sid).delete(synchronize_session=False)
    db.query(ShotSubject).filter_by(shot_id=sid).delete(synchronize_session=False)
    db.delete(s)
    db.commit()
    return {"ok": True}


def _shot_org(db: Session, user: User, sid: int):
    """镜头 → 剧集 → 项目 → 计费组织。"""
    s = own_shot(db, user, sid)
    ep = db.get(Episode, s.episode_id)
    return s, resolve_org(db, user, db.get(Project, ep.project_id) if ep else None)


@router.post("/shots/{sid}/image")
def gen_image(sid: int, body: ImageMode | None = None,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    from ..services.media import resolve_image_reference_id
    s, org = _shot_org(db, user, sid)
    mode = (body.mode if body else s.image_mode) or "auto"
    if mode not in ("auto", "t2i", "i2i"):
        raise HTTPException(400, "mode 只能是 auto / t2i / i2i")
    try:
        resolve_image_reference_id(db, s, mode)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.image_mode = mode
    payload = {"shot_id": sid, "image_mode": mode}
    db.commit()
    return {"job_id": create_job(db, "gen_image", payload, org_id=org, user_id=user.id).id}


class UseAssetIn(BaseModel):
    kind: str                     # image | video | audio
    asset_id: int


@router.post("/shots/{sid}/image-ab")
def gen_image_ab(sid: int, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """A/B 选优：主模型 + 备选模型（config image.alt_model）各出一个任务。

    备选任务出图挂到镜头素材库但不抢占当前画面；前端对比后由 use-asset 显式选用。"""
    from ..config import load_config
    s, org = _shot_org(db, user, sid)
    alt = ((load_config().get("image") or {}).get("alt_model") or "").strip()
    if not alt:
        raise HTTPException(400, "未配置备选生图模型（设置 → 图像模型（备选）），无法 A/B 生成")
    main = create_job(db, "gen_image", {"shot_id": sid}, org_id=org, user_id=user.id)
    alt_job = create_job(db, "gen_image", {"shot_id": sid, "ab": "alt"},
                         org_id=org, user_id=user.id)
    return {"job_ids": [main.id, alt_job.id]}


@router.post("/shots/{sid}/use-asset")
def use_asset(sid: int, body: UseAssetIn,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """对比选优/素材库回选；个人原件首次使用时生成当前项目副本。"""
    if body.kind not in ("image", "video", "audio"):
        raise HTTPException(400, "kind 只能是 image / video / audio")
    s = own_shot(db, user, sid)
    asset = own_asset(db, user, body.asset_id)
    if asset.kind != body.kind:
        raise HTTPException(400, "素材类型与选用位置不一致")
    episode = db.get(Episode, s.episode_id)
    if asset.project_id is None:
        from ..services.media import asset_for_project
        try:
            asset = asset_for_project(db, asset, episode.project_id, episode.id)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    same_scope = ((asset.shot_id == s.id) if asset.shot_id else
                  (asset.episode_id == s.episode_id) if asset.episode_id else
                  (asset.project_id == episode.project_id))
    if not same_scope:
        raise HTTPException(403, "只能选用个人素材或本镜头、本剧集、本项目素材")
    col = {"image": "image_asset_id", "video": "video_asset_id",
           "audio": "audio_asset_id"}[body.kind]
    setattr(s, col, asset.id)
    db.commit()
    return _shot_out(db, s)


@router.put("/shots/{sid}/references")
def replace_references(sid: int, body: ReferencesIn,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """原子替换镜头参考集合；个人素材先复制归属，移除关系不删除文件。"""
    s = own_shot(db, user, sid)
    episode = db.get(Episode, s.episode_id)
    clean = []
    seen = {}
    for item in body.references:
        usage = (item.usage or "visual").strip()
        if usage not in ("first_frame", "visual", "motion"):
            raise HTTPException(400, "usage 只能是 first_frame / visual / motion")
        asset = own_asset(db, user, item.asset_id)
        if asset.project_id is None:
            from ..services.media import asset_for_project
            try:
                asset = asset_for_project(db, asset, episode.project_id, episode.id)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
        if asset.project_id != episode.project_id:
            raise HTTPException(403, "只能引用个人素材或当前项目的素材")
        if usage in ("first_frame", "visual") and asset.kind != "image":
            raise HTTPException(400, "首帧和视觉参考只能使用图片素材")
        if usage == "motion" and asset.kind not in ("video", "refvideo"):
            raise HTTPException(400, "动作参考只能使用视频素材")
        if asset.id in seen:
            if seen[asset.id] != usage:
                raise HTTPException(400, "同一素材不能同时设置多种参考用途")
            continue
        seen[asset.id] = usage
        clean.append((asset.id, usage))
    db.query(ShotReference).filter_by(shot_id=sid).delete(synchronize_session=False)
    for asset_id, usage in clean:
        db.add(ShotReference(shot_id=sid, asset_id=asset_id, usage=usage))
    motion_ids = [asset_id for asset_id, usage in clean if usage == "motion"]
    s.ref_video_asset_id = motion_ids[0] if len(motion_ids) == 1 else None
    db.commit()
    db.refresh(s)
    return _shot_out(db, s)


@router.post("/shots/{sid}/video-prompt/generate")
def generate_video_prompt(sid: int, user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    s, org = _shot_org(db, user, sid)
    job = create_job(db, "gen_video_prompt", {"shot_id": sid}, org_id=org, user_id=user.id)
    return {"job_id": job.id}


@router.post("/shots/{sid}/video")
def gen_video(sid: int, body: VideoMode | None = None,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    from ..services.media import resolve_video_reference_ids
    s, org = _shot_org(db, user, sid)
    mode = (body.mode if body else "auto") or "auto"
    if mode not in ("auto", "t2v", "i2v", "motion"):
        raise HTTPException(400, "mode 只能是 auto / t2v / i2v / motion")
    try:
        resolve_video_reference_ids(db, s, mode)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.video_mode = mode
    payload = {"shot_id": sid}
    if mode != "auto":
        payload["v_mode"] = mode
    db.commit()
    return {"job_id": create_job(db, "gen_video", payload, org_id=org, user_id=user.id).id}


@router.post("/shots/{sid}/tts")
def gen_tts(sid: int, user: User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    s, org = _shot_org(db, user, sid)
    return {"job_id": create_job(db, "gen_tts", {"shot_id": sid}, org_id=org, user_id=user.id).id}


class SfxIn(BaseModel):
    preset: str = ""


@router.post("/shots/{sid}/sfx")
def set_sfx(sid: int, body: SfxIn,
            user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """镜头音效：本地合成预设（无模型费用、不占配额），合成时混进片段音轨起点。"""
    from ..services import sfx
    s = own_shot(db, user, sid)
    if body.preset not in sfx.PRESETS:
        raise HTTPException(400, "preset 只能是：" + " / ".join(sfx.PRESETS))
    from ..services.media import save_asset
    data = sfx.render(body.preset)
    asset = save_asset(db, kind="audio", data=data, ext=".wav", shot=s,
                       meta={"sfx": True, "preset": body.preset, "mode": "local"})
    s.sfx_asset_id = asset.id
    db.commit()
    return _shot_out(db, s)


@router.delete("/shots/{sid}/sfx")
def clear_sfx(sid: int, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """解除镜头音效引用（素材保留在素材库）。"""
    s = own_shot(db, user, sid)
    s.sfx_asset_id = None
    db.commit()
    return _shot_out(db, s)


# ---------------- 协作审阅评论（镜头锚点） ----------------

class CommentIn(BaseModel):
    content: str = Field("", max_length=2000)


@router.get("/shots/{sid}/comments")
def list_comments(sid: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    own_shot(db, user, sid)
    rows = (db.query(Comment, User).join(User, Comment.user_id == User.id)
            .filter(Comment.shot_id == sid)
            .order_by(Comment.id.desc()).limit(200).all())
    return [{**c.to_dict(), "display_name": (u.display_name or u.username)
             if c.username == u.username else c.username}
            for c, u in rows]


@router.post("/shots/{sid}/comments")
def add_comment(sid: int, body: CommentIn,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    s = own_shot(db, user, sid)
    content = body.content.strip()
    if not content:
        raise HTTPException(400, "评论内容不能为空")
    c = Comment(shot_id=s.id, user_id=user.id, username=user.username, content=content)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c.to_dict()


@router.delete("/comments/{cid}")
def delete_comment(cid: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """删除评论：仍有项目访问权的作者本人或项目所属组织 owner/admin。"""
    from .deps import org_role
    c = db.get(Comment, cid)
    if not c:
        raise HTTPException(404, "评论不存在")
    shot = own_shot(db, user, c.shot_id)
    ok = c.user_id == user.id
    if not ok:
        ep = db.get(Episode, shot.episode_id)
        proj = db.get(Project, ep.project_id) if ep else None
        ok = bool(proj and proj.org_id and
                  org_role(db, user, proj.org_id) in ("owner", "admin"))
    if not ok:
        raise HTTPException(403, "只有评论作者或团队管理员可以删除")
    db.delete(c)
    db.commit()
    return {"ok": True}


_ALLOWED_MEDIA = {"image": (".png", ".jpg", ".jpeg", ".webp"),
                  "video": (".mp4", ".webm"),
                  "refvideo": (".mp4", ".webm"),
                  "sfx": (".mp3", ".wav")}       # 镜头音效（上传自定义音效）


@router.post("/shots/{sid}/upload-media")
async def upload_shot_media(sid: int, kind: str, file: UploadFile,
                            user: User = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    """上传本地素材：image/video 作为镜头画面，refvideo 作为动作控制参考视频，sfx 作为镜头音效。"""
    if kind not in _ALLOWED_MEDIA:
        raise HTTPException(400, "kind 只能是 image / video / refvideo / sfx")
    s, org = _shot_org(db, user, sid)
    name = (file.filename or "").lower()
    ext = next((e for e in _ALLOWED_MEDIA[kind] if name.endswith(e)), None)
    if not ext:
        raise HTTPException(400, f"仅支持 {'/'.join(_ALLOWED_MEDIA[kind])}")
    from ..uploads import check_upload_rate, read_upload, valid_media
    check_upload_rate(user.id)
    data = await read_upload(file, 100 * 1024 * 1024)
    if not valid_media(data, ext):
        raise HTTPException(400, "文件内容与扩展名不符或格式已损坏")
    from ..services.media import save_asset
    if kind == "sfx":
        asset = save_asset(db, kind="audio", data=data, ext=ext, shot=s,
                           meta={"sfx": True, "uploaded": True,
                                 "filename": file.filename or ""})
        s.sfx_asset_id = asset.id
    else:
        asset = save_asset(db, kind=kind, data=data, ext=ext, shot=s,
                           meta={"uploaded": True, "filename": file.filename or ""})
        if kind == "image":
            s.image_asset_id = asset.id
        elif kind == "refvideo":
            s.ref_video_asset_id = asset.id
            db.query(ShotReference).filter_by(shot_id=sid, usage="motion").delete(
                synchronize_session=False)
            db.add(ShotReference(shot_id=sid, asset_id=asset.id, usage="motion"))
        else:
            s.video_asset_id = asset.id
    db.commit()
    return _shot_out(db, s)


@router.post("/episodes/{eid}/export")
def export_episode(eid: int, body: ExportIn | None = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    episode = own_episode(db, user, eid)
    org = resolve_org(db, user, db.get(Project, episode.project_id))
    payload = {"episode_id": eid, "preview": bool(body and body.preview)}
    if body and body.aspect:
        payload["aspect"] = body.aspect
    return {"job_id": create_job(db, "compose", payload, org_id=org, user_id=user.id).id}


@router.get("/episodes/{eid}/exports")
def list_exports(eid: int, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    rows = (db.query(Asset)
            .filter(Asset.episode_id == eid, Asset.kind == "video",
                    Asset.shot_id.is_(None))
            .order_by(Asset.id.desc()).all())
    from ..services.delivery import ordered_shots, timeline_signature
    signature = timeline_signature(ordered_shots(db, eid))
    out = []
    for asset in rows:
        data = asset.to_dict()
        data["is_current"] = bool((asset.meta or {}).get("source_hash") == signature)
        out.append(data)
    return out


@router.get("/episodes/{eid}/subtitles.srt")
@router.get("/episodes/{eid}/subtitles.vtt")
def download_subtitles(eid: int, request: Request,
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    episode = own_episode(db, user, eid)
    from ..services.delivery import ordered_shots, subtitles
    settings = episode.settings or {}
    vtt = request.url.path.endswith(".vtt")
    content = subtitles(ordered_shots(db, eid), vtt=vtt,
                        with_speaker=(settings.get("subtitle") or {}).get("with_speaker", True))
    ext = "vtt" if vtt else "srt"
    return Response(content=content.encode("utf-8"), media_type=f"text/{'vtt' if vtt else 'plain'}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="episode_{eid}.{ext}"',
                 "Cache-Control": "no-store"})


@router.get("/episodes/{eid}/shot-list.csv")
def download_shot_list(eid: int, user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    from ..services.delivery import ordered_shots, shot_list_csv
    return Response(content=shot_list_csv(ordered_shots(db, eid)).encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="episode_{eid}_shots.csv"',
                 "Cache-Control": "no-store"})


@router.get("/episodes/{eid}/review-report.md")
def download_review_report(eid: int, user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    episode = own_episode(db, user, eid)
    from ..services.delivery import ordered_shots, review_report
    content = review_report(db, episode, ordered_shots(db, eid))
    return Response(content=content.encode("utf-8"), media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="episode_{eid}_review.md"',
                 "Cache-Control": "no-store"})
