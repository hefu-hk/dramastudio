"""OpenAI 兼容协议实现（hefu.hk 预设，2026-09-21 实测联调）。
- chat/生图为标准协议（gpt-image 系列不接受 response_format，默认回 b64_json）
- 生视频：提交+轮询；t2v 用 video.model，i2v 用 video.i2v_model + first_frame=公网直链
  （hefu/WAN2.2 的 first_frame 实测仅可靠支持 URL，b64 提交后上游渲染失败）；
  轮询对网关瞬时 5xx 容忍重试
- TTS/BGM：hefu.hk 暂无对应模型/协议，相应 model 留空时自动回退 Mock（混合模式）
- /images/edits 参考图：hefu 502，自动降级为文生图（prompt 已含角色设定）"""
import base64
import json
import time

import httpx

from .base import GatewayError, ModelGateway
from .edgetts import edge_speech
from .minimax import t2a_speech
from .mock import MockGateway

_DONE = {"succeeded", "success", "done", "completed", "finished"}
_FAILED = {"failed", "error", "canceled", "cancelled"}


def extract_script_text(raw: str) -> str:
    """清洗 chat 输出为剧本正文（D5）：
    - 思考型模型（glm 等）会输出大段英文推理再给正文：取最后一段成块中文正文
    - 剥离 <think>…</think>、代码块围栏
    - 校验最短长度，防止上游掐断产生的极短输出
    """
    text = raw or ""
    # 1) 剥 <think> 块
    import re as _re
    text = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S)
    text = text.strip()
    # 2) 若正文含量巨大且中文占比低：找最后一个【第X场】或[Scene起点，取其后正文
    cn = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if text and cn / max(1, len(text)) < 0.3:
        idx = text.rfind("【第")
        idx2 = text.rfind("[Scene")
        start = max(idx, idx2)
        if start > 0:
            text = text[start:]
    # 3) 剥代码围栏
    text = _re.sub(r"```[a-z]*\n?|```", "", text).strip()
    # 4) glm 思考型输出偶发把格式说明混入正文开头（如「【第X场】 with 日/夜」）：
    #    开头若不是真实场次标注（含具体数字/中文数字），定位首个真实标注
    m = _re.match(r"^【第[^0-9一二三四五六七八九十]{1,4}场】", text)
    if m:
        real = _re.search(r"【第[0-9一二三四五六七八九十]+场】", text)
        if real:
            text = text[real.start():]
    return text


class OpenAICompatGateway(ModelGateway):
    mode = "live"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = cfg["base_url"].rstrip("/")

    # ---------- 基础 ----------
    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.cfg.get("api_key"):
            h["Authorization"] = f"Bearer {self.cfg['api_key']}"
        return h

    def _post(self, path: str, body: dict, timeout: float) -> httpx.Response:
        # 显式分段超时：连接层短超时快速失败，读超时按能力给定（hefu 偶发上游挂起）
        tmo = httpx.Timeout(connect=15.0, read=timeout, write=30.0, pool=30.0)
        try:
            return httpx.post(self.base + path, json=body, headers=self._headers(),
                              timeout=tmo)
        except httpx.HTTPError as e:
            raise GatewayError(f"请求 {self.base}{path} 失败: {type(e).__name__}: {e}") from e

    def _get(self, url: str, timeout: float = 60) -> httpx.Response:
        tmo = httpx.Timeout(connect=15.0, read=timeout, write=30.0, pool=30.0)
        try:
            return httpx.get(url, headers=self._headers(), timeout=tmo)
        except httpx.HTTPError as e:
            raise GatewayError(f"请求 {url} 失败: {type(e).__name__}: {e}") from e

    @staticmethod
    def _check(r: httpx.Response, what: str) -> None:
        if r.status_code != 200:
            raise GatewayError(f"{what} HTTP {r.status_code}: {r.text[:300]}")

    def _require_model(self, section: str, name: str) -> str:
        if not name:
            raise GatewayError(f"live 模式未配置 {section}.model，请在「设置」中填写")
        return name

    # ---------- 能力 ----------
    def chat(self, messages: list[dict], **kw) -> str:
        c = self.cfg.get("chat", {})
        # 主模型 + 回退链：502/503/504（上游/网关抖动）自动重试并按序回退（测试报告 D1）
        models = [c.get("model") or ""]
        models += [m for m in (c.get("fallback_models") or []) if m and m != models[0]]
        last_err: GatewayError | None = None
        for i, model in enumerate([m for m in models if m]):
            for attempt in (1, 2):                       # 每模型 2 次退避重试
                try:
                    return self._chat_once(c, model, messages, **kw)
                except GatewayError as e:
                    transient = (any(f"HTTP {code}" in str(e) for code in (502, 503, 504))
                                 or "输出过短" in str(e))
                    last_err = e
                    if not transient or attempt == 2:
                        break
                    time.sleep(1.5 * attempt)
        raise last_err or GatewayError("chat 失败：未配置 chat.model")

    def _chat_once(self, c: dict, model: str, messages: list[dict], **kw) -> str:
        body = {
            "model": model,
            "messages": messages,
            "temperature": c.get("temperature", 0.7),
            "max_tokens": c.get("max_tokens", 4096),
        }
        r = self._post("/chat/completions", body, timeout=180)
        self._check(r, "chat")
        try:
            out = extract_script_text(r.json()["choices"][0]["message"]["content"])
        except Exception as e:
            raise GatewayError(f"chat 响应解析失败: {r.text[:300]}") from e
        # 长文任务（剧本类，system 带 TASK:script/storyboard）最短长度校验：
        # 思考型模型偶发被上游掐断成极短输出（D5 的 1 字剧本）
        sys_text = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        if "[TASK:script]" in sys_text or "[TASK:storyboard]" in sys_text:
            if len(out) < 200:
                raise GatewayError(f"chat 输出过短（{len(out)} 字，疑似上游掐断），已重试")
        return out

    def gen_image(self, prompt: str, size: str | None = None,
                  ref_image: bytes | None = None, ref_name: str = "",
                  seed: int | None = None, model: str | None = None) -> bytes:
        c = self.cfg.get("image", {})
        size = size or c.get("size", "1536x1024")
        if ref_image:
            # 角色参考图走标准 /images/edits（multipart）；服务端不支持时降级为文生图
            try:
                return self._gen_image_edit(c, prompt, size, ref_image,
                                            model=model or c.get("model", ""))
            except GatewayError as e:
                if any(f"HTTP {code}" in str(e) for code in (404, 405, 501, 500, 502, 503, 504)):
                    pass                   # edits 端点不可用（hefu 实测 502），降级
                else:
                    raise
        body = {
            "model": self._require_model("image", model or c.get("model", "")),
            "prompt": prompt,
            "size": size,
            # 注意：gpt-image 系列不接受 response_format（实测 400），默认返回 b64_json
        }
        # seed 仅对确认支持的 gpt-image 系列透传（其他模型可能因未知字段 400）
        if seed is not None and str(body["model"]).startswith("gpt-image"):
            body["seed"] = int(seed)
        r = self._post("/images/generations", body, timeout=300)
        self._check(r, "gen_image")
        return self._pick_image(r.json())

    def _gen_image_edit(self, c: dict, prompt: str, size: str, ref_image: bytes,
                        model: str = "") -> bytes:
        if not model:
            raise GatewayError("live 模式未配置 image.model，请在「设置」中填写")
        try:
            r = httpx.post(
                self.base + "/images/edits",
                headers={"Authorization": f"Bearer {self.cfg.get('api_key', '')}"} if self.cfg.get("api_key") else {},
                data={"model": model, "prompt": prompt, "size": size},
                files={"image": ("ref.png", ref_image, "image/png")},
                timeout=300)
        except httpx.HTTPError as e:
            raise GatewayError(f"请求 {self.base}/images/edits 失败: {e}") from e
        self._check(r, "gen_image(edits)")
        return self._pick_image(r.json())

    @staticmethod
    def _pick_image(j: dict) -> bytes:
        data = j.get("data") or [{}]
        item = data[0]
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        if item.get("url"):
            dr = OpenAICompatGateway._get_sync(item["url"], timeout=300)
            OpenAICompatGateway._check(dr, "下载图片")
            return dr.content
        raise GatewayError(f"gen_image 响应无 b64_json/url: {json.dumps(item)[:300]}")

    @staticmethod
    def _get_sync(url: str, timeout: float) -> httpx.Response:
        import ipaddress
        import socket
        from urllib.parse import urljoin, urlparse

        current = url
        for _ in range(4):
            parsed = urlparse(current)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise GatewayError("媒体下载地址协议无效")
            try:
                addresses = socket.getaddrinfo(parsed.hostname, parsed.port or 443,
                                               type=socket.SOCK_STREAM)
                if any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
                    raise GatewayError("媒体下载地址指向非公网网络")
            except socket.gaierror as e:
                raise GatewayError("媒体下载域名解析失败") from e
            try:
                with httpx.stream("GET", current, timeout=timeout,
                                  follow_redirects=False) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise GatewayError("媒体下载重定向缺少地址")
                        current = urljoin(current, location)
                        continue
                    chunks = []
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > 500 * 1024 * 1024:
                            raise GatewayError("媒体文件超过 500MB 安全上限")
                        chunks.append(chunk)
                    return httpx.Response(response.status_code, headers=response.headers,
                                          content=b"".join(chunks), request=response.request)
            except httpx.HTTPError as e:
                raise GatewayError(f"媒体下载失败: {type(e).__name__}") from e
        raise GatewayError("媒体下载重定向次数过多")

    def tts(self, text: str, voice: str | None = None, emotion: str = "") -> bytes:
        """三级回退链：配置的 provider（minimax / edge / OpenAI 兼容）失败时 → Edge-TTS
        免费兜底 → 本地占位音。tts.fallback=off 可关闭 edge 兜底。"""
        c = self.cfg.get("tts", {})
        provider = (c.get("provider") or "").strip().lower()
        try:
            if provider == "minimax":
                return t2a_speech(c, text, voice, emotion)
            if provider == "edge":
                return edge_speech(c, text, voice, emotion)
            if not c.get("model"):
                raise GatewayError("live 未配置 TTS provider/model")
            body = {
                "model": c["model"],
                "input": text,
                "voice": voice or c.get("voice", "default"),
                "response_format": "mp3",
            }
            if emotion:
                # OpenAI gpt-4o-mini-tts 起支持 instructions 传情感/语气；不兼容端点一般忽略未知字段
                body["instructions"] = f"以{emotion}的情感朗读"
            r = self._post("/audio/speech", body, timeout=300)
            self._check(r, "tts")
            if not r.content:
                raise GatewayError("tts 返回空内容")
            return r.content
        except GatewayError as primary:
            if (c.get("fallback") or "").strip().lower() == "off":
                raise
            try:
                return edge_speech(c, text, voice, emotion)
            except GatewayError as fallback:
                raise GatewayError(f"配音失败：{primary}；备用配音亦失败：{fallback}") from fallback

    def gen_bgm(self, style: str, duration: float) -> bytes:
        raise GatewayError("当前 live 网关未配置音乐生成能力，请上传 BGM 或切换 Mock 体验")

    def gen_video(self, image: bytes | None, prompt: str, duration: float = 4.0,
                  camera: str = "固定", image_url: str | None = None,
                  ratio: str | None = None, ref_video_url: str | None = None,
                  character_asset_ref: str | None = None) -> bytes:
        c = self.cfg.get("video", {})
        if camera and camera != "固定":
            prompt = f"{prompt}，运镜：{camera}"    # 运镜注入 prompt，协议最稳
        if image_url:
            # 图生视频（可靠路径）：i2v 模型 + first_frame=公网直链（hefu/WAN2.2 实测）
            model = c.get("i2v_model") or c.get("model") or ""
            body: dict = {
                "model": self._require_model("video", model),
                "prompt": prompt,
                "first_frame": image_url,
                "duration": int(duration),
            }
            if ratio:
                body["ratio"] = ratio
            if ref_video_url:
                # 动作控制（Kling 2.6/3.0 口径）：角色外观取首帧，动作取参考视频
                body["reference_video"] = ref_video_url
                body["character_orientation"] = "image"
        else:
            # 无公网直链（内网部署）：hefu 的 first_frame 不接受 b64（上游渲染失败），
            # 退化为 t2v —— 画面一致性依赖 prompt（含画面描述与角色设定）
            body = {
                "model": self._require_model("video", c.get("model", "")),
                "prompt": prompt,
                "duration": int(duration),
            }
            if ratio:
                body["ratio"] = ratio
        if character_asset_ref:
            body["reference_image"] = character_asset_ref
        r = self._post(c.get("submit_path", "/videos/generations"), body, timeout=120)
        self._check(r, "gen_video 提交")
        task_id = self._parse_task_id(r.json())
        poll = self.base + c.get("poll_path", "/videos/generations/{task_id}").format(task_id=task_id)
        deadline = time.time() + float(c.get("timeout_sec", 900))
        interval = float(c.get("poll_interval_sec", 8))
        consecutive_5xx = 0
        while time.time() < deadline:
            time.sleep(interval)
            try:
                pr = self._get(poll)
                self._check(pr, "gen_video 轮询")
                consecutive_5xx = 0
            except GatewayError as e:
                # hefu 网关层瞬时 502 常见（实测），容忍连续多次后仍失败才判错
                if any(f"HTTP {code}" in str(e) for code in (500, 502, 503, 504)):
                    consecutive_5xx += 1
                    if consecutive_5xx >= 15:
                        raise GatewayError(f"gen_video 轮询连续 5xx 超限: {e}") from e
                    continue
                raise
            j = pr.json()
            status = self._parse_status(j)
            if status in _FAILED:
                raise GatewayError(f"gen_video 任务失败: {json.dumps(j, ensure_ascii=False)[:300]}")
            if status in _DONE:
                url = self._find_video_url(j)
                if not url:
                    raise GatewayError(f"gen_video 完成但未找到视频地址: {json.dumps(j, ensure_ascii=False)[:300]}")
                fr = self._get_sync(url, timeout=300)
                self._check(fr, "下载视频")
                return fr.content
        raise GatewayError(f"gen_video 轮询超时（{c.get('timeout_sec', 900)}s）task={task_id}")

    # ---------- 视频字段映射（联调时按 hefu.hk 实际文档调整这里） ----------
    @staticmethod
    def _parse_task_id(j: dict):
        for key in ("task_id", "taskId", "id"):
            v = j.get(key)
            if v:
                return v
        d = j.get("data")
        if isinstance(d, dict):
            for key in ("task_id", "taskId", "id"):
                if d.get(key):
                    return d[key]
        raise GatewayError(f"gen_video 响应未含 task_id: {json.dumps(j, ensure_ascii=False)[:300]}")

    @staticmethod
    def _parse_status(j: dict) -> str:
        for src in (j, j.get("data") if isinstance(j.get("data"), dict) else {}):
            s = src.get("status")
            if s:
                return str(s).lower()
        return ""

    @staticmethod
    def _find_video_url(obj, depth: int = 0):
        if depth > 6:
            return None
        if isinstance(obj, str):
            return obj if obj.startswith("http") else None
        if isinstance(obj, dict):
            for key in ("video_url", "url", "video", "output_url"):
                v = obj.get(key)
                if isinstance(v, str) and v.startswith("http"):
                    return v
            for v in obj.values():
                found = OpenAICompatGateway._find_video_url(v, depth + 1)
                if found:
                    return found
        if isinstance(obj, list):
            for v in obj:
                found = OpenAICompatGateway._find_video_url(v, depth + 1)
                if found:
                    return found
        return None


def smoke_test(cfg: dict) -> str:
    """设置页「测试连通」：live 下发最小 chat 请求（走与业务相同的主备模型链）。"""
    gw = OpenAICompatGateway(cfg)
    if not (cfg.get("chat") or {}).get("model"):
        raise GatewayError("未配置 chat.model")
    return gw.chat([{"role": "user", "content": "回复两个字：连通"}])[:200]
