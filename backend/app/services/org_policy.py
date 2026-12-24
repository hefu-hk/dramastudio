"""组织生成策略与试点权益；不承载余额、配额或本地计费。"""
from datetime import datetime, timezone

from fastapi import HTTPException

from ..models import Organization

TIERS = ("basic", "standard", "premium")
LOCAL_JOB_TYPES = {"compose", "gen_bgm"}


def allowed_tiers(org: Organization | None) -> list[str]:
    values = org.allowed_tiers if org and isinstance(org.allowed_tiers, list) else []
    values = [value for value in values if value in TIERS]
    return values or list(TIERS)


def require_trial_active(org: Organization | None) -> None:
    if not org:
        raise HTTPException(404, "组织不存在")
    if (org.plan in ("team", "enterprise") and org.trial_ends_at
            and org.trial_ends_at <= datetime.now(timezone.utc).replace(tzinfo=None)):
        raise HTTPException(403, "企业试点已到期，请联系平台管理员续期；已有内容与素材导出不受影响")


def require_tier(org: Organization | None, tier: str, job_type: str) -> None:
    if job_type in LOCAL_JOB_TYPES:
        return
    if tier not in allowed_tiers(org):
        raise HTTPException(403, f"组织策略不允许使用 {tier} 档位，请联系团队管理员调整")


def policy_out(org: Organization) -> dict:
    return {
        "allowed_tiers": allowed_tiers(org),
        "default_restricted": bool(org.default_restricted),
        "allow_external_review": bool(org.allow_external_review),
        "plan": org.plan,
        "trial_ends_at": org.trial_ends_at,
        "trial_notes": org.trial_notes or "",
    }
