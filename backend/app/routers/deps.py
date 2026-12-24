"""公共依赖：会话、鉴权、属主/组织校验、平台管理员与 Job 创建。"""
import os

from fastapi import Depends, Header, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import (Asset, Character, Episode, Job, OrgMember, Organization,
                      Project, Shot, User)
from ..security import hash_password, parse_session_token


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    from ..config import private_connected
    value = authorization.removeprefix("Bearer ").strip()
    parsed = parse_session_token(value) if value else None
    if not parsed:
        raise HTTPException(401, "未登录或登录已过期")
    uid, token_version = parsed
    user = db.get(User, uid)
    if not user:
        raise HTTPException(401, "用户不存在")
    if user.status != "active":
        raise HTTPException(403, "账号已被停用，请联系管理员")
    if ((private_connected() and token_version is None)
            or (token_version is not None and token_version != user.session_version)):
        raise HTTPException(401, "会话已撤销，请重新登录")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """平台超管（管理后台）依赖。"""
    if user.role != "admin":
        raise HTTPException(403, "需要平台管理员权限")
    return user


# ---------------- 组织 / 多租户 ----------------

def org_role(db: Session, user: User, org_id: int) -> str | None:
    m = db.query(OrgMember).filter_by(org_id=org_id, user_id=user.id).first()
    org = db.get(Organization, org_id) if m else None
    if not m or not org or org.status != "active" or (m.status or "active") != "active":
        return None
    return m.role


def require_org_role(db: Session, user: User, org_id: int,
                     roles: tuple = ("owner", "admin")) -> None:
    role = org_role(db, user, org_id)
    if role not in roles:
        raise HTTPException(403, "需要团队所有者或管理员权限")


def user_org_ids(db: Session, user: User) -> list[int]:
    rows = (db.query(OrgMember.org_id).join(Organization, Organization.id == OrgMember.org_id)
            .filter(OrgMember.user_id == user.id, OrgMember.status == "active",
                    Organization.status == "active").all())
    return [row[0] for row in rows]


def accessible_project_ids(db: Session, user: User) -> list[int]:
    org_ids = user_org_ids(db, user)
    from ..models import ProjectMember
    member_pids = {row[0] for row in db.query(ProjectMember.project_id)
                   .filter(ProjectMember.user_id == user.id).all()}
    query = db.query(Project.id).filter(
        ((Project.owner_id == user.id) & Project.org_id.is_(None))
        | Project.org_id.in_(org_ids or [0]))
    manager_org_ids = {row[0] for row in db.query(OrgMember.org_id).filter(
        OrgMember.user_id == user.id, OrgMember.org_id.in_(org_ids or [0]),
        OrgMember.status == "active", OrgMember.role.in_(("owner", "admin"))).all()}
    query = query.filter(~(
        Project.restricted.is_(True) & Project.org_id.is_not(None)
        & ~Project.org_id.in_(manager_org_ids or {0})
        & ~Project.id.in_(member_pids or {0}) & (Project.owner_id != user.id)))
    return [row[0] for row in query.all()]


def can_access_job(db: Session, user: User, job: Job) -> bool:
    payload = job.payload or {}
    project_id = payload.get("project_id")
    if not project_id and payload.get("episode_id"):
        episode = db.get(Episode, payload["episode_id"])
        project_id = episode.project_id if episode else None
    if not project_id and payload.get("shot_id"):
        shot = db.get(Shot, payload["shot_id"])
        episode = db.get(Episode, shot.episode_id) if shot else None
        project_id = episode.project_id if episode else None
    if not project_id and payload.get("character_id"):
        character = db.get(Character, payload["character_id"])
        project_id = character.project_id if character else None
    if project_id:
        project = db.get(Project, project_id)
        return bool(project and _project_accessible(db, user, project))
    if job.user_id and job.user_id == user.id:
        return True
    if job.type in ("gen_asset", "optimize_asset_prompt"):
        return False                       # 独立素材任务含个人内容，不向组织成员扩散
    return bool(job.org_id and org_role(db, user, job.org_id))


def _project_accessible(db: Session, user: User, p: Project) -> bool:
    if not p.org_id:
        return p.owner_id == user.id
    role = org_role(db, user, p.org_id)
    if not role:
        return False                    # 团队项目创建者也不能绕过冻结、移除或组织停用
    if p.owner_id == user.id or role in ("owner", "admin"):
        return True
    if not p.restricted:
        return True                     # 未开启限制：组织成员全可见并协作
    from ..models import ProjectMember
    return db.query(ProjectMember).filter_by(
        project_id=p.id, user_id=user.id).first() is not None


def own_project(db: Session, user: User, pid: int) -> Project:
    p = db.get(Project, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    if not _project_accessible(db, user, p):
        raise HTTPException(403, "无权访问该项目")
    return p


def can_manage_project(db: Session, user: User, p: Project) -> bool:
    """项目所有者或有效团队成员管理员；平台管理员使用独立治理接口。"""
    if not _project_accessible(db, user, p):
        return False
    if p.owner_id == user.id:
        return True
    return bool(p.org_id and org_role(db, user, p.org_id) in ("owner", "admin"))


def own_character(db: Session, user: User, cid: int) -> Character:
    c = db.get(Character, cid)
    if not c:
        raise HTTPException(404, "角色不存在")
    own_project(db, user, c.project_id)
    return c


def own_episode(db: Session, user: User, eid: int) -> Episode:
    e = db.get(Episode, eid)
    if not e:
        raise HTTPException(404, "剧集不存在")
    own_project(db, user, e.project_id)
    return e


def own_shot(db: Session, user: User, sid: int) -> Shot:
    s = db.get(Shot, sid)
    if not s:
        raise HTTPException(404, "镜头不存在")
    own_episode(db, user, s.episode_id)
    return s


def own_asset(db: Session, user: User, aid: int) -> Asset:
    a = db.get(Asset, aid)
    if not a:
        raise HTTPException(404, "素材不存在")
    if a.project_id:
        own_project(db, user, a.project_id)
    elif a.episode_id:
        own_episode(db, user, a.episode_id)
    elif a.user_id and a.user_id == user.id:
        return a
    else:
        raise HTTPException(403, "素材归属不明")
    return a


def standalone_asset(asset: Asset) -> bool:
    return asset.project_id is None and asset.episode_id is None and asset.shot_id is None


def create_job(db: Session, type_: str, payload: dict, org_id: int | None = None,
               user_id: int | None = None) -> Job:
    """创建任务；固定执行身份与提交时模式，避免排队期间切换模式改变计费通路。"""
    from ..config import deployment_profile, private_connected
    payload = dict(payload or {})
    payload["deployment_profile"] = deployment_profile()
    user = db.get(User, user_id) if user_id else None
    if user_id:
        if "uid" not in payload:
            payload["uid"] = user_id
        if user and user.hefu_token and not private_connected():
            from ..gateway import oauth_preferred_mode
            payload["mode"] = oauth_preferred_mode(user)
        elif private_connected():
            from ..config import load_config
            payload["mode"] = load_config().get("mode", "mock")
    if org_id:
        from ..services.org_policy import LOCAL_JOB_TYPES, require_tier
        org = db.get(Organization, org_id)
        tier = (payload.get("tier") or getattr(user, "preferred_tier", "") or "standard")
        require_tier(org, tier, type_)
        if type_ not in LOCAL_JOB_TYPES:
            payload["tier"] = tier
    job = Job(type=type_, payload=payload, org_id=org_id, user_id=user_id)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def resolve_org(db: Session, user: User, project: Project | None) -> int | None:
    """任务的组织归属：项目所属组织，否则用户首个组织（人人都有个人组织）。
    计费全部走主站钱包（授权登录用户的 ext 扣费），本地不再设配额。"""
    if project and project.org_id:
        return project.org_id
    ids = user_org_ids(db, user)
    return ids[0] if ids else None


def ensure_platform_admin() -> None:
    """启动时确保平台超管（默认全部显式，避免公开部署被抢注）：
    1) DRAMASTUDIO_ADMIN（逗号分隔用户名）——始终提升为 admin；
    2) DRAMASTUDIO_ADMIN_PASSWORD 设置时：为上述用户创建/重置本地口令（应急运维入口，
       OAuth/配置灾难时唯一登录路径；不设置则不创建本地账号）。每次启动同步 env 口令；
    3) DRAMASTUDIO_ADMIN_AUTO=1：无超管时提升最早用户（私有化便利开关）。"""
    names = [n.strip() for n in os.environ.get("DRAMASTUDIO_ADMIN", "").split(",") if n.strip()]
    password = os.environ.get("DRAMASTUDIO_ADMIN_PASSWORD", "")
    auto = os.environ.get("DRAMASTUDIO_ADMIN_AUTO", "") == "1"
    with SessionLocal() as s:
        for name in names:
            u = s.query(User).filter(User.username == name).first()
            if not u and password:
                u = User(username=name, password_hash=hash_password(password))
                s.add(u)
                s.flush()
                org = Organization(name=f"{name} 的团队")
                s.add(org)
                s.flush()
                s.add(OrgMember(org_id=org.id, user_id=u.id, role="owner"))
            if u and u.role != "admin":
                u.role = "admin"
            if u and password:
                u.password_hash = hash_password(password)
        if auto and not s.query(User).filter(User.role == "admin").first():
            first = s.query(User).order_by(User.id).first()
            if first:
                first.role = "admin"
        s.commit()


# ---------------- 操作审计（合规底线） ----------------

def audit(db: Session, user: User | None, action: str, target: str = "",
          detail: str = "", ip: str = "", org_id: int | None = None) -> None:
    """记录审计日志（失败不影响主流程）；带 org_id 时团队侧可见。"""
    from ..models import AuditLog
    try:
        db.add(AuditLog(user_id=user.id if user else None,
                        username=user.username if user else "-",
                        action=action, target=target[:128],
                        detail=detail[:2000], ip=ip[:64], org_id=org_id))
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
