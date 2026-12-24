"""SFX 音效预设库（docs/12 P1）：纯标准库合成常见短音效，无外部依赖、无上游模型依赖。

每个预设渲染为 16bit/mono/22050Hz WAV（1~2.5s，几十 KB），确定性输出（固定随机种子），
同一预设每次生成字节一致——缓存友好。compose 阶段作为镜头级音效混进片段音轨。
新增预设：在 PRESETS 登记 key + 前端 i18n 加 mk.sfx.<key> 标签即可。
"""
import math
import struct
import wave
import io
import random

_SR = 22050

PRESETS = ("ding", "chime", "whoosh", "heartbeat", "tick", "rain")


def _wav(samples: list[float]) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_SR)
        w.writeframes(b"".join(
            struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32000)) for s in samples))
    return buf.getvalue()


def _env(i: int, n: int, attack: float = 0.005) -> float:
    """通用指数衰减包络，开头极短防爆音。"""
    t = i / _SR
    a = min(1.0, t / attack)
    return a * math.exp(-3.2 * t / max(n / _SR, 0.05))


def _ding() -> bytes:
    n = int(_SR * 0.9)
    out = []
    for i in range(n):
        t = i / _SR
        s = math.sin(2 * math.pi * 880 * t) + 0.4 * math.sin(2 * math.pi * 1760 * t)
        out.append(s * _env(i, n) * 0.7)
    return _wav(out)


def _chime() -> bytes:
    n = int(_SR * 1.8)
    notes = [(523.25, 0.0), (659.25, 0.18), (783.99, 0.36)]
    out = []
    for i in range(n):
        t = i / _SR
        s = 0.0
        for f, d in notes:
            if t >= d:
                s += math.sin(2 * math.pi * f * (t - d)) * math.exp(-2.6 * (t - d))
        out.append(s * 0.35)
    return _wav(out)


def _whoosh() -> bytes:
    rng = random.Random(7)
    n = int(_SR * 1.2)
    out, prev = [], 0.0
    for i in range(n):
        t = i / _SR
        white = rng.uniform(-1, 1)
        prev += 0.18 * (white - prev)                    # 一阶低通近似
        rise = min(1.0, t / 0.45)
        fall = max(0.0, 1.0 - (t - 0.45) / 0.75)
        out.append(prev * rise * fall * 1.6)
    return _wav(out)


def _heartbeat() -> bytes:
    n = int(_SR * 1.0)
    out = []
    for i in range(n):
        t = i / _SR
        s = 0.0
        for start, amp in ((0.05, 1.0), (0.32, 0.7)):
            dt = t - start
            if 0 <= dt < 0.28:
                s += amp * math.sin(2 * math.pi * 58 * dt) * math.exp(-14 * dt)
        out.append(s * 0.9)
    return _wav(out)


def _tick() -> bytes:
    rng = random.Random(11)
    n = int(_SR * 1.2)
    out = []
    for i in range(n):
        t = i / _SR
        s = 0.0
        for k in range(4):
            dt = t - (0.1 + k * 0.28)
            if 0 <= dt < 0.03:
                s += rng.uniform(-1, 1) * math.exp(-160 * dt)
        out.append(s * 0.8)
    return _wav(out)


def _rain() -> bytes:
    rng = random.Random(23)
    n = int(_SR * 2.5)
    out, prev = [], 0.0
    for i in range(n):
        t = i / _SR
        white = rng.uniform(-1, 1)
        prev += 0.08 * (white - prev)
        wobble = 0.75 + 0.25 * math.sin(2 * math.pi * 0.7 * t)
        out.append(prev * wobble * 1.4)
    return _wav(out)


_RENDER = {"ding": _ding, "chime": _chime, "whoosh": _whoosh,
           "heartbeat": _heartbeat, "tick": _tick, "rain": _rain}


def render(preset: str) -> bytes:
    fn = _RENDER.get(preset)
    if not fn:
        raise ValueError(f"未知音效预设 {preset!r}，可选：{' / '.join(PRESETS)}")
    return fn()
