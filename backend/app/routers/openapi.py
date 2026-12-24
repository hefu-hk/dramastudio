"""开放 API v1（docs/12 P2）：只读端点，X-API-Key 鉴权，资源可见性与所属用户一致。

首批端点覆盖外部集成最常见诉求（拉项目清单与成片素材）；写操作仍走主会话。
"""
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..models import Asset, Episode, Project, Shot, User
from .deps import accessible_project_ids, get_db, own_episode, own_project
from .apikeys import user_by_apikey

router = APIRouter(prefix="/api/v1", tags=["openapi"])


def apikey_user(x_api_key: str = Header(default=""),
                db: Session = Depends(get_db)) -> User:
    user = user_by_apikey(x_api_key.strip(), db)
    if not user:
        raise HTTPException(401, "无效或已撤销的 API Key")
    return user


@router.get("/projects")
def v1_projects(user: User = Depends(apikey_user), db: Session = Depends(get_db)):
    ids = accessible_project_ids(db, user)
    rows = (db.query(Project).filter(Project.id.in_(ids or [0]))
            .order_by(Project.id.desc()).limit(200).all())
    return [{"id": p.id, "title": p.title, "genre": p.genre, "style": p.style,
             "status": p.status, "created_at": p.created_at} for p in rows]


@router.get("/projects/{pid}/episodes")
def v1_episodes(pid: int, user: User = Depends(apikey_user),
                db: Session = Depends(get_db)):
    own_project(db, user, pid)
    rows = (db.query(Episode).filter_by(project_id=pid)
            .order_by(Episode.index).all())
    return [{"id": e.id, "index": e.index, "title": e.title, "status": e.status}
            for e in rows]


@router.get("/episodes/{eid}/assets")
def v1_assets(eid: int, kind: str = "", user: User = Depends(apikey_user),
              db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    q = db.query(Asset).filter(Asset.episode_id == eid)
    if kind in ("image", "video", "audio"):
        q = q.filter(Asset.kind == kind)
    rows = q.order_by(Asset.id.desc()).limit(200).all()
    return [{"id": a.id, "kind": a.kind, "url": a.to_dict()["url"], "meta": a.meta}
            for a in rows]


@router.get("/episodes/{eid}/shots")
def v1_shots(eid: int, user: User = Depends(apikey_user),
             db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    rows = (db.query(Shot).filter_by(episode_id=eid)
            .order_by(Shot.seq, Shot.id).all())
    return [{"id": s.id, "seq": s.seq, "description": s.description,
             "speaker": s.speaker, "dialogue": s.dialogue,
             "duration_sec": s.duration_sec,
             "status": s.to_dict()["status"], "voiced": s.to_dict()["voiced"]}
            for s in rows]
