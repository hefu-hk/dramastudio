"""合富宝 ext 网关：OAuth 用户的模型调用走 /api/v1/ext/*，费用从该用户的合富宝
钱包扣除（docs/09）。chat/images/videos/audio/search 均为官方 ext 端点（tier 与
model 二选一，与主站同名媒体端点同协议，2026-10 文档核实）——用户无需自配 Key。"""
import json

import httpx

from ..hefu_oauth import valid_access_token
from ..site_config import get_oauth_config
from .base import GatewayError
from .openai_compat import OpenAICompatGateway


def _video_error(message: str = "") -> str:
    text = (message or "").strip()
    lowered = text.lower()
    if "duration incorrect" in lowered:
        return "视频时长不符合当前模型要求，请调整为 5 或 10 秒后重试"
    if "privacyinformation" in lowered or "real person" in lowered:
        return "参考图未通过上游安全审核（可能含真人隐私），请更换原创/虚构角色图片，或改用文生视频后重试"
    if "sensitivecontent" in lowered or "content rejected" in lowered:
        return "视频内容未通过上游安全审核，请调整画面描述或参考素材后重试"
    return f"ext 视频任务失败：{text[:240] or '上游未提供原因，请稍后重试'}"


class ExtGateway(OpenAICompatGateway):
    """OAuth 用户的文本与媒体调用统一走 ext，按所选档位从本人钱包结算。"""
    supports_image_reference = True

    def __init__(self, cfg: dict, user, tier: str | None = None):
        super().__init__(cfg)
        self.user = user
        oauth = get_oauth_config(cfg)
        self.ext_base = (oauth.get("ext_base_url") or "").rstrip("/")
        self.tier = (tier or getattr(user, "preferred_tier", "") or "standard").strip() or "standard"

    def _request(self, method: str, path: str, what: str, body: dict | None = None,
                 timeout: float = 180, params: dict | None = None) -> httpx.Response:
        if not self.ext_base:
            raise GatewayError("合富宝 ext 地址未配置")
        try:
            tok = valid_access_token(self.user)
        except Exception as e:
            raise GatewayError("合富宝授权已失效，请重新授权登录", 401) from e
        try:
            r = httpx.request(
                method, f"{self.ext_base}{path}", json=body, params=params,
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                timeout=httpx.Timeout(connect=15.0, read=timeout, write=30.0, pool=30.0))
        except httpx.HTTPError as e:
            raise GatewayError(f"ext {what} 请求失败: {type(e).__name__}") from e
        if r.status_code == 401:
            raise GatewayError("合富宝授权已失效（可能被撤销），请重新授权登录", 401)
        if r.status_code == 402:
            detail = ""
            try:
                data = r.json()
                value = data.get("detail") or data.get("error") or {}
                detail = str(value.get("message") or value.get("message_en") or "") if isinstance(value, dict) else str(value)
            except (ValueError, AttributeError):
                pass
            if "赠送金额度" in detail or "bonus" in detail.lower():
                raise GatewayError("合富宝第三方应用赠送额度已达当日上限，请到主站充值后重试", 402)
            raise GatewayError("合富宝账户余额不足，请到合富宝控制台充值后重试", 402)
        if not 200 <= r.status_code < 300:
            detail = ""
            try:
                data = r.json()
                value = data.get("detail")
                if isinstance(value, str):
                    detail = value
                elif isinstance(value, dict):
                    detail = str(value.get("message") or value.get("message_en") or "")
                if not detail:
                    error = data.get("error") or {}
                    detail = str(error.get("message") or error.get("message_en") or "")
            except (ValueError, AttributeError):
                pass
            if what == "视频提交":
                raise GatewayError(_video_error(detail), r.status_code)
            raise GatewayError(f"ext {what} HTTP {r.status_code}: {detail[:240]}", r.status_code)
        return r

    def read_json(self, path: str, what: str, params: dict | None = None) -> dict:
        """读取当前用户、当前应用的受限只读数据，不向浏览器暴露 ext 令牌。"""
        try:
            return self._request("GET", path, what, params=params, timeout=60).json()
        except ValueError as e:
            raise GatewayError(f"ext {what} 响应不是 JSON") from e

    def chat(self, messages: list[dict], **kw) -> str:
        body = {"tier": self.tier, "messages": messages, "stream": False}
        r = self._request("POST", "/chat/completions", "chat", body)
        try:
            return r.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise GatewayError("ext chat 响应缺少有效正文") from e

    def gen_image(self, prompt: str, size: str | None = None,
                  ref_image: bytes | None = None, ref_name: str = "",
                  seed: int | None = None, model: str | None = None) -> bytes:
        body = {"prompt": prompt, "size": size or "1536x1024",
                "n": 1, "response_format": "b64_json",
                **({"model": model} if model else {"tier": self.tier})}
        if ref_image:
            import base64
            mime = "image/png" if ref_image.startswith(b"\x89PNG") else "image/jpeg"
            body["images"] = [f"data:{mime};base64,{base64.b64encode(ref_image).decode('ascii')}"]
        r = self._request("POST", "/images/generations", "生图", body, timeout=300)
        try:
            return self._pick_image(r.json())
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise GatewayError("ext 生图响应格式无效") from e

    def tts(self, text: str, voice: str | None = None, emotion: str = "") -> bytes:
        body = {"tier": self.tier, "input": text, "voice": voice or "alloy",
                "response_format": "mp3"}
        if emotion:
            body["instructions"] = f"以{emotion}的情感朗读"
        r = self._request("POST", "/audio/speech", "配音", body, timeout=300)
        if not r.content:
            raise GatewayError("ext 配音返回空音频")
        return r.content

    def ensure_video_asset(self, name: str, image_url: str) -> str:
        import time
        group = self._request("POST", "/assets/groups", "素材组创建", {
            "name": f"{name}-虚拟角色", "description": "合富剧创项目私有角色素材",
        }, timeout=60).json()
        asset = self._request("POST", "/assets", "角色素材创建", {
            "parent_id": group["id"], "kind": "image", "name": name, "url": image_url,
        }, timeout=60).json()
        for _ in range(18):
            if asset.get("reference"):
                return str(asset["reference"])
            if asset.get("status") == "Failed":
                raise GatewayError("角色素材未通过上游处理，请更换原创/虚构角色图片")
            time.sleep(5)
            asset = self._request("GET", f"/assets/{asset['id']}", "角色素材查询", timeout=30).json()
        raise GatewayError("角色素材处理超时，请稍后重试")

    def gen_video(self, image: bytes | None, prompt: str, duration: float = 4.0,
                  camera: str = "固定", image_url: str | None = None,
                  ratio: str | None = None, ref_video_url: str | None = None,
                  character_asset_ref: str | None = None) -> bytes:
        import time
        if camera and camera != "固定":
            prompt = f"{prompt}，运镜：{camera}"
        seconds = 5 if float(duration or 5) <= 7.5 else 10
        body = {"tier": self.tier, "prompt": prompt, "duration": seconds}
        if image_url:
            body["first_frame"] = image_url
        if character_asset_ref:
            body["reference_image"] = character_asset_ref
        if ratio:
            body["ratio"] = ratio
        if ref_video_url:
            # 动作控制：含参考视频时 tier 只路由到声明支持视频输入的模型（文档口径）
            body["reference_video"] = ref_video_url
            body["character_orientation"] = "image"
        r = self._request("POST", "/videos/generations", "视频提交", body, timeout=120)
        try:
            task_id = self._parse_task_id(r.json())
        except ValueError as e:
            raise GatewayError("ext 视频提交响应格式无效") from e
        c = self.cfg.get("video", {})
        deadline = time.time() + float(c.get("timeout_sec", 900))
        interval = max(2.0, float(c.get("poll_interval_sec", 8)))
        while time.time() < deadline:
            time.sleep(interval)
            r = self._request("GET", f"/videos/generations/{task_id}", "视频轮询", timeout=60)
            try:
                result = r.json()
            except ValueError as e:
                raise GatewayError("ext 视频轮询响应不是 JSON") from e
            status = self._parse_status(result)
            if status in {"failed", "error", "canceled", "cancelled"}:
                error = result.get("error") or {}
                raise GatewayError(_video_error(str(error.get("message") or "")))
            if status in {"succeeded", "success", "done", "completed", "finished"}:
                url = self._find_video_url(result)
                if not url:
                    raise GatewayError("ext 视频完成但未返回下载地址")
                download = self._get_sync(url, timeout=300)
                if download.status_code != 200:
                    raise GatewayError(f"下载视频 HTTP {download.status_code}")
                return download.content
        raise GatewayError("ext 视频轮询超时")


def ext_read(user, path: str, what: str, params: dict | None = None) -> dict:
    """以当前授权用户身份读取主站账户/模型数据；仅由服务端调用。"""
    from ..config import load_config
    return ExtGateway(load_config(), user).read_json(path, what, params=params)


def ext_user_ok(user) -> bool:
    from ..token_crypto import load_token
    return bool(load_token(getattr(user, "hefu_token", None)).get("access_token"))


def parse_jwt_sub(token: str) -> str:
    """不验签读 JWT payload 的 sub（仅用于用户标识，不做鉴权）。"""
    try:
        import base64
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        return str(data.get("sub") or data.get("uid") or data.get("user_id") or "")
    except Exception:
        return ""


def ext_search(user, query: str, max_results: int = 5) -> list[dict]:
    """合富宝 ext 联网搜索（按次计费到用户钱包，$0.0075/次）。
    返回 [{title,url,snippet}]；失败抛 GatewayError。"""
    from ..hefu_oauth import valid_access_token
    cfg = __import__("backend.app.config", fromlist=["load_config"]).load_config()
    base = (get_oauth_config(cfg).get("ext_base_url") or "").rstrip("/")
    if not base:
        raise GatewayError("ext 未配置")
    tok = valid_access_token(user)
    body = {"query": query[:500], "max_results": max(1, min(10, max_results))}
    try:
        r = httpx.post(f"{base}/search", json=body,
                       headers={"Authorization": f"Bearer {tok}",
                                "Content-Type": "application/json"},
                       timeout=httpx.Timeout(connect=15.0, read=60.0, write=15.0, pool=15.0))
    except httpx.HTTPError as e:
        raise GatewayError(f"联网搜索请求失败: {type(e).__name__}: {e}") from e
    if r.status_code == 401:
        raise GatewayError("合富宝授权已失效，请重新授权登录")
    if r.status_code != 200:
        raise GatewayError(f"联网搜索 HTTP {r.status_code}: {r.text[:200]}")
    j = r.json()
    results = j.get("results") or []
    return [{"title": x.get("title", ""), "url": x.get("url", ""),
             "snippet": x.get("snippet", "")} for x in results][:max_results]
