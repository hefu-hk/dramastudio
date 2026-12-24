"""Mock 网关：无 Key 离线运行全流程。
- chat：识别 services 注入的 [TASK:xxx] 标记，返回模板剧本 / 从剧本文本解析分镜 JSON
- gen_image：PIL 渲染渐变底 + 描述文字的占位画面；带角色参考图时以参考图为底（模拟一致性）
- gen_video：ffmpeg 由静帧生成占位镜头视频，推近/拉远运镜用 zoompan 模拟
- tts：wave 合成带包络的单音占位配音（不同角色不同音高，情感影响语速与颤音）
- gen_bgm：wave 合成和弦分解占位背景音乐（风格决定调式与速度）"""
import io
import json
import math
import re
import struct
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from ..ffutil import run_ffmpeg
from ..fonts import find_font
from .base import ModelGateway

_SHOT_TYPES = ["全景", "中景", "近景", "特写", "过肩", "中近景"]
_CAMERAS = ["固定", "推近", "拉远", "左摇", "右摇", "跟随", "环绕"]
_EMOTIONS = ["中性", "平静", "喜悦", "愤怒", "悲伤", "惊讶", "激动"]
# 情感 → (语速系数, 颤音幅度, 响度系数)
_EMOTION_FX = {"中性": (1.0, 0.02, 0.9), "平静": (0.85, 0.01, 0.7), "喜悦": (1.18, 0.04, 1.0),
               "愤怒": (1.25, 0.05, 1.1), "悲伤": (0.72, 0.03, 0.65), "惊讶": (1.12, 0.05, 1.0),
               "激动": (1.3, 0.06, 1.1)}
# BGM 风格 → (根音频率, 大/小调, 每音秒长)
_BGM_STYLES = {"悬疑": (130.8, False, 0.5), "热血": (146.8, True, 0.28), "温馨": (174.6, True, 0.4),
               "搞笑": (196.0, True, 0.22), "紧张": (110.0, False, 0.2), "史诗": (98.0, True, 0.55)}
_IONIAN = [0, 2, 4, 5, 7, 9, 11]     # 大调音阶
_AEOLIAN = [0, 2, 3, 5, 7, 8, 10]    # 小调音阶


def _font(size: int):
    return find_font(size)


class MockGateway(ModelGateway):
    mode = "mock"

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}

    # ---------- chat ----------
    def chat(self, messages: list[dict], **kw) -> str:
        full = "\n".join(str(m.get("content", "")) for m in messages)
        if "[TASK:subjects]" in full:
            m = re.search(r"剧本正文[:：]\s*(.+)", full, re.S)
            return json.dumps(self._subjects((m.group(1) if m else "").strip()),
                              ensure_ascii=False)
        if "[TASK:video_prompt]" in full:
            m = re.search(r"镜头信息[:：]\s*(.+)", full, re.S)
            return "电影感动态镜头，主体动作清晰，光线与场景连续，运镜平稳。" + (m.group(1)[:160] if m else "")
        if "[TASK:localization]" in full:
            m = re.search(r"输入数据[:：]\s*(.+)", full, re.S)
            data = json.loads(m.group(1)) if m else {}
            language = str(data.get("language") or "en").upper()
            shots = [{**s, "dialogue": f"[{language}] {s.get('dialogue')}" if s.get("dialogue") else ""}
                     for s in data.get("shots") or []]
            return json.dumps({"script": f"[{language} localization]\n" + (data.get("script") or ""),
                               "shots": shots}, ensure_ascii=False)
        if "[TASK:storyboard]" in full:
            m = re.search(r"剧本正文[:：]\s*(.+)", full, re.S)
            return json.dumps(self._storyboard((m.group(1) if m else "").strip()),
                              ensure_ascii=False)
        m = re.search(r"创意[:：](.+)", full)
        idea = (m.group(1).strip() if m else "") or "普通女孩逆风翻盘的都市爽剧"
        g = re.search(r"题材[:：](.+)", full)
        genre = (g.group(1).strip() if g else "") or "都市情感"
        s = re.search(r"风格[:：](.+)", full)
        style = (s.group(1).strip() if s else "") or "快节奏、强钩子"
        e = re.search(r"集数[:：]第(\d+)集", full)
        ep = int(e.group(1)) if e else 1
        lang = re.search(r"语言[:：]\s*(\w+)", full)
        if lang and lang.group(1).lower().startswith("en"):
            return self._script_en(idea, genre, style, ep)
        return self._script(idea, genre, style, ep)

    def _script(self, idea: str, genre: str, style: str, ep: int) -> str:
        hook = idea[:24]
        return f"""《{genre}短剧·第{ep}集》  创意来源：{idea}

【第一场】夜·内 地下车库
（{style}开场：一通匿名电话打破了平静）
苏晚攥着手机站在昏暗的灯下，脸色煞白。
神秘人（电话中）：想知道三年前那场车祸的真相吗？带一百万，明天来旧码头。

【第二场】日·外 旧码头
海风很大，集装箱投下交错的阴影。苏晚提着箱子出现，四处张望。
一辆黑色轿车缓缓驶近，走下来的是她以为早已去世的哥哥——苏临。
苏晚（颤抖）：哥……你不是已经死了吗？
苏临（冷笑）：死了的人，才好做事。这三年，我一直在查那笔钱的下落。

【第三场】日·内 集团会议室
苏晚冲进会议室，把一份文件拍在长桌上。众人哗然。
苏晚：各位董事，这是挪用公款的真实账目，签字的人就在你们中间。
周叔（起身怒斥）：苏晚！你有什么证据！
苏晚（举出U盘）：证据，比你想的更完整。

【第四场】夜·内 苏晚公寓
窗外霓虹闪烁。苏临把一张旧照片放在桌上，照片里是童年的一家四口。
苏临：当年爸妈的事不是意外。而幕后的人，下周就会浮出水面。
苏晚看着照片，眼中燃起火光。
苏晚：那我们就让他，无处可逃。

（第{ep}集完·悬念钩子：照片背后，还有一行褪色的字迹……）
"""

    def _script_en(self, idea: str, genre: str, style: str, ep: int) -> str:
        hook = idea[:32]
        return f"""《{genre} Short Drama · Episode {ep}》  Idea: {idea}

[Scene 1] Night · Int. Underground Garage
({style} opening: an anonymous call shatters the silence)
Su Wan grips her phone under the dim light, her face pale.
Mystery Man (on phone): Want the truth about the accident three years ago? Bring one million to the old dock tomorrow.

[Scene 2] Day · Ext. Old Dock
The sea wind howls; containers cast crisscrossing shadows. Su Wan arrives with a case, looking around.
A black sedan pulls up, and out steps the brother she thought long dead — Su Lin.
Su Wan (trembling): You... you're supposed to be dead.
Su Lin (cold smile): Dead men do the dirty work. For three years I've been tracing that money.

[Scene 3] Day · Int. Group Boardroom
Su Wan storms in and slams a file on the table. The room erupts.
Su Wan: Directors, this is the real ledger of embezzlement — signed by someone in this room.
Uncle Zhou (rising in fury): Su Wan! Where is your proof!
Su Wan (holding up a USB drive): More complete than you think.

[Scene 4] Night · Int. Su Wan's Apartment
Neon flickers outside. Su Lin lays an old photo on the table — a family of four, years ago.
Su Lin: Our parents' death was no accident. And the man behind it surfaces next week.
Su Wan stares at the photo, fire rising in her eyes.
Su Wan: Then let's make sure he has nowhere left to run.

(End of Episode {ep} · Hook: on the back of the photo, a line of faded handwriting...)
"""

    def _subjects(self, script: str) -> list[dict]:
        characters, scenes = [], []
        for line in (x.strip() for x in script.splitlines()):
            if not line:
                continue
            if (line.startswith("【") and "场" in line) or line.startswith("[Scene"):
                name = re.split(r"】|\]", line, maxsplit=1)[-1].strip().split()[-1:]
                if name:
                    scenes.append(name[0].rstrip("."))
                continue
            if ("：" in line or ":" in line) and not line.startswith(("（", "(", "【", "[")):
                name = re.split(r"：|:", line, maxsplit=1)[0]
                name = re.sub(r"[（(].*?[）)]", "", name).strip()
                if name and name != "旁白":
                    characters.append(name)
        props = [name for name in ("手机", "箱子", "U盘", "照片") if name in script]
        items = [("character", name) for name in characters]
        items += [("scene", name) for name in scenes]
        items += [("prop", name) for name in props]
        out, seen = [], set()
        for kind, name in items:
            if (kind, name) in seen:
                continue
            seen.add((kind, name))
            out.append({"kind": kind, "name": name[:64],
                        "description": f"{name}的主体外观与剧情设定",
                        "image_prompt": f"{name}，电影感主体参考图，细节清晰，背景干净"})
        return out

    def _storyboard(self, script: str) -> list[dict]:
        shots: list[dict] = []
        lines = [l.strip() for l in script.splitlines() if l.strip()]
        scene, dlg = 1, []
        for l in lines:
            if (l.startswith("【") and "场" in l) or (l.startswith("[Scene") ):
                hdr_scene = re.search(r"第([一二三四五六七八九十\d]+)场", l) or \
                    re.search(r"Scene\s*(\d+)", l)
                if hdr_scene:
                    scene = max(scene, _cn_num(hdr_scene.group(1)))
                continue
            if ("：" in l or ":" in l) and not l.startswith(("（", "【", "《", "#", "(", "[")):
                dlg.append((scene, l))
        if not dlg:                       # 剧本无对话行时的兜底分镜
            dlg = [(i + 1, f"旁白：画面{i + 1}，展现故事的关键转折。") for i in range(6)]
        for i, (sc, line) in enumerate(dlg[:12]):
            speaker, _, text = (line.partition("：") if "：" in line else line.partition(":"))
            speaker = re.sub(r"[（(].*?[）)]", "", speaker).strip() or "旁白"
            shots.append({
                "scene_no": sc,
                "shot_type": _SHOT_TYPES[i % len(_SHOT_TYPES)],
                "camera_move": _CAMERAS[i % len(_CAMERAS)],
                "emotion": _EMOTIONS[(i * 3) % len(_EMOTIONS)],
                "description": f"第{sc}场 · {speaker}的{'情绪特写' if i % 3 == 2 else '出场与反应'}画面，{text[:36]}…",
                "speaker": speaker,
                "dialogue": text.strip()[:80],
                "duration_sec": min(8.0, max(3.0, round(1.6 + len(text) * 0.18, 1))),
            })
        return shots

    # ---------- 生图 ----------
    def gen_image(self, prompt: str, size: str | None = None,
                  ref_image: bytes | None = None, ref_name: str = "",
                  seed: int | None = None, model: str | None = None) -> bytes:
        w, h = 1280, 720
        if size:
            try:
                w, h = (int(x) for x in size.lower().split("x"))
            except Exception:
                pass
        if ref_image:                       # 有参考图：以参考图为底再标注（模拟角色一致性）
            try:
                img = Image.open(io.BytesIO(ref_image)).convert("RGB").resize((w, h))
            except Exception:
                img = self._gradient(prompt, w, h)
        else:
            img = self._gradient(prompt, w, h)
        d = ImageDraw.Draw(img, "RGBA")
        d.rectangle([0, 0, w, 64], fill=(0, 0, 0, 110))
        label = "DramaStudio · MOCK 画面" + (f" · 角色参考：{ref_name}" if ref_name else "")
        d.text((20, 18), label, font=_font(26), fill=(255, 255, 255, 230))
        d.rectangle([0, h - 150, w, h], fill=(0, 0, 0, 150))
        desc = prompt[:120]
        line, lines_out = "", []
        for ch in desc:
            if len(line) >= 26:
                lines_out.append(line)
                line = ""
            line += ch
        lines_out.append(line)
        for i, ln in enumerate(lines_out[:3]):
            d.text((20, h - 138 + i * 34), ln, font=_font(24), fill=(255, 255, 255, 235))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def _gradient(self, prompt: str, w: int, h: int) -> Image.Image:
        seed = sum(prompt.encode("utf-8")) or 7
        c1 = ((seed * 37) % 120 + 25, (seed * 61) % 90 + 30, (seed * 17) % 140 + 60)
        c2 = ((seed * 11) % 100 + 15, (seed * 53) % 80 + 20, (seed * 29) % 120 + 40)
        img = Image.new("RGB", (w, h))
        px = img.load()
        for y in range(h):
            t = y / h
            r = int(c1[0] * (1 - t) + c2[0] * t)
            g = int(c1[1] * (1 - t) + c2[1] * t)
            b = int(c1[2] * (1 - t) + c2[2] * t)
            for x in range(0, w, 4):
                for k in range(4):
                    if x + k < w:
                        px[x + k, y] = (r, g, b)
        return img.filter(ImageFilter.GaussianBlur(6))

    # ---------- 生视频 ----------
    def gen_video(self, image: bytes | None, prompt: str, duration: float = 4.0,
                  camera: str = "固定", image_url: str | None = None,
                  ratio: str | None = None, ref_video_url: str | None = None,
                  character_asset_ref: str | None = None) -> bytes:
        duration = min(10.0, max(1.5, float(duration)))
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.png"
            src.write_bytes(image or self.gen_image(prompt))
            out = Path(td) / "out.mp4"
            fade_out = max(0.0, duration - 0.4)
            base = ("scale=1280:720:force_original_aspect_ratio=decrease,"
                    "pad=1280:720:(ow-iw)/2:(oh-ih)/2,format=yuv420p")
            frames = max(2, int(duration * 24))
            zoom = ""
            if camera == "推近":            # 缓慢放大模拟推镜
                zoom = (f",zoompan=z='1+0.15*on/{frames}':d=1:s=1280x720:fps=24")
            elif camera == "拉远":          # 从 1.15 倍缓收回全景
                zoom = (f",zoompan=z='1.15-0.15*on/{frames}':d=1:s=1280x720:fps=24")
            try:
                run_ffmpeg([
                    "-loop", "1", "-i", str(src),
                    "-t", f"{duration:.2f}", "-r", "24",
                    "-vf", (base + zoom +
                            f",fade=t=in:st=0:d=0.4,fade=t=out:st={fade_out:.2f}:d=0.4"),
                    "-c:v", "libx264", "-preset", "veryfast", str(out),
                ], timeout=120)
            except RuntimeError:            # zoompan 在个别环境不兼容时退回淡入淡出
                run_ffmpeg([
                    "-loop", "1", "-i", str(src),
                    "-t", f"{duration:.2f}", "-r", "24",
                    "-vf", (base +
                            f",fade=t=in:st=0:d=0.4,fade=t=out:st={fade_out:.2f}:d=0.4"),
                    "-c:v", "libx264", "-preset", "veryfast", str(out),
                ], timeout=120)
            return out.read_bytes()

    # ---------- TTS ----------
    def tts(self, text: str, voice: str | None = None, emotion: str = "") -> bytes:
        text = (text or "占位配音").strip()
        speed, vib_amt, loud = _EMOTION_FX.get(emotion, (1.0, 0.02, 0.9))
        dur = min(14.0, max(0.8, len(text) * 0.22 / speed))
        rate = 22050
        base_f = 150 + (sum((voice or text).encode("utf-8")) % 160)
        n = int(rate * dur)
        frames = bytearray()
        phase = 0.0
        for i in range(n):
            t = i / rate
            env = min(1.0, t / 0.05, (dur - t) / 0.15)          # 起音/收音包络
            vib = 1 + vib_amt * math.sin(2 * math.pi * (4.5 + 3 * speed) * t)
            f = base_f * vib
            phase += 2 * math.pi * f / rate                     # 连续相位，避免颤音跳变
            wave_ = 0.30 * math.sin(phase)
            wave_ += 0.10 * math.sin(phase * 2)
            frames += struct.pack("<h", int(wave_ * env * 32767 * loud))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))
        return buf.getvalue()

    # ---------- BGM ----------
    def gen_bgm(self, style: str, duration: float) -> bytes:
        root, major, note_len = _BGM_STYLES.get(style, _BGM_STYLES["悬疑"])
        scale = _IONIAN if major else _AEOLIAN
        duration = min(300.0, max(8.0, float(duration)))
        rate = 22050
        n = int(rate * duration)
        # 分解和弦走向：I - V - vi - IV 循环
        prog = [0, 4, 5, 3]
        frames = bytearray()
        for i in range(n):
            t = i / rate
            beat = int(t / note_len)
            chord = prog[(beat // 3) % len(prog)]
            deg = scale[chord % len(scale)]
            # 每拍根音 + 上方三度/五度琶音，音量随拍点衰减
            pos_in_beat = (t % note_len) / note_len
            env = max(0.0, 1.0 - pos_in_beat * 1.6)
            s = 0.0
            for k, mul in enumerate((1.0, 1.26, 1.5)):
                if (beat + k) % 3 == 0 or pos_in_beat < 0.5:
                    f = root * (2 ** (deg / 12)) * mul
                    s += 0.13 * math.sin(2 * math.pi * f * t)
            frames += struct.pack("<h", int(s * env * 32767 * 0.55))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))
        return buf.getvalue()


def _cn_num(s: str) -> int:
    if s.isdigit():
        return int(s)
    table = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    return table.get(s, 1)
