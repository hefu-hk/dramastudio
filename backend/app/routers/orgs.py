"""组织（团队）管理：多租户成员与角色。项目挂组织即团队共享。"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import AuditLog, OrgMember, Organization, Project, User
from .deps import (audit, get_current_user, get_db, org_role, require_org_role,
                   user_org_ids)

router = APIRouter(prefix="/api/orgs", tags=["orgs"])

_ROLES = ("owner", "admin", "member")


class OrgIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class MemberIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    role: str = "member"


class MemberPatch(BaseModel):
    role: str | None = None
    status: str | None = None      # active | disabled（冻结/恢复，不影响席位）


class OrgPolicyIn(BaseModel):
    allowed_tiers: list[str]
    default_restricted: bool = False
    allow_external_review: bool = True


class InvitePatch(BaseModel):
    enabled: bool | None = None
    expires_at: str | None = None


def _org_out(db: Session, o: Organization, user: User) -> dict:
    d = o.to_dict()
    d["my_role"] = org_role(db, user, o.id)
    d["member_count"] = db.query(OrgMember).filter_by(org_id=o.id).count()
    d["project_count"] = db.query(Project).filter(Project.org_id == o.id).count()
    return d


@router.get("")
def list_orgs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """我的组织列表（含个人组织与被邀请加入的团队），批量统计成员与项目。"""
    from sqlalchemy import func
    memberships = (db.query(OrgMember).filter_by(user_id=user.id)
                   .order_by(OrgMember.id).all())
    org_ids = [m.org_id for m in memberships]
    orgs = {o.id: o for o in db.query(Organization).filter(Organization.id.in_(org_ids or [0])).all()}
    member_counts = dict(db.query(OrgMember.org_id, func.count(OrgMember.id))
                         .filter(OrgMember.org_id.in_(org_ids or [0]))
                         .group_by(OrgMember.org_id).all())
    project_counts = dict(db.query(Project.org_id, func.count(Project.id))
                          .filter(Project.org_id.in_(org_ids or [0]))
                          .group_by(Project.org_id).all())
    out = []
    for membership in memberships:
        org = orgs.get(membership.org_id)
        if not org:
            continue
        data = org.to_dict()
        active = org.status == "active" and (membership.status or "active") == "active"
        data["my_role"] = membership.role if active else None
        data["member_count"] = member_counts.get(org.id, 0)
        data["project_count"] = project_counts.get(org.id, 0)
        out.append(data)
    return out


@router.post("")
def create_org(body: OrgIn, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    org = Organization(name=body.name)
    db.add(org)
    db.flush()
    db.add(OrgMember(org_id=org.id, user_id=user.id, role="owner"))
    db.commit()
    db.refresh(org)
    return _org_out(db, org, user)


@router.patch("/{oid}")
def rename_org(oid: int, body: OrgIn, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """团队改名仅所有者；修改立即同步项目归属展示并写团队审计。"""
    if org_role(db, user, oid) != "owner":
        raise HTTPException(403, "只有团队所有者可以修改团队名称")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "团队名称不能为空")
    org = db.get(Organization, oid)
    if not org:
        raise HTTPException(404, "组织不存在")
    org.name = name
    db.commit()
    audit(db, user, "org.rename", name, "", org_id=oid)
    return _org_out(db, org, user)


@router.get("/{oid}/members")
def list_members(oid: int, q: str = "", page: int | None = None, page_size: int = 20,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    role = org_role(db, user, oid)
    if not role:
        raise HTTPException(404, "组织不存在或你不是成员")
    can_manage = role in ("owner", "admin")
    query = (db.query(OrgMember, User).join(User, OrgMember.user_id == User.id)
             .filter(OrgMember.org_id == oid))
    if q.strip():
        like = f"%{q.strip()}%"
        condition = User.username.like(like) | User.display_name.like(like)
        if can_manage:
            condition = condition | User.email.like(like)
        query = query.filter(condition)
    total = query.count()
    query = query.order_by(OrgMember.id)
    if page is not None:
        page = max(1, page)
        page_size = min(100, max(1, page_size))
        query = query.offset((page - 1) * page_size).limit(page_size)
    items = [{"user_id": u.id, "username": u.username,
              "display_name": u.display_name or u.username,
              "email": u.email if can_manage or u.id == user.id else "",
              "role": m.role, "status": m.status or "active", "account_status": u.status,
              "joined_at": m.created_at} for m, u in query.all()]
    if page is not None:
        return {"items": items, "total": total, "page": page, "page_size": page_size}
    return items


@router.post("/{oid}/members")
def add_member(oid: int, body: MemberIn,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """按用户名添加成员（邀请制：演示阶段不做邮件邀请，直接用户名拉人）。"""
    require_org_role(db, user, oid)
    if body.role not in ("admin", "member"):
        raise HTTPException(400, "新成员角色只能是 admin 或 member")
    if body.role == "admin" and org_role(db, user, oid) != "owner":
        raise HTTPException(403, "只有团队所有者可以任命管理员")
    target = db.query(User).filter(User.username == body.username).first()
    if not target:
        raise HTTPException(404, "用户名不存在（对方需先用合富宝账号登录过本站）")
    if target.status != "active":
        raise HTTPException(400, "该账号已被停用，无法加入")
    existing = db.query(OrgMember).filter_by(org_id=oid, user_id=target.id).first()
    if existing:
        raise HTTPException(409, "该用户已是组织成员；冻结成员请先恢复，不要重复添加")
    db.add(OrgMember(org_id=oid, user_id=target.id, role=body.role))
    db.commit()
    audit(db, user, "org.member_add", target.username, body.role, org_id=oid)
    return {"ok": True, "user_id": target.id, "username": target.username,
            "role": body.role}


def _org_owner(db: Session, oid: int) -> OrgMember | None:
    return (db.query(OrgMember).filter_by(org_id=oid, role="owner")
            .order_by(OrgMember.id).first())


def _reassign_member_projects(db: Session, oid: int, uid: int, owner_id: int) -> None:
    """离团只撤销团队访问；团队项目归团队并转交所有者，个人项目不动。"""
    from ..models import ProjectMember
    project_ids = [row[0] for row in db.query(Project.id).filter(
        Project.org_id == oid, Project.owner_id == uid).all()]
    if project_ids:
        db.query(Project).filter(Project.id.in_(project_ids)).update(
            {Project.owner_id: owner_id}, synchronize_session=False)
    db.query(ProjectMember).filter(
        ProjectMember.user_id == uid,
        ProjectMember.project_id.in_(db.query(Project.id).filter(Project.org_id == oid))
    ).delete(synchronize_session=False)


def _detach_org_projects(db: Session, oid: int, owner_id: int) -> None:
    """删除团队时把全部项目集中转交原所有者，不散落给各创建者。"""
    from ..models import ProjectMember
    project_ids = [row[0] for row in db.query(Project.id).filter(Project.org_id == oid).all()]
    if project_ids:
        db.query(Project).filter(Project.id.in_(project_ids)).update(
            {Project.org_id: None, Project.owner_id: owner_id}, synchronize_session=False)
        db.query(ProjectMember).filter(ProjectMember.project_id.in_(project_ids)).delete(
            synchronize_session=False)


@router.patch("/{oid}/members/{uid}")
def patch_member(oid: int, uid: int, body: MemberPatch,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    actor_role = org_role(db, user, oid)
    require_org_role(db, user, oid)
    m = db.query(OrgMember).filter_by(org_id=oid, user_id=uid).first()
    if not m:
        raise HTTPException(404, "成员不存在")
    if m.role == "owner":
        raise HTTPException(400, "所有者角色请通过所有权转让变更")
    if uid == user.id:
        raise HTTPException(400, "不能在此修改自己的成员状态；离开团队请使用退团操作")
    if (m.role == "admin" or body.role == "admin") and actor_role != "owner":
        raise HTTPException(403, "只有团队所有者可以管理管理员")
    out = {"user_id": uid}
    if body.role is not None:
        if body.role not in ("admin", "member"):
            raise HTTPException(400, "角色只能是 admin 或 member")
        m.role = body.role
        out["role"] = m.role
        audit(db, user, "org.member_role", f"uid {uid}", body.role, org_id=oid)
    if body.status is not None:
        if body.status not in ("active", "disabled"):
            raise HTTPException(400, "status 只能是 active 或 disabled")
        m.status = body.status
        out["status"] = m.status
        audit(db, user, "org.member_status", f"uid {uid}", body.status, org_id=oid)
    db.commit()
    return {"ok": True, **out}


@router.delete("/{oid}/members/{uid}")
def remove_member(oid: int, uid: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    actor_role = org_role(db, user, oid)
    require_org_role(db, user, oid)
    m = db.query(OrgMember).filter_by(org_id=oid, user_id=uid).first()
    if not m:
        raise HTTPException(404, "成员不存在")
    if m.role == "owner":
        raise HTTPException(400, "不能移除组织所有者")
    if uid == user.id:
        raise HTTPException(400, "离开当前团队请使用退团操作")
    if m.role == "admin" and actor_role != "owner":
        raise HTTPException(403, "只有团队所有者可以移除管理员")
    owner = _org_owner(db, oid)
    if not owner:
        raise HTTPException(409, "团队缺少所有者，无法安全移除成员")
    _reassign_member_projects(db, oid, uid, owner.user_id)
    db.delete(m)
    db.commit()
    audit(db, user, "org.member_remove", f"uid {uid}", "团队项目已转交团队所有者", org_id=oid)
    return {"ok": True}


@router.post("/{oid}/leave")
def leave_org(oid: int, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    membership = db.query(OrgMember).filter_by(org_id=oid, user_id=user.id).first()
    if not membership or not org_role(db, user, oid):
        raise HTTPException(404, "组织不存在或你不是有效成员")
    if membership.role == "owner":
        raise HTTPException(400, "所有者请先转让所有权，或删除团队")
    owner = _org_owner(db, oid)
    if not owner:
        raise HTTPException(409, "团队缺少所有者，暂时无法退出")
    _reassign_member_projects(db, oid, user.id, owner.user_id)
    db.delete(membership)
    db.commit()
    audit(db, user, "org.member_leave", str(oid), "团队项目已转交团队所有者", org_id=oid)
    return {"ok": True}


@router.post("/{oid}/transfer")
def transfer_org(oid: int, body: dict, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    current = db.query(OrgMember).filter_by(org_id=oid, user_id=user.id).first()
    if not current or org_role(db, user, oid) != "owner":
        raise HTTPException(403, "只有团队所有者可以转让所有权")
    try:
        target_id = int(body.get("user_id"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "请选择新的团队所有者") from exc
    if target_id == user.id:
        raise HTTPException(400, "你已经是团队所有者，请选择其他成员")
    target = db.query(OrgMember).filter_by(org_id=oid, user_id=target_id).first()
    target_user = db.get(User, target_id) if target else None
    if not target or not target_user:
        raise HTTPException(404, "新所有者必须是团队成员")
    if target_user.status != "active" or (target.status or "active") != "active":
        raise HTTPException(400, "新所有者账号或成员状态不可用")
    current.role = "admin"
    target.role = "owner"
    db.commit()
    audit(db, user, "org.owner_transfer", target_user.username, str(oid), org_id=oid)
    return {"ok": True, "owner_id": target_id}


@router.delete("/{oid}")
def delete_org(oid: int, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    if org_role(db, user, oid) != "owner":
        raise HTTPException(403, "只有组织所有者可以删除组织")
    from ..models import Job
    active = db.query(Job).filter(Job.org_id == oid,
                                  Job.status.in_(("pending", "running"))).first()
    if active:
        raise HTTPException(409, "组织仍有进行中任务，请等待结束或取消后再删除")
    _detach_org_projects(db, oid, user.id)
    db.query(OrgMember).filter(OrgMember.org_id == oid).delete()
    org = db.get(Organization, oid)
    if org:
        db.delete(org)
    db.commit()
    audit(db, user, "org.delete", str(oid), "团队项目已转为所有者个人项目")
    return {"ok": True}


_CATEGORY_BY_TYPE = {
    "gen_image": "image", "gen_character_image": "image",
    "gen_video": "video", "gen_asset": "video",
    "gen_tts": "tts", "compose": "compose", "gen_bgm": "compose",
}


def _job_category(type_: str) -> str:
    return _CATEGORY_BY_TYPE.get(type_, "text")


def _usage_range(days: int, date_from: str, date_to: str):
    from datetime import datetime, timedelta, timezone
    today = datetime.now(timezone.utc).date()
    try:
        end_date = (datetime.strptime(date_to, "%Y-%m-%d").date() if date_to else today)
        start_date = (datetime.strptime(date_from, "%Y-%m-%d").date() if date_from
                      else end_date - timedelta(days=days - 1))
    except ValueError as exc:
        raise HTTPException(400, "日期格式须为 YYYY-MM-DD，时区固定 UTC") from exc
    if not date_from and days not in (7, 30, 90):
        raise HTTPException(400, "days 仅支持 7/30/90，或使用明确日期范围")
    if start_date > end_date or (end_date - start_date).days > 366:
        raise HTTPException(400, "日期范围无效或超过 366 天")
    start = datetime.combine(start_date, datetime.min.time())
    end = datetime.combine(end_date + timedelta(days=1), datetime.min.time())
    return start, end


def _usage_data(db: Session, user: User, oid: int, days: int, date_from: str,
                date_to: str, type_: str, category: str, status: str,
                member_id: int | None, page: int, page_size: int) -> dict:
    from datetime import timedelta
    from sqlalchemy import func
    from ..models import Job
    from ..services.org_policy import require_trial_active
    require_org_role(db, user, oid)
    require_trial_active(db.get(Organization, oid))
    if status and status not in ("pending", "running", "done", "failed", "canceled", "superseded"):
        raise HTTPException(400, "任务状态无效")
    if category and category not in ("text", "image", "video", "tts", "compose"):
        raise HTTPException(400, "任务分类无效")
    start, end = _usage_range(days, date_from, date_to)
    filters = [Job.org_id == oid, Job.created_at >= start, Job.created_at < end]
    if member_id is not None:
        filters.append(Job.user_id == member_id)
    if type_:
        filters.append(Job.type == type_)
    if category:
        types = [name for name in _CATEGORY_BY_TYPE if _job_category(name) == category]
        if category == "text":
            types = [name for name in {row[0] for row in db.query(Job.type).distinct().all()}
                     if _job_category(name) == "text"]
        filters.append(Job.type.in_(types))
    if status:
        filters.append(Job.status == status)
    grouped = (db.query(Job.user_id, Job.type, Job.status, func.count(Job.id))
               .filter(*filters).group_by(Job.user_id, Job.type, Job.status).all())
    members = (db.query(OrgMember, User).join(User, OrgMember.user_id == User.id)
               .filter(OrgMember.org_id == oid).order_by(OrgMember.id).all())
    stats = {}
    for uid, job_type, job_status, count in grouped:
        item = stats.setdefault(uid, {"pending": 0, "running": 0, "success": 0,
                                     "failed": 0, "text": 0, "image": 0, "video": 0,
                                     "tts": 0, "compose": 0, "total": 0})
        normalized = "success" if job_status == "done" else job_status
        if normalized in item:
            item[normalized] += count
        item[_job_category(job_type)] += count
        if _job_category(job_type) != "compose":
            item["total"] += count
    items = []
    for membership, member in members:
        values = stats.get(member.id, {})
        items.append({"user_id": member.id, "username": member.username,
                      "role": membership.role, "status": membership.status or "active",
                      "media": values.get("image", 0) + values.get("video", 0) + values.get("tts", 0),
                      "chat": values.get("text", 0),
                      **{key: values.get(key, 0) for key in
                         ("pending", "running", "success", "failed", "text", "image",
                          "video", "tts", "compose", "total")}})
    total = sum((row[3] for row in grouped), 0)
    query = db.query(Job, User.username).outerjoin(User, Job.user_id == User.id).filter(*filters)
    jobs = (query.order_by(Job.id.desc()).offset((max(1, page) - 1) * page_size)
            .limit(page_size).all())
    categories = {name: 0 for name in ("text", "image", "video", "tts", "compose")}
    summary = {"pending": 0, "running": 0, "success": 0, "failed": 0,
               "canceled": 0, "superseded": 0}
    for _uid, job_type, job_status, count in grouped:
        categories[_job_category(job_type)] += count
        summary["success" if job_status == "done" else job_status] += count
    return {
        "items": items, "split": {"media": sum(item["media"] for item in items),
                                    "chat": sum(item["chat"] for item in items)},
        "jobs": [{"id": job.id, "type": job.type, "category": _job_category(job.type),
                  "status": job.status, "user_id": job.user_id, "username": username or "已注销用户",
                  "created_at": job.created_at} for job, username in jobs],
        "total": total, "page": max(1, page), "page_size": page_size,
        "summary": summary, "categories": categories,
        "range": {"from": start.date().isoformat(), "to": (end.date() - timedelta(days=1)).isoformat(),
                  "timezone": "UTC"},
        "notice": "任务量，非扣费金额；本地合成不计模型调用，真实费用请查主站账户",
    }


@router.get("/{oid}/usage")
def member_usage(oid: int, days: int = 30, date_from: str = Query("", alias="from"),
                 date_to: str = Query("", alias="to"), type_: str = "", category: str = "",
                 status: str = "", member_id: int | None = None, page: int = 1,
                 page_size: int = 30, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    page_size = min(100, max(1, page_size))
    return _usage_data(db, user, oid, days, date_from, date_to, type_, category,
                       status, member_id, page, page_size)


def _csv_value(value):
    text = str(value if value is not None else "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


@router.get("/{oid}/usage.csv")
def member_usage_csv(oid: int, days: int = 30, date_from: str = Query("", alias="from"),
                     date_to: str = Query("", alias="to"), type_: str = "", category: str = "",
                     status: str = "", member_id: int | None = None,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    import csv
    import io
    data = _usage_data(db, user, oid, days, date_from, date_to, type_, category,
                       status, member_id, 1, 1)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(["用户名", "角色", "状态", "排队", "运行", "成功", "失败", "文本",
                     "图片", "视频", "配音", "本地合成", "模型任务合计"])
    for item in data["items"]:
        writer.writerow([_csv_value(item[key]) for key in
                         ("username", "role", "status", "pending", "running", "success",
                          "failed", "text", "image", "video", "tts", "compose", "total")])
    filename = f"org{oid}_usage_{data['range']['from']}_{data['range']['to']}_utc.csv"
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


def _audit_filters(oid: int, days: int, date_from: str, date_to: str,
                   actor: str, action: str, target: str):
    start, end = _usage_range(days, date_from, date_to)
    filters = [AuditLog.org_id == oid, AuditLog.created_at >= start, AuditLog.created_at < end]
    if actor:
        if actor.isdigit():
            filters.append(AuditLog.user_id == int(actor))
        else:
            filters.append(AuditLog.username == actor)
    if action:
        filters.append(AuditLog.action == action)
    if target:
        filters.append(AuditLog.target.like(f"%{target}%"))
    return filters


@router.get("/{oid}/audit")
def org_audit(oid: int, days: int = 30, date_from: str = Query("", alias="from"),
              date_to: str = Query("", alias="to"), actor: str = "", action: str = "",
              target: str = "", page: int = 1, page_size: int = 30,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from ..services.org_policy import require_trial_active
    require_org_role(db, user, oid, roles=("owner", "admin"))
    require_trial_active(db.get(Organization, oid))
    filters = _audit_filters(oid, days, date_from, date_to, actor, action, target)
    page_size = min(100, max(1, page_size))
    total = db.query(AuditLog).filter(*filters).count()
    rows = (db.query(AuditLog).filter(*filters).order_by(AuditLog.id.desc())
            .offset((max(1, page) - 1) * page_size).limit(page_size).all())
    return {"items": [row.to_dict() for row in rows], "total": total,
            "page": max(1, page), "page_size": page_size, "timezone": "UTC"}


@router.get("/{oid}/audit.csv")
def org_audit_csv(oid: int, days: int = 30, date_from: str = Query("", alias="from"),
                  date_to: str = Query("", alias="to"), actor: str = "", action: str = "",
                  target: str = "", user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    import csv
    import io
    from ..services.org_policy import require_trial_active
    require_org_role(db, user, oid, roles=("owner", "admin"))
    require_trial_active(db.get(Organization, oid))
    filters = _audit_filters(oid, days, date_from, date_to, actor, action, target)
    rows = (db.query(AuditLog).filter(*filters).order_by(AuditLog.id.desc()).limit(10000).all())
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(["时间(UTC)", "操作者", "动作", "对象", "详情", "IP"])
    for row in rows:
        writer.writerow([_csv_value(value) for value in
                         (row.created_at.isoformat() + "Z", row.username, row.action,
                          row.target, row.detail, row.ip)])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=org{oid}_audit_utc.csv",
                             "X-Export-Truncated": str(len(rows) == 10000).lower()})


@router.get("/{oid}/policy")
def get_org_policy(oid: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    from ..services.org_policy import policy_out, require_trial_active
    require_org_role(db, user, oid, roles=("owner", "admin"))
    org = db.get(Organization, oid)
    require_trial_active(org)
    return {**policy_out(org), "billing_note": "每位成员由自己的授权账户结算；这里仅配置功能权益，不产生余额或支付记录"}


@router.put("/{oid}/policy")
def put_org_policy(oid: int, body: OrgPolicyIn, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    from ..services.org_policy import TIERS, policy_out, require_trial_active
    require_org_role(db, user, oid, roles=("owner", "admin"))
    org = db.get(Organization, oid)
    require_trial_active(org)
    tiers = list(dict.fromkeys(body.allowed_tiers))
    if not tiers or any(tier not in TIERS for tier in tiers):
        raise HTTPException(400, "至少选择一个 basic/standard/premium 档位")
    org.allowed_tiers = tiers
    org.default_restricted = body.default_restricted
    org.allow_external_review = body.allow_external_review
    db.commit()
    audit(db, user, "org.policy_update", org.name,
          f"档位={','.join(tiers)}；默认受限={body.default_restricted}；外部审阅={body.allow_external_review}",
          org_id=oid)
    return policy_out(org)


@router.get("/{oid}/invite")
def get_invite(oid: int, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """获取/生成团队邀请码（owner/admin）。"""
    require_org_role(db, user, oid, roles=("owner", "admin"))
    import secrets
    org = db.get(Organization, oid)
    if not org:
        raise HTTPException(404, "组织不存在")
    if not org.invite_code:
        org.invite_code = secrets.token_urlsafe(6)[:8].upper().replace("-", "A").replace("_", "B")
        db.commit()
    return {"code": org.invite_code, "enabled": bool(org.invite_enabled),
            "expires_at": org.invite_expires_at,
            "link": f"/#/login?invite={org.invite_code}"}


@router.post("/{oid}/invite/regenerate")
def regenerate_invite(oid: int, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """重置邀请码（旧码失效）。"""
    require_org_role(db, user, oid, roles=("owner", "admin"))
    import secrets
    org = db.get(Organization, oid)
    if not org:
        raise HTTPException(404, "组织不存在")
    org.invite_code = secrets.token_urlsafe(6)[:8].upper().replace("-", "A").replace("_", "B")
    db.commit()
    audit(db, user, "org.invite_regenerate", org.name, "旧邀请码已失效", org_id=oid)
    return {"code": org.invite_code}


@router.patch("/{oid}/invite")
def patch_invite(oid: int, body: InvitePatch, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    from datetime import datetime, timezone
    require_org_role(db, user, oid, roles=("owner", "admin"))
    org = db.get(Organization, oid)
    if not org:
        raise HTTPException(404, "组织不存在")
    changes = body.model_dump(exclude_unset=True)
    if "enabled" in changes:
        org.invite_enabled = bool(changes["enabled"])
    if "expires_at" in changes:
        value = changes["expires_at"]
        if not value:
            org.invite_expires_at = None
        else:
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                org.invite_expires_at = (parsed.astimezone(timezone.utc).replace(tzinfo=None)
                                         if parsed.tzinfo else parsed)
            except ValueError as exc:
                raise HTTPException(400, "邀请有效期须为 ISO 日期时间") from exc
    db.commit()
    audit(db, user, "org.invite_policy", org.name,
          f"启用={bool(org.invite_enabled)}；有效期={org.invite_expires_at or '不限'}", org_id=oid)
    return {"ok": True, "enabled": bool(org.invite_enabled), "expires_at": org.invite_expires_at}


