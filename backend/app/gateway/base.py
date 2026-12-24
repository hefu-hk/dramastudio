"""模型网关统一接口。业务层只依赖这里，不感知具体协议。"""


class GatewayError(Exception):
    """网关调用失败（网络/协议/模型错误统一走这里，Job 落 failed）。"""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ModelGateway:
    mode = "base"

    def chat(self, messages: list[dict], **kw) -> str:
        raise NotImplementedError

    def gen_image(self, prompt: str, size: str | None = None,
                  ref_image: bytes | None = None, ref_name: str = "",
                  seed: int | None = None, model: str | None = None) -> bytes:
        """生图。ref_image 为角色参考图（一致性），协议不支持时实现方可忽略并只按 prompt 生成；
        seed 为随机种子（实现不支持时忽略，固定种子可复现画面便于调优）；
        model 为本次调用的模型覆盖（A/B 选优），None 用配置默认。"""
        raise NotImplementedError

    def gen_video(self, image: bytes | None, prompt: str, duration: float = 4.0,
                  camera: str = "固定", image_url: str | None = None,
                  ratio: str | None = None, ref_video_url: str | None = None,
                  character_asset_ref: str | None = None) -> bytes:
        """图生视频。camera 为运镜描述；image_url 为参考图的公网直链（部分网关如
        hefu/WAN2.2 的 first_frame 仅接受 URL，bytes 仅供支持 b64 的实现使用）；
        ratio 为画面比例透传参数（如 "9:16"/"16:9"，随模型支持而定）；
        ref_video_url 为参考视频公网直链（动作控制：首帧角色模仿参考视频动作，
        tier 自动路由到支持视频输入的模型池，见 docs/03 §7）。"""
        raise NotImplementedError

    def tts(self, text: str, voice: str | None = None, emotion: str = "") -> bytes:
        """文本转语音。voice 为音色名，emotion 为情感标注（空=中性）。"""
        raise NotImplementedError

    def gen_bgm(self, style: str, duration: float) -> bytes:
        """背景音乐生成。live 协议未定（hefu.hk 暂无音乐接口），实现不支持时抛 GatewayError。"""
        raise GatewayError("当前网关实现不支持 BGM 生成")
