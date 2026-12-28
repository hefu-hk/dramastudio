"""镜头审阅状态与批准素材版本。"""
from datetime import datetime, timezone

from ..models import Shot

REVIEW_STATUSES = {"unsubmitted", "pending", "changes", "approved"}


def current_visual_id(shot: Shot) -> int | None:
    """审阅以分镜画面为版本锚点；无独立画面的上传视频使用视频本身。"""
    return shot.image_asset_id or shot.video_asset_id


def review_stale(shot: Shot) -> bool:
    return shot.review_status == "approved" and shot.approved_asset_id != current_visual_id(shot)


def invalidate_shot_review(shot: Shot) -> None:
    shot.review_status = "unsubmitted"
    shot.approved_asset_id = None
    shot.review_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)


def set_shot_review(shot: Shot, status: str) -> None:
    if status not in REVIEW_STATUSES:
        raise ValueError("审阅状态无效")
    # 允许纯分镜文本（零媒体）审阅通过：approved_asset_id 记为 None。
    # 之后一旦生成画面，current_visual_id 变为非空，review_stale 自动为 True，须再审画面才可制作。
    shot.review_status = status
    shot.approved_asset_id = current_visual_id(shot) if status == "approved" else None
    shot.review_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
