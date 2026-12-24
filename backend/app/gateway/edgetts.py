"""Edge-TTS 免费备用配音：微软 Edge 浏览器「大声朗读」公开接口的封装（edge-tts 库）。
**无需注册/Key/费用**；神经网络音色（zh/en/ja/ko…，`edge-tts --list-voices` 查全表）。
注意：非官方接口、无 SLA，微软改协议可能失效——定位是 minimax 不可用时的零成本兜底，
商用主力建议 MiniMax T2A 或 Azure Speech。情感无枚举，用 rate/pitch 近似模拟。"""
import asyncio
import re

from .base import GatewayError

_DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"
# Edge 音色形如 zh-CN-XiaoxiaoNeural；minimax 的 voice_id（female-shaonv 等）不匹配则回默认
_VOICE_RE = re.compile(r"^[a-z]{2}-[A-Za-z]{2,3}-\w+Neural$")

# 剧本情感 → (rate, pitch) 近似
_EMOTION_FX = {"喜悦": ("+10%", "+6Hz"), "愤怒": ("+18%", "+10Hz"),
               "悲伤": ("-18%", "-4Hz"), "惊讶": ("+12%", "+8Hz"),
               "激动": ("+15%", "+8Hz"), "恐惧": ("+10%", "+6Hz"),
               "平静": ("-8%", "+0Hz"), "中性": ("+0%", "+0Hz"),
               "happy": ("+10%", "+6Hz"), "angry": ("+18%", "+10Hz"),
               "sad": ("-18%", "-4Hz"), "surprised": ("+12%", "+8Hz"),
               "neutral": ("+0%", "+0Hz")}


def pick_voice(voice: str | None, default: str | None) -> str:
    """角色卡/配置里的 voice 仅当符合 Edge 命名时使用，否则回默认。"""
    v = (voice or "").strip()
    if _VOICE_RE.match(v):
        return v
    d = (default or "").strip()
    return d if _VOICE_RE.match(d) else _DEFAULT_VOICE


async def _synth(text: str, voice: str, rate: str, pitch: str) -> bytes:
    import edge_tts                      # 延迟导入：未安装不影响其他 provider
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    buf = bytearray()
    async for chunk in com.stream():
        if chunk["type"] == "audio":
            buf.extend(chunk["data"])
    if not buf:
        raise GatewayError("edge-tts 返回空音频")
    return bytes(buf)


def edge_speech(cfg: dict, text: str, voice: str | None, emotion: str = "") -> bytes:
    """cfg 为 config.json 的 tts 段。返回 mp3 字节（worker 线程中调用，可自建事件循环）。"""
    rate, pitch = _EMOTION_FX.get((emotion or "").strip().lower(),
                                  _EMOTION_FX.get((emotion or "").strip(), ("+0%", "+0Hz")))
    v = pick_voice(voice, cfg.get("voice"))
    try:
        return asyncio.run(_synth(text or "占位配音", v, rate, pitch))
    except ImportError as e:
        raise GatewayError("edge-tts 未安装（pip3 install --user edge-tts）") from e
    except GatewayError:
        raise
    except Exception as e:               # noqa: BLE001  网络/协议错误统一走 GatewayError
        raise GatewayError(f"edge-tts 失败: {type(e).__name__}: {e}") from e
