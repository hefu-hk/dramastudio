"""任务：按归属轮询查询 + WebSocket 实时推送（短期专用票据）+ 任务中心（重试/最近）。"""
import json

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..jobs import subscribe_jobs, unsubscribe_jobs
from ..models import Episode, Job, OrgMember, Project, Shot, User
from ..security import parse_scoped_token
from .deps import can_access_job, get_current_user, get_db, user_org_ids

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _out(j: Job) -> dict:
    d = j.to_dict()
    d.pop("payload", None)
    return d


@router.get("")
def batch_jobs(ids: str = "", user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    out = []
    parts = [p for p in ids.split(",") if p.strip().isdigit()][:100]
    for part in parts:
        j = db.get(Job, int(part))
        if j and can_access_job(db, user, j):
            out.append(_out(j))
    return out


def _payload_hint(db: Session, payload: dict) -> dict:
    """从任务 payload 推导前端定位信息（剧集/项目），不暴露完整 payload。"""
    eid = payload.get("episode_id")
    sid = payload.get("shot_id")
    if sid and not eid:
        shot = db.get(Shot, sid)
        eid = shot.episode_id if shot else None
    if not eid:
        return {}
    ep = db.get(Episode, eid)
    if not ep:
        return {}
    return {"episode_id": eid, "project_id": ep.project_id}


@router.get("/recent")
def recent_jobs(page_size: int = 20, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    """任务中心：本人发起或本人组织的最近任务（任意状态），附进行中计数。"""
    page_size = min(50, max(1, page_size))
    org_ids = user_org_ids(db, user)
    q = db.query(Job).filter(or_(Job.user_id == user.id,
                                 Job.org_id.in_(org_ids or [0])))
    candidates = q.order_by(Job.id.desc()).limit(max(100, page_size)).all()
    visible = [j for j in candidates if can_access_job(db, user, j)]
    active_candidates = (q.filter(Job.status.in_(("pending", "running")))
                         .order_by(Job.id.desc()).all())
    active = sum(can_access_job(db, user, j) for j in active_candidates)
    rows = visible[:page_size]
    out = []
    for j in rows:
        d = _out(j)
        d["hint"] = _payload_hint(db, j.payload or {})
        out.append(d)
    return {"items": out, "active": active}


@router.get("/{jid}")
def get_job(jid: int, user: User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    j = db.get(Job, jid)
    if not j or not can_access_job(db, user, j):
        raise HTTPException(404, "任务不存在")
    return _out(j)


@router.post("/{jid}/retry")
def retry_job(jid: int, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """失败任务一键重试：保留任务参数，但由当前操作人承担后续模型费用。"""
    j = db.get(Job, jid)
    if not j or not can_access_job(db, user, j):
        raise HTTPException(404, "任务不存在")
    if j.status != "failed":
        raise HTTPException(400, "仅失败任务可重试")
    j.status = "superseded"
    payload = {**dict(j.payload or {}), "uid": user.id}
    from .deps import create_job
    nj = create_job(db, j.type, payload, org_id=j.org_id, user_id=user.id)
    if nj.type == "gen_pipeline":
        nj.payload = {**nj.payload, "job_id": nj.id}
        db.commit()
    return {"ok": True, "new_job_id": nj.id}


@router.websocket("/ws")
async def job_ws(ws: WebSocket):
    await ws.accept()
    ticket = ws.query_params.get("ticket", "")
    uid = parse_scoped_token(ticket, "jobs") if ticket else None
    with SessionLocal() as s:
        user = s.get(User, uid) if uid else None
        if not user or user.status != "active":
            await ws.close(code=4401)
            return
    sub = subscribe_jobs()
    try:
        while True:
            jid = await sub[1].get()
            with SessionLocal() as s:
                j = s.get(Job, jid)
                current = s.get(User, uid)
                if not current or current.status != "active":
                    await ws.close(code=4403)
                    return
                if not j or not can_access_job(s, current, j):
                    continue
                await ws.send_text(json.dumps(_out(j), ensure_ascii=False))
    except WebSocketDisconnect:
        pass
    finally:
        unsubscribe_jobs(sub)
