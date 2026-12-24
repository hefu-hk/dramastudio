from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import Episode, Organization, OrgMember, Project, ProjectMember, User
from .deps import (audit, can_manage_project, create_job, get_current_user,
                   get_db, own_project, org_role, resolve_org, user_org_ids)

router = APIRouter(prefix="/api", tags=["projects"])


class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=128)
    genre: str = ""
    style: str = ""
    description: str = ""
    org_id: int | None = None       # 挂组织（团队共享）；缺省 = 我的第一个组织


class ProjectPatch(BaseModel):
    title: str | None = None
    genre: str | None = None
    style: str | None = None
    description: str | None = None
    glossary: list[dict] | None = None
    status: str | None = None      # active | archived
    org_id: int | None = None
    restricted: bool | None = None  # true=仅项目成员可见（团队内权限细分）


class ProjectMemberIO(BaseModel):
    user_id: int
    add: bool


class OutlineIn(BaseModel):
    outline: str = Field(min_length=1, max_length=50000)
    episode_count: int = Field(3, ge=1, le=20)
    genre: str = Field("", max_length=64)
    style_hint: str = Field("", max_length=500)
    structure: str = Field("", max_length=32)


@router.get("/projects")
def list_projects(q: str = "", status: str = "", page: int | None = None,
                  page_size: int = 20,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """项目列表；显式传 page 时返回分页结构，缺省保持原数组契约。"""
    from sqlalchemy import func
    from .deps import accessible_project_ids
    org_ids = user_org_ids(db, user)
    orgs = {o.id: o.name for o in
            db.query(Organization).filter(Organization.id.in_(org_ids)).all()}
    roles = {m.org_id: m.role for m in db.query(OrgMember).filter(
        OrgMember.user_id == user.id, OrgMember.org_id.in_(org_ids or [0]),
        OrgMember.status == "active").all()}
    query = db.query(Project).filter(Project.id.in_(accessible_project_ids(db, user) or [0]))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(Project.title.like(like) | Project.description.like(like))
    if status in ("active", "archived"):
        query = query.filter(Project.status == status)
    total = query.count()
    query = query.order_by(Project.updated_at.desc(), Project.id.desc())
    if page is not None:
        page = max(1, page)
        page_size = min(100, max(1, page_size))
        query = query.offset((page - 1) * page_size).limit(page_size)
    ps = query.all()
    counts = dict(db.query(Episode.project_id, func.count(Episode.id))
                  .filter(Episode.project_id.in_([p.id for p in ps] or [0]))
                  .group_by(Episode.project_id).all())
    out = []
    for p in ps:
        d = p.to_dict()
        d["episode_count"] = counts.get(p.id, 0)
        d["org_name"] = orgs.get(p.org_id) if p.org_id else None
        d["mine"] = p.owner_id == user.id
        d["can_manage"] = (p.owner_id == user.id
                           or roles.get(p.org_id) in ("owner", "admin"))
        d["restricted"] = bool(p.restricted)
        out.append(d)
    if page is not None:
        return {"items": out, "total": total, "page": page, "page_size": page_size}
    return out


@router.post("/projects")
def create_project(body: ProjectIn, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    org_id = body.org_id
    if org_id:
        if not org_role(db, user, org_id):
            raise HTTPException(403, "你不属于该组织")
    else:
        ids = user_org_ids(db, user)
        org_id = ids[0] if ids else None
    is_first = not db.query(Project.id).filter(Project.owner_id == user.id).first()
    values = {k: v for k, v in body.model_dump().items() if k != "org_id"}
    if org_id and values.get("restricted") is None:
        values["restricted"] = bool(db.get(Organization, org_id).default_restricted)
    p = Project(owner_id=user.id, org_id=org_id, **values)
    db.add(p)
    db.commit()
    db.refresh(p)
    audit(db, user, "project.create", p.title, "", "", org_id=org_id)
    result = p.to_dict()
    result["is_first"] = is_first
    return result


@router.get("/projects/{pid}")
def get_project(pid: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    return own_project(db, user, pid).to_dict()


@router.patch("/projects/{pid}")
def patch_project(pid: int, body: ProjectPatch,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = own_project(db, user, pid)
    patch = body.model_dump(exclude_none=True)
    if {"org_id", "restricted", "status"} & set(patch) and not can_manage_project(db, user, p):
        raise HTTPException(403, "需要项目所有者或组织管理员权限")
    if "glossary" in patch:
        glossary = patch["glossary"]
        if len(glossary) > 100:
            raise HTTPException(400, "系列术语最多 100 条")
        for item in glossary:
            if (not isinstance(item, dict)
                    or not str(item.get("source") or "").strip()
                    or not str(item.get("target") or "").strip()
                    or len(str(item["source"])) > 128 or len(str(item["target"])) > 128):
                raise HTTPException(400, "每条术语须包含不超过 128 字的 source 与 target")
    if "status" in patch and patch["status"] not in ("active", "archived"):
        raise HTTPException(400, "status 只能是 active 或 archived")
    if "org_id" in patch:
        new_org = patch.pop("org_id")
        if new_org and org_role(db, user, new_org) not in ("owner", "admin"):
            raise HTTPException(403, "只能转移到你管理的组织")
        if new_org != p.org_id:
            db.query(ProjectMember).filter_by(project_id=p.id).delete()
            p.owner_id = user.id       # 防止原所有者跨团队保留访问
            p.org_id = new_org
    for k, v in patch.items():
        setattr(p, k, v)
    db.commit()
    return p.to_dict()


@router.delete("/projects/{pid}")
def delete_project(pid: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    p = own_project(db, user, pid)
    if not can_manage_project(db, user, p):
        raise HTTPException(403, "只有项目所有者或组织管理员可以删除项目")
    from ..services import cleanup
    if cleanup.has_active_project_job(db, pid):
        raise HTTPException(409, "项目仍有进行中任务，请等待任务结束后再删除")
    paths = cleanup.delete_project(db, p)
    db.commit()
    cleanup.remove_files(db, paths)
    audit(db, user, "project.delete", p.title, "", "", org_id=p.org_id)
    return {"ok": True}


@router.get("/projects/{pid}/members")
def list_project_members(pid: int, user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """组织成员列表 + 是否项目白名单成员（管理入口用）。"""
    p = own_project(db, user, pid)
    if not p.org_id:
        return {"items": [], "restricted": False}
    can_manage = can_manage_project(db, user, p)
    members = (db.query(OrgMember, User).join(User, OrgMember.user_id == User.id)
               .filter(OrgMember.org_id == p.org_id,
                       OrgMember.status == "active").all())
    in_p = {pm.user_id for pm in db.query(ProjectMember)
            .filter_by(project_id=pid).all()}
    return {"restricted": bool(p.restricted), "can_manage": can_manage,
            "items": [{"user_id": u.id, "username": u.username,
                       "display_name": u.display_name or u.username,
                       "role": m.role, "in_project": u.id in in_p,
                       "is_owner": p.owner_id == u.id} for m, u in members]}


@router.post("/projects/{pid}/members")
def toggle_project_member(pid: int, body: ProjectMemberIO,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """授予/移除项目白名单成员（项目所有者或组织 owner/admin）。"""
    p = own_project(db, user, pid)
    if not can_manage_project(db, user, p):
        raise HTTPException(403, "需要项目所有者或组织管理员权限")
    if body.user_id == p.owner_id:
        raise HTTPException(400, "项目所有者始终可见，无需添加")
    target = db.get(User, body.user_id)
    if not target or not org_role(db, target, p.org_id):
        raise HTTPException(404, "对方不是本团队成员")
    pm = db.query(ProjectMember).filter_by(project_id=pid, user_id=body.user_id).first()
    if body.add and not pm:
        db.add(ProjectMember(project_id=pid, user_id=body.user_id))
        audit(db, user, "project.member_add", p.title, target.username,
              org_id=p.org_id)
    elif not body.add and pm:
        db.delete(pm)
        audit(db, user, "project.member_remove", p.title, target.username,
              org_id=p.org_id)
    db.commit()
    return {"ok": True, "in_project": body.add}


@router.post("/projects/{pid}/outline/generate")
def generate_outline(pid: int, body: OutlineIn,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """大纲 → 批量分集：一次创建 episode_count 个剧集并逐集生成 AI 剧本。"""
    from ..services.script_gen import STRUCTURES
    if body.structure and body.structure not in STRUCTURES:
        raise HTTPException(400, "structure 只能是：" + " / ".join(k for k in STRUCTURES if k))
    p = own_project(db, user, pid)
    org = resolve_org(db, user, p)
    job = create_job(db, "gen_outline_scripts",
                     {"project_id": pid, "outline": body.outline,
                      "episode_count": body.episode_count, "genre": body.genre,
                      "style_hint": body.style_hint, "structure": body.structure},
                     org_id=org, user_id=user.id)
    return {"job_id": job.id}
