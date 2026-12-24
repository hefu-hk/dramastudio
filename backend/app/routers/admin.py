"""平台管理后台（超管）：统计总览、用户/组织/项目/任务治理。
SaaS 运营视图；计费由主站钱包负责，本地只做治理与排查。"""
import os
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from ..config import DATA_DIR, load_config, private_connected
from ..models import (Announcement, Asset, AuditLog, Character, Episode, Job,
                      OrgMember, Organization, Project, ReviewLink, Shot, User)
from ..security import hash_password
from .deps import audit, get_db, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"],
                   dependencies=[Depends(require_admin)])


def _dir_size(path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for filename in files:
            try:
                total += os.path.getsize(os.path.join(root, filename))
            except OSError:
                pass
    return total


_storage_cache = {"at": 0.0, "bytes": 0}


def _storage_bytes() -> int:
    now = time.monotonic()
    if now - _storage_cache["at"] < 60:
        return _storage_cache["bytes"]
    _storage_cache.update(at=now, bytes=_dir_size(DATA_DIR / "assets"))
    return _storage_cache["bytes"]


def _page(page: int, page_size: int) -> tuple[int, int]:
    return max(1, page), min(100, max(1, page_size))


def _client_ip(request: Request) -> str:
    return request.client.host if request and request.client else ""


def _draft_duration(db: Session):
    if db.get_bind().dialect.name == "postgresql":
        return func.extract("epoch", Job.updated_at - Job.created_at)
    return (func.julianday(Job.updated_at) - func.julianday(Job.created_at)) * 86400


def _draft_median_seconds(db: Session, count: int) -> float:
    if not count:
        return 0
    duration = _draft_duration(db).label("seconds")
    query = (db.query(duration).filter(Job.type == "gen_pipeline", Job.status == "done",
             Job.result["workflow"].as_string() == "draft").order_by(duration)
             .offset((count - 1) // 2).limit(1 if count % 2 else 2))
    values = [max(0, float(row[0])) for row in query.all()]
    return round(sum(values) / len(values), 1)


def _localization_reused_assets(db: Session) -> int:
    if db.get_bind().dialect.name == "postgresql":
        statement = text("""
            SELECT COALESCE(SUM(CAST(trunc(CAST(reused.value #>> '{}' AS numeric)) AS INTEGER)), 0)
            FROM jobs CROSS JOIN LATERAL json_each(
                CASE WHEN json_typeof(result -> 'reused') = 'object'
                     THEN result -> 'reused' ELSE '{}'::json END
            ) AS reused
            WHERE jobs.type = 'gen_localization' AND jobs.status = 'done'
              AND json_typeof(reused.value) = 'number'
        """)
    else:
        statement = text("""
            SELECT COALESCE(SUM(CAST(reused.value AS INTEGER)), 0)
            FROM jobs JOIN json_each(jobs.result, '$.reused') AS reused
            WHERE jobs.type = 'gen_localization' AND jobs.status = 'done'
              AND json_valid(jobs.result) AND reused.type IN ('integer', 'real')
        """)
    return int(db.execute(statement).scalar() or 0)


def _product_metrics(db: Session) -> dict:
    """只聚合任务与状态元数据，不读取剧本、提示词、评论正文或用户创作内容。"""
    pipeline_count = (db.query(func.count(Job.id)).filter(
        Job.type == "gen_pipeline", Job.status == "done").scalar() or 0)
    draft_count = (db.query(func.count(Job.id)).filter(
        Job.type == "gen_pipeline", Job.status == "done",
        Job.result["workflow"].as_string() == "draft").scalar() or 0)
    review_counts = dict(db.query(Shot.review_status, func.count(Shot.id))
                         .group_by(Shot.review_status).all())
    localization_count = (db.query(func.count(Job.id)).filter(
        Job.type == "gen_localization", Job.status == "done").scalar() or 0)
    horizon = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30)
    active_creators = (db.query(Job.user_id).filter(Job.updated_at >= horizon,
                       Job.user_id.is_not(None)).distinct().count())
    multi_media = (db.query(Asset.shot_id).filter(Asset.shot_id.is_not(None),
                   Asset.kind.in_(("image", "video"))).group_by(Asset.shot_id)
                   .having(func.count(Asset.id) > 1).count())
    return {
        "draft_pipeline_count": draft_count,
        "draft_completion_rate": round(draft_count / pipeline_count, 3) if pipeline_count else 0,
        "draft_median_seconds": _draft_median_seconds(db, draft_count),
        "review_approved": review_counts.get("approved", 0),
        "review_pending": review_counts.get("pending", 0),
        "review_changes": review_counts.get("changes", 0),
        "review_unsubmitted": review_counts.get("unsubmitted", 0),
        "localized_versions": localization_count,
        "localized_reused_assets": _localization_reused_assets(db),
        "active_creators_30d": active_creators,
        "shots_with_multiple_media": multi_media,
        "review_links": db.query(ReviewLink).count(),
        "external_reviews": db.query(AuditLog).filter_by(action="shot.external_review").count(),
    }


@router.get("/stats")
def stats(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """平台总览：内容、队列与存储；磁盘遍历结果短期复用。"""
    jobs_by_status = dict(
        db.query(Job.status, func.count(Job.id)).group_by(Job.status).all())
    assets_by_kind = dict(
        db.query(Asset.kind, func.count(Asset.id)).group_by(Asset.kind).all())
    plans = dict(db.query(Organization.plan, func.count(Organization.id))
                 .group_by(Organization.plan).all())
    horizon = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    return {
        "users": db.query(User).count(),
        "users_disabled": db.query(User).filter(User.status != "active").count(),
        "orgs": db.query(Organization).count(),
        "orgs_by_plan": plans,
        "projects": db.query(Project).count(),
        "episodes": db.query(Episode).count(),
        "shots": db.query(Shot).count(),
        "characters": db.query(Character).count(),
        "assets_by_kind": assets_by_kind,
        "jobs_by_status": jobs_by_status,
        "jobs_pending": jobs_by_status.get("pending", 0),
        "jobs_running": jobs_by_status.get("running", 0),
        "jobs_failed_24h": db.query(Job).filter(
            Job.status == "failed", Job.updated_at >= horizon).count(),
        "storage_bytes": _storage_bytes(),
        "gateway_mode": load_config().get("mode", "mock"),
        "product_metrics": _product_metrics(db),
    }


@router.get("/users")
def list_users(q: str = "", status: str = "", role: str = "",
               page: int = 1, page_size: int = 20,
               user: User = Depends(require_admin), db: Session = Depends(get_db)):
    page, page_size = _page(page, page_size)
    query = db.query(User)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(User.username.like(like) | User.display_name.like(like) |
                             User.email.like(like))
    if status in ("active", "disabled", "deleted"):
        query = query.filter(User.status == status)
    if role in ("user", "admin"):
        query = query.filter(User.role == role)
    total = query.count()
    rows = (query.order_by(User.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    user_ids = [u.id for u in rows]
    counts = dict(db.query(OrgMember.user_id, func.count(OrgMember.id))
                  .filter(OrgMember.user_id.in_(user_ids or [0]))
                  .group_by(OrgMember.user_id).all())
    project_counts = dict(db.query(Project.owner_id, func.count(Project.id))
                          .filter(Project.owner_id.in_(user_ids or [0]))
                          .group_by(Project.owner_id).all())
    items = [{"id": u.id, "username": u.username,
              "display_name": u.display_name or u.username, "email": u.email,
              "role": u.role, "status": u.status, "org_count": counts.get(u.id, 0),
              "project_count": project_counts.get(u.id, 0),
              "oauth_bound": bool(u.hefu_user_id),
              "authorized_at": u.hefu_authorized_at or (u.created_at if u.hefu_user_id else None),
              "session_version": u.session_version,
              "created_at": u.created_at} for u in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


class UserPatch(BaseModel):
    status: str | None = None     # active | disabled | deleted（软注销）
    role: str | None = None       # user | admin


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, request: Request,
               user: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, uid)
    if not target:
        raise HTTPException(404, "用户不存在")
    if target.id == user.id:
        raise HTTPException(400, "不能停用、注销或降级自己")
    patch = body.model_dump(exclude_none=True)
    if "status" in patch and patch["status"] not in ("active", "disabled", "deleted"):
        raise HTTPException(400, "status 只能是 active、disabled 或 deleted")
    if "role" in patch and patch["role"] not in ("user", "admin"):
        raise HTTPException(400, "role 只能是 user 或 admin")
    for key, value in patch.items():
        setattr(target, key, value)
    if (patch.get("status") in ("disabled", "deleted") or "role" in patch):
        target.session_version += 1
    db.commit()
    audit(db, user, "admin.user_patch", target.username, str(patch), _client_ip(request))
    return {"ok": True, "id": uid, **patch}


class LocalUserIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field("", max_length=64)
    email: str = Field("", max_length=128)


class LocalPasswordIn(BaseModel):
    password: str = Field(min_length=10, max_length=128)


def _require_private_identity() -> None:
    if not private_connected():
        raise HTTPException(404, "本地受管账号仅在 private_connected 部署档案提供")


@router.post("/users/local")
def create_local_user(body: LocalUserIn, request: Request,
                      user: User = Depends(require_admin), db: Session = Depends(get_db)):
    _require_private_identity()
    username = body.username.strip()
    if not username or any(char.isspace() for char in username):
        raise HTTPException(400, "用户名不能为空或包含空白字符")
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(409, "用户名已存在")
    target = User(username=username, password_hash=hash_password(body.password),
                  display_name=body.display_name.strip(), email=body.email.strip(), role="user")
    db.add(target)
    db.flush()
    org = Organization(name=f"{target.display_name or username} 的团队")
    db.add(org)
    db.flush()
    db.add(OrgMember(org_id=org.id, user_id=target.id, role="owner"))
    db.commit()
    audit(db, user, "admin.local_user_create", username, "local_managed", _client_ip(request))
    return {"id": target.id, "username": target.username, "display_name": target.display_name,
            "email": target.email, "status": target.status, "identity_provider": "local_managed"}


@router.post("/users/{uid}/password")
def reset_local_password(uid: int, body: LocalPasswordIn, request: Request,
                         user: User = Depends(require_admin), db: Session = Depends(get_db)):
    _require_private_identity()
    target = db.get(User, uid)
    if not target or target.role != "user" or target.hefu_user_id:
        raise HTTPException(404, "本地受管普通账号不存在")
    target.password_hash = hash_password(body.password)
    target.session_version += 1
    db.commit()
    audit(db, user, "admin.local_password_reset", target.username,
          f"会话版本={target.session_version}", _client_ip(request))
    return {"ok": True, "session_version": target.session_version}


@router.post("/users/{uid}/revoke-sessions")
def revoke_user_sessions(uid: int, request: Request,
                         user: User = Depends(require_admin), db: Session = Depends(get_db)):
    _require_private_identity()
    target = db.get(User, uid)
    if not target:
        raise HTTPException(404, "用户不存在")
    target.session_version += 1
    db.commit()
    audit(db, user, "admin.sessions_revoke", target.username,
          f"会话版本={target.session_version}", _client_ip(request))
    return {"ok": True, "session_version": target.session_version}


@router.get("/orgs")
def list_orgs(q: str = "", status: str = "", page: int = 1, page_size: int = 20,
              user: User = Depends(require_admin), db: Session = Depends(get_db)):
    page, page_size = _page(page, page_size)
    query = db.query(Organization)
    if q.strip():
        query = query.filter(Organization.name.like(f"%{q.strip()}%"))
    if status in ("active", "suspended"):
        query = query.filter(Organization.status == status)
    total = query.count()
    rows = (query.order_by(Organization.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    org_ids = [o.id for o in rows]
    member_counts = dict(db.query(OrgMember.org_id, func.count(OrgMember.id))
                         .filter(OrgMember.org_id.in_(org_ids or [0]))
                         .group_by(OrgMember.org_id).all())
    project_counts = dict(db.query(Project.org_id, func.count(Project.id))
                          .filter(Project.org_id.in_(org_ids or [0]))
                          .group_by(Project.org_id).all())
    owner_rows = (db.query(OrgMember.org_id, User.username)
                  .join(User, User.id == OrgMember.user_id)
                  .filter(OrgMember.org_id.in_(org_ids or [0]), OrgMember.role == "owner")
                  .order_by(OrgMember.id).all())
    owners = {}
    for org_id, username in owner_rows:
        owners.setdefault(org_id, username)
    items = [{"id": o.id, "name": o.name, "status": o.status, "plan": o.plan,
              "trial_ends_at": o.trial_ends_at, "trial_notes": o.trial_notes or "",
              "owner": owners.get(o.id, ""), "member_count": member_counts.get(o.id, 0),
              "project_count": project_counts.get(o.id, 0),
              "created_at": o.created_at} for o in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


class OrgPatch(BaseModel):
    status: str | None = None     # active | suspended
    plan: str | None = None       # free | pro | team | enterprise（仅功能权益）
    trial_ends_at: datetime | None = None
    trial_notes: str | None = Field(None, max_length=500)


@router.patch("/orgs/{oid}")
def patch_org(oid: int, body: OrgPatch, request: Request,
              user: User = Depends(require_admin), db: Session = Depends(get_db)):
    org = db.get(Organization, oid)
    if not org:
        raise HTTPException(404, "组织不存在")
    patch = body.model_dump(exclude_unset=True)
    if "status" in patch and patch["status"] not in ("active", "suspended"):
        raise HTTPException(400, "status 只能是 active 或 suspended")
    if "plan" in patch and patch["plan"] not in ("free", "pro", "team", "enterprise"):
        raise HTTPException(400, "plan 只能是 free、pro、team 或 enterprise")
    if "trial_notes" in patch and patch["trial_notes"] is None:
        patch["trial_notes"] = ""
    if patch.get("trial_ends_at") is not None:
        value = patch["trial_ends_at"]
        patch["trial_ends_at"] = (value.astimezone(timezone.utc).replace(tzinfo=None)
                                  if value.tzinfo else value)
    for key, value in patch.items():
        setattr(org, key, value)
    db.commit()
    audit(db, user, "admin.org_patch", org.name, str(patch), _client_ip(request))
    return {"ok": True, "id": oid, **patch}


@router.delete("/orgs/{oid}")
def delete_org(oid: int, request: Request,
               user: User = Depends(require_admin), db: Session = Depends(get_db)):
    org = db.get(Organization, oid)
    if not org:
        raise HTTPException(404, "组织不存在")
    active = db.query(Job).filter(Job.org_id == oid,
                                  Job.status.in_(("pending", "running"))).first()
    if active:
        raise HTTPException(409, "组织仍有进行中任务，请等待结束或取消后再删除")
    owner = (db.query(OrgMember).filter_by(org_id=oid, role="owner")
             .order_by(OrgMember.id).first())
    if not owner:
        raise HTTPException(409, "组织缺少所有者，无法安全转移项目")
    name = org.name
    from ..models import ProjectMember
    project_ids = [row[0] for row in db.query(Project.id).filter(Project.org_id == oid).all()]
    if project_ids:
        db.query(Project).filter(Project.id.in_(project_ids)).update(
            {Project.org_id: None, Project.owner_id: owner.user_id}, synchronize_session=False)
        db.query(ProjectMember).filter(ProjectMember.project_id.in_(project_ids)).delete(
            synchronize_session=False)
    db.query(OrgMember).filter(OrgMember.org_id == oid).delete()
    db.delete(org)
    db.commit()
    audit(db, user, "admin.org_delete", name, "项目已集中转为团队所有者个人项目", _client_ip(request))
    return {"ok": True}


@router.get("/projects")
def list_projects(q: str = "", status: str = "", org_id: int | None = None,
                  page: int = 1, page_size: int = 20,
                  user: User = Depends(require_admin), db: Session = Depends(get_db)):
    page, page_size = _page(page, page_size)
    query = db.query(Project)
    if q.strip():
        query = query.filter(Project.title.like(f"%{q.strip()}%"))
    if status in ("active", "archived"):
        query = query.filter(Project.status == status)
    if org_id:
        query = query.filter(Project.org_id == org_id)
    total = query.count()
    rows = (query.order_by(Project.updated_at.desc(), Project.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    owners = {u.id: u.username for u in db.query(User).filter(
        User.id.in_([p.owner_id for p in rows] or [0])).all()}
    orgs = {o.id: o.name for o in db.query(Organization).filter(
        Organization.id.in_([p.org_id for p in rows if p.org_id] or [0])).all()}
    episode_counts = dict(db.query(Episode.project_id, func.count(Episode.id))
                          .filter(Episode.project_id.in_([p.id for p in rows] or [0]))
                          .group_by(Episode.project_id).all())
    items = []
    for project in rows:
        data = {key: getattr(project, key) for key in
                ("id", "owner_id", "org_id", "title", "genre", "style", "status",
                 "restricted", "created_at", "updated_at")}
        data.update(owner_username=owners.get(project.owner_id, ""),
                    org_name=orgs.get(project.org_id, ""),
                    episode_count=episode_counts.get(project.id, 0))
        items.append(data)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


class AdminProjectPatch(BaseModel):
    status: str


@router.patch("/projects/{pid}")
def patch_project(pid: int, body: AdminProjectPatch, request: Request,
                  user: User = Depends(require_admin), db: Session = Depends(get_db)):
    project = db.get(Project, pid)
    if not project:
        raise HTTPException(404, "项目不存在")
    if body.status not in ("active", "archived"):
        raise HTTPException(400, "status 只能是 active 或 archived")
    project.status = body.status
    db.commit()
    audit(db, user, "admin.project_patch", project.title, body.status, _client_ip(request),
          org_id=project.org_id)
    return {"ok": True, "id": pid, "status": body.status}


@router.delete("/projects/{pid}")
def delete_project(pid: int, request: Request,
                   user: User = Depends(require_admin), db: Session = Depends(get_db)):
    project = db.get(Project, pid)
    if not project:
        raise HTTPException(404, "项目不存在")
    from ..services import cleanup
    if cleanup.has_active_project_job(db, pid):
        raise HTTPException(409, "项目仍有进行中任务，请等待任务结束后再删除")
    title, org_id = project.title, project.org_id
    paths = cleanup.delete_project(db, project)
    db.commit()
    cleanup.remove_files(db, paths)
    audit(db, user, "admin.project_delete", title, "", _client_ip(request), org_id=org_id)
    return {"ok": True}


@router.get("/jobs")
def list_jobs(status: str = "", type_: str = "", type: str = "", q: str = "",
              page: int = 1, page_size: int = 20,
              user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """全平台任务监控；type 与历史 type_ 参数均兼容。"""
    page, page_size = _page(page, page_size)
    query = db.query(Job).outerjoin(User, User.id == Job.user_id)
    if status:
        query = query.filter(Job.status == status)
    job_type = type or type_
    if job_type:
        query = query.filter(Job.type == job_type)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(User.username.like(like) | User.display_name.like(like) |
                             Job.error.like(like))
    total = query.count()
    rows = (query.order_by(Job.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    users = {u.id: u.username for u in
             db.query(User).filter(User.id.in_([r.user_id for r in rows if r.user_id] or [0])).all()}
    items = []
    for job in rows:
        data = {key: getattr(job, key) for key in
                ("id", "type", "status", "error", "org_id", "user_id",
                 "created_at", "updated_at")}
        data["username"] = users.get(job.user_id, "")
        items.append(data)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("/jobs/{jid}/retry")
def retry_job(jid: int, request: Request,
              user: User = Depends(require_admin), db: Session = Depends(get_db)):
    job = db.get(Job, jid)
    if not job:
        raise HTTPException(404, "任务不存在")
    if job.status != "failed":
        raise HTTPException(400, "仅失败任务可重试")
    job.status = "superseded"
    new_job = Job(type=job.type, payload=dict(job.payload), org_id=job.org_id, user_id=job.user_id)
    db.add(new_job)
    db.commit()
    db.refresh(new_job)
    audit(db, user, "admin.job_retry", f"job {jid}", f"→ new job {new_job.id}",
          _client_ip(request))
    return {"ok": True, "new_job_id": new_job.id}


@router.post("/jobs/{jid}/cancel")
def cancel_job(jid: int, request: Request,
               user: User = Depends(require_admin), db: Session = Depends(get_db)):
    job = db.get(Job, jid)
    if not job:
        raise HTTPException(404, "任务不存在")
    if job.status != "pending":
        raise HTTPException(400, "仅排队中的任务可取消")
    job.status = "canceled"
    job.error = "管理员取消"
    db.commit()
    audit(db, user, "admin.job_cancel", f"job {jid}", job.type, _client_ip(request))
    return {"ok": True}


@router.get("/audit")
def list_audit(action: str = "", q: str = "", page: int = 1, page_size: int = 30,
               user: User = Depends(require_admin), db: Session = Depends(get_db)):
    page, page_size = _page(page, page_size)
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(AuditLog.username.like(like) | AuditLog.target.like(like) |
                             AuditLog.detail.like(like))
    total = query.count()
    rows = (query.order_by(AuditLog.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"items": [a.to_dict() for a in rows], "total": total,
            "page": page, "page_size": page_size}


class AnnIn(BaseModel):
    title: str = Field(min_length=1, max_length=128)
    content: str = ""
    level: str = "info"


class AnnPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=128)
    content: str | None = None
    level: str | None = None
    enabled: bool | None = None


@router.get("/announcements")
def list_announcements(q: str = "", enabled: str = "", page: int = 1, page_size: int = 20,
                       user: User = Depends(require_admin), db: Session = Depends(get_db)):
    page, page_size = _page(page, page_size)
    query = db.query(Announcement)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(Announcement.title.like(like) | Announcement.content.like(like))
    if enabled in ("true", "false"):
        query = query.filter(Announcement.enabled.is_(enabled == "true"))
    total = query.count()
    rows = (query.order_by(Announcement.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"items": [a.to_dict() for a in rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/announcements")
def create_announcement(body: AnnIn, request: Request,
                        user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if body.level not in ("info", "warn"):
        raise HTTPException(400, "level 只能是 info 或 warn")
    announcement = Announcement(title=body.title.strip(), content=body.content, level=body.level)
    db.add(announcement)
    db.commit()
    db.refresh(announcement)
    audit(db, user, "admin.announce", announcement.title, body.level, _client_ip(request))
    return announcement.to_dict()


@router.patch("/announcements/{aid}")
def patch_announcement(aid: int, body: AnnPatch, request: Request,
                       user: User = Depends(require_admin), db: Session = Depends(get_db)):
    announcement = db.get(Announcement, aid)
    if not announcement:
        raise HTTPException(404, "公告不存在")
    patch = body.model_dump(exclude_none=True)
    if "level" in patch and patch["level"] not in ("info", "warn"):
        raise HTTPException(400, "level 只能是 info 或 warn")
    if "title" in patch:
        patch["title"] = patch["title"].strip()
        if not patch["title"]:
            raise HTTPException(400, "公告标题不能为空")
    for key, value in patch.items():
        setattr(announcement, key, value)
    db.commit()
    audit(db, user, "admin.announcement_patch", announcement.title,
          str(sorted(patch)), _client_ip(request))
    return announcement.to_dict()


@router.delete("/announcements/{aid}")
def delete_announcement(aid: int, request: Request,
                        user: User = Depends(require_admin), db: Session = Depends(get_db)):
    announcement = db.get(Announcement, aid)
    if not announcement:
        raise HTTPException(404, "公告不存在")
    title = announcement.title
    db.delete(announcement)
    db.commit()
    audit(db, user, "admin.announcement_delete", title, "", _client_ip(request))
    return {"ok": True}
