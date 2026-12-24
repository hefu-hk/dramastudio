"""网关工厂：按 data/config.json 的 mode 返回实现（每次调用读新配置，改设置即生效）。
get_gateway_for_payload：任务级路由——OAuth 绑定用户走 ext 网关（其合富宝钱包计费），
否则平台网关（平台 key）。业务层（services/）只从本模块取网关与协议工具，
不直接 import openai_compat / mock / minimax / ext（架构边界，AGENTS.md）。"""
from ..config import load_config
from ..models import User
from .base import GatewayError, ModelGateway
from .ext import ExtGateway, ext_user_ok
from .mock import MockGateway
from .openai_compat import OpenAICompatGateway, extract_script_text

__all__ = ["GatewayError", "ModelGateway", "MockGateway", "OpenAICompatGateway",
           "ExtGateway", "extract_script_text", "local_bgm_gateway",
           "get_gateway", "get_gateway_for_payload", "oauth_preferred_mode"]

OAUTH_DEMO_ENABLED = False


def local_bgm_gateway() -> ModelGateway:
    """BGM 等明确的本地合成能力：恒走 MockGateway（和弦合成），不计主站模型费用。"""
    return MockGateway(load_config())


def oauth_preferred_mode(user) -> str:
    """正式站暂不使用占位内容；历史 mock 偏好自动按真实模式处理。"""
    if OAUTH_DEMO_ENABLED and user.preferred_mode == "mock":
        return "mock"
    return "live"


def get_gateway() -> ModelGateway:
    cfg = load_config()
    if cfg.get("mode") == "live":
        return OpenAICompatGateway(cfg)
    return MockGateway(cfg)


def get_gateway_for_payload(session, payload: dict) -> ModelGateway:
    """按任务提交时模式路由；旧任务无快照时兼容读取用户当前偏好。"""
    from ..config import private_connected
    uid = payload.get("uid")
    if private_connected():
        user = session.get(User, uid) if uid else None
        if uid and (not user or user.status != "active"):
            raise GatewayError("任务执行账号不存在或已停用")
        cfg = load_config()
        return OpenAICompatGateway(cfg) if payload.get("mode", cfg.get("mode")) == "live" else MockGateway(cfg)
    if uid:
        from ..hefu_oauth import oauth_enabled
        user = session.get(User, uid)
        if not user or user.status != "active":
            raise GatewayError("任务执行账号不存在或已停用")
        mode = payload.get("mode") or oauth_preferred_mode(user)
        if mode == "mock" and (not user.hefu_token or OAUTH_DEMO_ENABLED):
            return MockGateway(load_config())
        if oauth_enabled() and user.hefu_token:
            if not ext_user_ok(user):
                raise GatewayError("合富宝授权已失效，请重新授权登录")
            return ExtGateway(load_config(), user, payload.get("tier"))
        if user.hefu_token or payload.get("mode") == "live":
            raise GatewayError("合富宝授权已失效，请重新授权登录")
    return get_gateway()
