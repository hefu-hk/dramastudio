"""ORM 模型。"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class _Mixin:
    def to_dict(self) -> dict:
        out = {}
        for c in self.__table__.columns:
            v = getattr(self, c.name)
            out[c.name] = v.isoformat() + "Z" if isinstance(v, datetime) else v
        return out


class User(_Mixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16), default="user")     # user | admin（平台超管）
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | disabled
    session_version: Mapped[int] = mapped_column(Integer, default=0)  # 重置口令/撤销会话时递增
    # 合富宝 OAuth 绑定（docs/09）：hefu_user_id 唯一；hefu_token 存 access/refresh/expires
    hefu_user_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    hefu_token: Mapped[dict] = mapped_column(JSON, default=dict)
    # 用户自己的合富宝 API Key：媒体生成（图/视频）走主站 API 计到其钱包（docs/09）
    hefu_api_key: Mapped[str] = mapped_column(String(128), default="")
    preferred_tier: Mapped[str] = mapped_column(String(16), default="standard")  # basic|standard|premium
    preferred_mode: Mapped[str] = mapped_column(String(8), default="live")       # live=真实生成 | mock=本地演示
    # 用户资料：SaaS 走合富宝 OAuth；private_connected 可由管理员创建 local_managed 口令账号
    display_name: Mapped[str] = mapped_column(String(64), default="")
    email: Mapped[str] = mapped_column(String(128), default="")
    hefu_authorized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Organization(_Mixin, Base):
    """多租户组织（团队）：SaaS 套餐与成员角色的载体；私有化部署同样是隔离单元。"""
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    plan: Mapped[str] = mapped_column(String(16), default="free")     # free | pro | team | enterprise（仅功能权益）
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | suspended
    invite_code: Mapped[str] = mapped_column(String(16), default="")   # 团队邀请码（空=未启用）
    invite_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    invite_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    allowed_tiers: Mapped[list] = mapped_column(JSON, default=list)
    default_restricted: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_external_review: Mapped[bool] = mapped_column(Boolean, default=True)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trial_notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class OrgMember(_Mixin, Base):
    """组织成员：owner（所有者）/ admin（管理员）/ member（成员）；disabled=临时冻结。"""
    __tablename__ = "org_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(16), default="member")
    status: Mapped[str] = mapped_column(String(8), default="active")   # active | disabled
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Project(_Mixin, Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    org_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id"),
                                               nullable=True, index=True)   # 挂组织即团队共享
    title: Mapped[str] = mapped_column(String(128))
    genre: Mapped[str] = mapped_column(String(64), default="")
    style: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    glossary: Mapped[list] = mapped_column(JSON, default=list)         # 系列术语 [{source,target}]
    status: Mapped[str] = mapped_column(String(16), default="active")   # active | archived
    restricted: Mapped[bool] = mapped_column(Boolean, default=False)   # true=仅项目成员可见（团队内权限细分）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class ProjectMember(_Mixin, Base):
    """项目级成员白名单（restricted 项目仅表内成员可见/协作；owner 与组织 admin 不受限）。"""
    __tablename__ = "project_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Character(_Mixin, Base):
    """项目主体卡：兼容原角色表，kind 区分角色/场景/道具。"""
    __tablename__ = "characters"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="character", index=True)  # character|scene|prop
    description: Mapped[str] = mapped_column(Text, default="")
    image_prompt: Mapped[str] = mapped_column(Text, default="")
    voice: Mapped[str] = mapped_column(String(64), default="")           # 仅角色使用的 TTS 音色
    ref_image_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    video_asset_ref: Mapped[str] = mapped_column(String(160), default="")  # 仅角色的千帆 asset:// 引用
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    def to_dict(self) -> dict:
        from .security import signed_asset_url
        d = super().to_dict()
        d["ref_image_url"] = (signed_asset_url(self.ref_image_asset_id)
                              if self.ref_image_asset_id else None)
        return d


class Episode(_Mixin, Base):
    __tablename__ = "episodes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    index: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    # 合成设置：aspect 横竖屏、bgm 背景音乐（asset_id/音量）、subtitle 字幕烧制
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    source_episode_id: Mapped[int | None] = mapped_column(ForeignKey("episodes.id"), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(8), default="zh")
    localization_status: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Script(_Mixin, Base):
    __tablename__ = "scripts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(8), default="user")   # user | ai
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class TextAsset(_Mixin, Base):
    """文案工坊产物：标题/简介/投放文案/口播稿/角色小传/世界观/续写润色等（创作客户端）。"""
    __tablename__ = "texts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)     # 文本类型（见 routers/texts.py）
    title: Mapped[str] = mapped_column(String(256), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(8), default="zh")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)        # input 摘要/model/耗时
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Shot(_Mixin, Base):
    __tablename__ = "shots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=1)
    scene_no: Mapped[int] = mapped_column(Integer, default=1)
    shot_type: Mapped[str] = mapped_column(String(16), default="中景")
    description: Mapped[str] = mapped_column(Text, default="")
    speaker: Mapped[str] = mapped_column(String(64), default="")
    dialogue: Mapped[str] = mapped_column(Text, default="")
    duration_sec: Mapped[float] = mapped_column(Float, default=4.0)
    camera: Mapped[str] = mapped_column(String(16), default="固定")      # 运镜：固定/推近/拉远/摇移/跟随/环绕…
    emotion: Mapped[str] = mapped_column(String(16), default="")         # 台词情感标注（TTS 用，空=中性）
    negative_prompt: Mapped[str] = mapped_column(String(500), default="")  # 生图反向提示词（导演级参数，docs/12 P1）
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)       # 生图随机种子（固定可复现画面；None=随机）
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)         # 时间线上停用则不参与合成
    image_mode: Mapped[str] = mapped_column(String(16), default="auto")  # auto/t2i/i2i 用户选择持久化
    image_prompt: Mapped[str] = mapped_column(Text, default="")           # 空=沿用镜头默认生图提示词
    video_mode: Mapped[str] = mapped_column(String(16), default="auto")  # auto/t2v/i2v/motion 用户选择持久化
    video_prompt: Mapped[str] = mapped_column(Text, default="")           # 空=沿用镜头默认提示词
    image_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    video_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    audio_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    sfx_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)  # 镜头音效（docs/12 P1）
    ref_video_asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id"), nullable=True)             # 参考视频（动作控制，docs/03 §7）
    review_status: Mapped[str] = mapped_column(String(16), default="unsubmitted", index=True)
    approved_asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    review_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_shot_id: Mapped[int | None] = mapped_column(ForeignKey("shots.id"), nullable=True, index=True)

    @property
    def status(self) -> str:
        if self.video_asset_id:
            return "videoed"
        if self.image_asset_id:
            return "imaged"
        return "empty"

    def to_dict(self) -> dict:
        d = super().to_dict()
        d["status"] = self.status
        d["voiced"] = bool(self.audio_asset_id)
        return d


class ShotSubject(_Mixin, Base):
    """镜头实际出现的主体；名称标签只是展示，关系 ID 才是事实源。"""
    __tablename__ = "shot_subjects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shot_id: Mapped[int] = mapped_column(ForeignKey("shots.id"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("characters.id"), index=True)


class ShotReference(_Mixin, Base):
    """镜头参考素材及用途；移除关系不删除 Asset 或原文件。"""
    __tablename__ = "shot_references"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shot_id: Mapped[int] = mapped_column(ForeignKey("shots.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    usage: Mapped[str] = mapped_column(String(16), default="visual")  # first_frame|visual|motion


class Asset(_Mixin, Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))                    # image|video|audio
    path: Mapped[str] = mapped_column(String(256))                  # 相对 data/
    mime: Mapped[str] = mapped_column(String(64), default="")
    shot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # 独立素材所有者
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    def to_dict(self) -> dict:
        from .security import signed_asset_url
        d = super().to_dict()
        d["url"] = signed_asset_url(self.id)
        return d


class Job(_Mixin, Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(24), index=True)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    org_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # 计量/配额归属
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # 执行用户（按用户网关路由/审计）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class AuditLog(_Mixin, Base):
    """操作审计：管理员动作、认证事件、删除行为（公网上线的合规底线）。"""
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    username: Mapped[str] = mapped_column(String(64), default="", index=True)
    action: Mapped[str] = mapped_column(String(32), index=True)   # login/login_failed/register/...
    org_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # 组织维度（团队侧可查）
    target: Mapped[str] = mapped_column(String(128), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Announcement(_Mixin, Base):
    """平台公告广播（顶栏展示，用户可逐条忽略）。"""
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[str] = mapped_column(String(8), default="info")  # info | warn
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ApiKey(_Mixin, Base):
    """开放 API 密钥（docs/12 P2）：只存散列，明文只在创建时返回一次；X-API-Key 调用 /api/v1/*。"""
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    prefix: Mapped[str] = mapped_column(String(16), index=True)      # 标识用前缀（非机密）
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)   # sha256(明文)
    status: Mapped[str] = mapped_column(String(8), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Comment(_Mixin, Base):
    """协作审阅：有项目权限的成员可见，仍有权限的作者/组织管理员可删。"""
    __tablename__ = "comments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shot_id: Mapped[int] = mapped_column(ForeignKey("shots.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    username: Mapped[str] = mapped_column(String(64), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ReviewLink(_Mixin, Base):
    """外部客户审阅链接；数据库只保存令牌 SHA-256，撤销或创建者失权后立即不可用。"""
    __tablename__ = "review_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    is_public_demo: Mapped[bool] = mapped_column(Boolean, default=False)  # 官方只读演示链接（仅平台管理员可设）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ContentBlock(_Mixin, Base):
    """受控公开文案；按内容键与语言隔离，保存操作员便于审计。"""
    __tablename__ = "content_blocks"
    __table_args__ = (UniqueConstraint("key", "language", name="uq_content_block_language"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    language: Mapped[str] = mapped_column(String(8), index=True)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


