"""镜头审阅、客户审阅链接与公开审阅页 API。"""
import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import Comment, Episode, Organization, Project, ReviewLink, Shot, User
from ..services.review import REVIEW_STATUSES, current_visual_id, set_shot_review
from .deps import (audit, can_manage_project, get_current_user, get_db, own_episode,
                   own_shot)
from .shots import _shot_out, _shots_out

router = APIRouter(prefix="/api", tags=["review"])


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReviewIn(BaseModel):
    status: str
    content: str = Field("", max_length=2000)


class ReviewBatchIn(BaseModel):
    status: str
    shot_ids: list[int] | None = Field(None, max_length=200)


class ReviewLinkIn(BaseModel):
    days: int = Field(7, ge=1, le=30)
    public_demo: bool = False


class PublicReviewIn(BaseModel):
    status: str
    reviewer_name: str = Field("", max_length=64)
    content: str = Field("", max_length=2000)


def _add_comment(db: Session, shot: Shot, content: str, user_id: int, username: str):
    content = content.strip()
    if content:
        db.add(Comment(shot_id=shot.id, user_id=user_id,
                       username=username.strip(), content=content))


@router.post("/shots/{sid}/review")
def review_shot(sid: int, body: ReviewIn, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    shot = own_shot(db, user, sid)
    if body.status not in REVIEW_STATUSES:
        raise HTTPException(400, "审阅状态无效")
    if body.status == "changes" and not body.content.strip():
        raise HTTPException(400, "请求修改时请填写具体意见")
    try:
        set_shot_review(shot, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    _add_comment(db, shot, body.content, user.id, user.display_name or user.username)
    db.commit()
    audit(db, user, "shot.review", f"镜头 {shot.id}", body.status)
    return _shot_out(db, shot)


@router.post("/episodes/{eid}/review")
def review_episode(eid: int, body: ReviewBatchIn,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    if body.status not in ("pending", "approved", "unsubmitted"):
        raise HTTPException(400, "批量审阅仅支持 pending / approved / unsubmitted")
    shots = (db.query(Shot).filter_by(episode_id=eid, enabled=True)
             .order_by(Shot.seq, Shot.id).all())
    if body.shot_ids is not None:
        wanted = set(body.shot_ids)
        if not wanted.issubset({s.id for s in shots}):
            raise HTTPException(400, "镜头不属于当前剧集")
        shots = [s for s in shots if s.id in wanted]
    if not shots:
        raise HTTPException(400, "没有可审阅的启用镜头")
    try:
        for shot in shots:
            set_shot_review(shot, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    audit(db, user, "episode.review", f"剧集 {eid}", f"{body.status} · {len(shots)} 镜")
    return {"items": _shots_out(db, shots), "count": len(shots)}


@router.post("/episodes/{eid}/review-links")
def create_review_link(eid: int, body: ReviewLinkIn,
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    episode = own_episode(db, user, eid)
    project = db.get(Project, episode.project_id)
    if not can_manage_project(db, user, project):
        raise HTTPException(403, "只有项目所有者或组织管理员可以创建外部审阅链接")
    org = db.get(Organization, project.org_id) if project.org_id else None
    if org and not org.allow_external_review:
        raise HTTPException(403, "组织策略已禁用外部审阅链接，请联系团队管理员")
    if body.public_demo and user.role != "admin":
        raise HTTPException(403, "只有平台管理员可以创建公开演示审阅链接")
    token = secrets.token_urlsafe(32)
    link = ReviewLink(token_hash=hashlib.sha256(token.encode()).hexdigest(),
                      episode_id=eid, created_by=user.id,
                      expires_at=_now() + timedelta(days=body.days),
                      is_public_demo=body.public_demo)
    db.add(link)
    db.commit()
    db.refresh(link)
    audit(db, user, "review_link.create", f"剧集 {eid}",
          f"有效期 {body.days} 天" + ("（公开演示）" if body.public_demo else ""),
          org_id=project.org_id)
    return {"id": link.id, "path": f"/#/review/{token}", "public_demo": link.is_public_demo,
            "expires_at": link.expires_at.isoformat() + "Z"}


@router.get("/episodes/{eid}/review-links")
def list_review_links(eid: int, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    rows = (db.query(ReviewLink).filter_by(episode_id=eid)
            .order_by(ReviewLink.id.desc()).limit(50).all())
    return [{"id": x.id, "expires_at": x.expires_at.isoformat() + "Z",
             "revoked": x.revoked, "created_at": x.created_at.isoformat() + "Z",
             "expired": x.expires_at <= _now()} for x in rows]


@router.delete("/review-links/{link_id}")
def revoke_review_link(link_id: int, user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    link = db.get(ReviewLink, link_id)
    if not link:
        raise HTTPException(404, "审阅链接不存在")
    episode = own_episode(db, user, link.episode_id)
    project = db.get(Project, episode.project_id)
    if not can_manage_project(db, user, project):
        raise HTTPException(403, "只有项目所有者或组织管理员可以撤销链接")
    link.revoked = True
    db.commit()
    audit(db, user, "review_link.revoke", f"剧集 {episode.id}", f"链接 {link.id}",
          org_id=project.org_id)
    return {"ok": True}


def _valid_link(db: Session, token: str) -> ReviewLink:
    link = db.query(ReviewLink).filter_by(
        token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
    if not link or link.revoked or link.expires_at <= _now():
        raise HTTPException(404, "审阅链接无效、已过期或已撤销")
    creator = db.get(User, link.created_by)
    if not creator or creator.status != "active":
        raise HTTPException(404, "审阅链接无效、已过期或已撤销")
    try:
        own_episode(db, creator, link.episode_id)
    except HTTPException as e:
        raise HTTPException(404, "审阅链接无效、已过期或已撤销") from e
    return link


def _public_shot(db: Session, link: ReviewLink, sid: int) -> Shot:
    shot = db.get(Shot, sid)
    if not shot or shot.episode_id != link.episode_id or not shot.enabled:
        raise HTTPException(404, "镜头不存在")
    return shot


def _comments_by_shot(db: Session, shot_ids: list[int]) -> dict[int, list[dict]]:
    rows = (db.query(Comment, User).join(User, Comment.user_id == User.id)
            .filter(Comment.shot_id.in_(shot_ids or [0])).order_by(Comment.id).all())
    out = {sid: [] for sid in shot_ids}
    for comment, user in rows:
        out[comment.shot_id].append({"id": comment.id, "content": comment.content,
            "display_name": comment.username or user.display_name or user.username,
            "created_at": comment.created_at.isoformat() + "Z"})
    return out


def _public_review_payload(db: Session, link: ReviewLink, demo: bool) -> dict:
    episode = db.get(Episode, link.episode_id)
    project = db.get(Project, episode.project_id)
    shots = (db.query(Shot).filter_by(episode_id=episode.id, enabled=True)
             .order_by(Shot.seq, Shot.id).all())
    serialized = _shots_out(db, shots)
    comments = _comments_by_shot(db, [s.id for s in shots])
    allowed = {"id", "seq", "description", "speaker", "dialogue", "duration_sec",
               "review_status", "review_stale", "image_url", "video_url", "audio_url"}
    items = [{k: v for k, v in s.items() if k in allowed} |
             {"comments": comments.get(s["id"], [])} for s in serialized]
    return {"episode": {"id": episode.id, "title": episode.title, "index": episode.index},
            "project_title": project.title if project else "",
            "expires_at": link.expires_at.isoformat() + "Z", "demo": bool(demo),
            "source": "review_link", "items": items}


@router.get("/review/{token}")
def public_review(token: str, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    link = _valid_link(db, token)
    return _public_review_payload(db, link, link.is_public_demo)


@router.get("/public/demo-review")
def public_demo_review(response: Response, request: Request, lang: str = "zh",
                       db: Session = Depends(get_db)):
    """官方公开审片演示入口：优先用最新有效官方演示 ReviewLink；未设置时回落内置只读示例分镜（永不依赖管理员登录）。"""
    response.headers["Cache-Control"] = "no-store"
    link = (db.query(ReviewLink)
            .filter(ReviewLink.is_public_demo.is_(True), ReviewLink.revoked.is_(False),
                    ReviewLink.expires_at > _now())
            .order_by(ReviewLink.id.desc()).first())
    if link:
        creator = db.get(User, link.created_by)
        if creator and creator.status == "active":
            try:
                own_episode(db, creator, link.episode_id)
                return _public_review_payload(db, link, demo=True)
            except HTTPException:
                pass
    from ..services.sample_storyboard import SAMPLE_SHOTS
    key = lang if lang in SAMPLE_SHOTS else ("en" if lang.startswith("en") else "zh")
    rows = [{"seq": i, "description": r["description"], "speaker": r["speaker"],
             "dialogue": r["dialogue"], "duration_sec": r["duration_sec"],
             "review_status": "pending", "review_stale": False,
             "image_url": None, "video_url": None, "audio_url": None, "comments": []}
            for i, r in enumerate(SAMPLE_SHOTS[key], start=1)]
    titles = {
        "zh": ("官方演示 · 客户审片流程示例", "第 1 集（内置示例分镜）"),
        "en": ("Official demo · Client review workflow", "Episode 1 (built-in sample storyboard)"),
        "ja": ("公式デモ · 顧客レビュー手順の例", "第1話（組み込みサンプル分鏡）"),
        "ko": ("공식 데모 · 고객 리뷰 흐름 예시", "1화 (기본 제공 샘플 스토리보드)"),
    }
    pt, et = titles.get(key, titles["zh"])
    return {"episode": {"id": 0, "title": et, "index": 1}, "project_title": pt,
            "expires_at": None, "demo": True, "source": "builtin_sample", "items": rows}


_write_attempts: dict[str, list[float]] = {}


def _check_public_write(link: ReviewLink, request: Request) -> None:
    key = f"{link.id}:{request.client.host if request.client else 'unknown'}"
    now = time.time()
    attempts = [x for x in _write_attempts.get(key, []) if now - x < 60]
    if len(attempts) >= 20:
        raise HTTPException(429, "操作过于频繁，请稍后再试")
    attempts.append(now)
    _write_attempts[key] = attempts


@router.post("/review/{token}/shots/{sid}")
def public_review_shot(token: str, sid: int, body: PublicReviewIn, request: Request,
                       response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    link = _valid_link(db, token)
    if link.is_public_demo:
        raise HTTPException(403, "官方演示审片链接为只读模式，请在团队项目中体验完整审阅")
    _check_public_write(link, request)
    shot = _public_shot(db, link, sid)
    if body.status not in ("approved", "changes"):
        raise HTTPException(400, "外部审阅仅支持通过或请求修改")
    name = body.reviewer_name.strip()
    if not name:
        raise HTTPException(400, "请填写审阅人姓名")
    if body.status == "changes" and not body.content.strip():
        raise HTTPException(400, "请求修改时请填写具体意见")
    try:
        set_shot_review(shot, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    _add_comment(db, shot, body.content, link.created_by, name)
    db.commit()
    creator = db.get(User, link.created_by)
    audit(db, creator, "shot.external_review", f"镜头 {shot.id}",
          f"{body.status} · {name[:64]}")
    return {"ok": True, "review_status": shot.review_status}
