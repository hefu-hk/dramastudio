"""MiniMax T2A（T2A v2）语音合成：hefu.hk 无 TTS 模型，真人配音经此接入。
协议：POST {base}/t2a_v2，voice_setting 支持 voice_id + emotion，音频以 hex 编码返回在
data.audio。实测：speech-02-hd ~2.5s/句，中英文自动检测，坏 voice_id 返回
base_resp.status_code=1004（voice id not exist）。"""
import json

import httpx

from .base import GatewayError

# 默认端点与模型（订阅 key 见 系统运维/minimax官方订阅套餐.txt）
_DEFAULT_BASE = "https://api.minimaxi.com/v1"
_DEFAULT_MODEL = "speech-02-hd"
_DEFAULT_VOICE = "female-shaonv"          # 少御女；常用备选 male-qn-qingse（青叔男声）

# 剧本情感标注 → MiniMax emotion 枚举（不支持的值一律回落 neutral）
_EMOTIONS = {"喜悦": "happy", "悲伤": "sad", "愤怒": "angry", "惊讶": "surprised",
             "恐惧": "fearful", "厌恶": "disgusted", "平静": "neutral", "中性": "neutral",
             "激动": "happy", "happy": "happy", "sad": "sad", "angry": "angry",
             "surprised": "surprised"}


def t2a_speech(cfg: dict, text: str, voice: str | None, emotion: str = "") -> bytes:
    """cfg 为 config.json 的 tts 段（provider=minimax）。返回 mp3 字节。"""
    base = (cfg.get("base_url") or _DEFAULT_BASE).rstrip("/")
    key = cfg.get("api_key") or ""
    if not key:
        raise GatewayError("minimax TTS 未配置 api_key（设置页 tts 段）")
    vs: dict = {"voice_id": voice or cfg.get("voice") or _DEFAULT_VOICE,
                "speed": float(cfg.get("speed", 1.0)), "vol": 1.0, "pitch": 0}
    em = _EMOTIONS.get((emotion or "").strip()) or _EMOTIONS.get(str(emotion).lower())
    if em:
        vs["emotion"] = em
    body = {
        "model": cfg.get("model") or _DEFAULT_MODEL,
        "text": text,
        "stream": False,
        "voice_setting": vs,
        "audio_setting": {"sample_rate": 32000, "bitrate": 128000,
                          "format": "mp3", "channel": 1},
    }
    try:
        r = httpx.post(f"{base}/t2a_v2", json=body,
                       headers={"Authorization": f"Bearer {key}",
                                "Content-Type": "application/json"},
                       timeout=httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=30.0))
    except httpx.HTTPError as e:
        raise GatewayError(f"请求 minimax TTS 失败: {type(e).__name__}: {e}") from e
    if r.status_code != 200:
        raise GatewayError(f"minimax TTS HTTP {r.status_code}: {r.text[:300]}")
    j = r.json()
    status = (j.get("base_resp") or {}).get("status_code", -1)
    if status != 0:
        raise GatewayError(f"minimax TTS 失败({status}): "
                           f"{(j.get('base_resp') or {}).get('status_msg', '')[:200]}")
    audio_hex = (j.get("data") or {}).get("audio") or ""
    if not audio_hex:
        raise GatewayError("minimax TTS 返回空音频")
    try:
        return bytes.fromhex(audio_hex)
    except ValueError as e:
        raise GatewayError(f"minimax TTS 音频解码失败: {e}") from e
