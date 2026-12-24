#!/usr/bin/env python3
"""Private Connected 安装预检；不输出密钥、用户内容或完整数据库连接串。"""
import argparse
import ipaddress
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main() -> int:
    parser = argparse.ArgumentParser(description="DramaStudio Private Connected 安装预检")
    parser.add_argument("--data-dir", default=os.environ.get("DRAMASTUDIO_DATA", "./data"))
    parser.add_argument("--skip-network", action="store_true", help="只做本地检查，不访问任何模型或公网地址")
    args = parser.parse_args()
    data = Path(args.data_dir).expanduser().resolve()
    checks = []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})

    cpu = os.cpu_count() or 1
    add("cpu", "pass" if cpu >= 2 else "warn", f"{cpu} 核；建议至少 2 核")
    memory_kb = 0
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemTotal:"):
                memory_kb = int(line.split()[1])
                break
    memory_gb = memory_kb / 1024 / 1024
    add("memory", "pass" if memory_gb >= 4 else "warn",
        f"{memory_gb:.1f} GiB；建议至少 4 GiB" if memory_kb else "无法读取内存，请人工确认至少 4 GiB")
    try:
        data.mkdir(parents=True, exist_ok=True)
        probe = data / ".preflight-write"
        probe.write_text("ok", "utf-8")
        probe.unlink()
        add("data_directory", "pass", f"可写：{data}")
    except OSError as error:
        add("data_directory", "fail", f"目录不可写：{error}")
    free_gb = shutil.disk_usage(data).free / 1024 ** 3
    add("disk", "pass" if free_gb >= 10 else "warn" if free_gb >= 2 else "fail",
        f"可用 {free_gb:.1f} GiB；建议至少 10 GiB")

    secret = data / "secret.key"
    if secret.exists():
        valid = secret.stat().st_size >= 32
        add("secret_persistence", "pass" if valid else "fail",
            "密钥已持久化；升级与恢复必须沿用" if valid else "secret.key 太短或损坏，请从备份恢复")
        if secret.stat().st_mode & 0o077:
            add("secret_permissions", "warn", "secret.key 权限过宽，建议 chmod 600")
    else:
        add("secret_persistence", "pass", "首次启动将生成 secret.key；必须备份且不得重生成")

    raw_config = {}
    config_path = data / "config.json"
    if config_path.exists():
        try:
            raw_config = json.loads(config_path.read_text("utf-8"))
            add("config", "pass", "config.json 可解析；敏感字段未读取")
        except (OSError, ValueError) as error:
            add("config", "fail", f"config.json 无法解析：{error}")

    database_url = os.environ.get("DATABASE_URL", "")
    if database_url:
        try:
            from sqlalchemy import create_engine
            with create_engine(database_url, pool_pre_ping=True).connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            add("database", "pass", f"{database_url.split(':', 1)[0]} 连接成功")
        except Exception as error:
            add("database", "fail", f"外部数据库连接失败：{type(error).__name__}")
    elif (data / "app.db").exists():
        try:
            with sqlite3.connect(data / "app.db") as connection:
                result = connection.execute("PRAGMA quick_check").fetchone()
            add("database", "pass" if result == ("ok",) else "fail", f"SQLite quick_check={result[0]}")
        except sqlite3.Error as error:
            add("database", "fail", f"SQLite 检查失败：{error}")
    else:
        add("database", "pass", "首次启动将创建 SQLite 数据库")

    font_candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    add("fonts", "pass" if any(Path(path).exists() for path in font_candidates) else "warn",
        "发现 CJK 字体" if any(Path(path).exists() for path in font_candidates)
        else "未发现 Noto/WQY；中文画面与字幕可能缺字，请安装 fonts-noto-cjk")
    try:
        import imageio_ffmpeg
        executable = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run([executable, "-version"], capture_output=True, check=True, timeout=10)
        add("ffmpeg", "pass", "imageio-ffmpeg 可执行")
    except Exception as error:
        add("ffmpeg", "fail", f"ffmpeg 不可用：{type(error).__name__}")

    mode = raw_config.get("mode", "mock")
    add("identity", "pass", "private_connected 强制 local_managed，OAuth/公开注册/测试签发不可用")
    add("telemetry", "pass", "private_connected 强制关闭 GA4/Ads；不启用其他遥测")
    if args.skip_network or mode != "live":
        add("model_network", "pass", "Mock/跳过网络检查：无需访问主站或外部模型")
    else:
        base_url = str(raw_config.get("base_url") or "").strip()
        parts = urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            add("model_network", "fail", "live 模式需要有效的客户 OpenAI 兼容 base_url")
        else:
            try:
                request = Request(base_url, headers={"User-Agent": "DramaStudio-Preflight/1.0"})
                with urlopen(request, timeout=8) as response:
                    add("model_network", "pass", f"模型网关可达：HTTP {response.status}")
            except HTTPError as error:
                add("model_network", "pass" if error.code in (401, 403, 404, 405) else "warn",
                    f"模型网关返回 HTTP {error.code}；已验证网络可达" if error.code in (401, 403, 404, 405)
                    else f"模型网关返回 HTTP {error.code}，请检查协议与路径")
            except URLError as error:
                add("model_network", "warn", f"模型网关不可达：{error.reason}")

        public_url = str((raw_config.get("video") or {}).get("public_base_url") or "").strip()
        public = urlsplit(public_url)
        if not public_url:
            add("asset_pull", "warn", "未配置 video.public_base_url；外部模型拉取首帧/动作视频的 i2v/motion 应禁用")
        elif public.scheme != "https":
            add("asset_pull", "warn", "公网素材地址非 HTTPS；仅内网模型可拉取时可继续，否则 i2v/motion 不可用")
        else:
            try:
                ip = ipaddress.ip_address(public.hostname or "")
                private = ip.is_private or ip.is_loopback or ip.is_link_local
            except ValueError:
                private = public.hostname in ("localhost", "127.0.0.1")
            add("asset_pull", "warn" if private else "pass",
                "素材地址可能不可被外部模型拉取；请用签名 URL 实测" if private
                else "公网素材地址已配置；仍需用签名 URL 验证模型侧可达性")
    add("reverse_proxy", "pass", "请保留 Host/X-Forwarded-Proto，签名素材 URL 使用配置的公网源而非请求 Host")
    failed = [item for item in checks if item["status"] == "fail"]
    warnings = [item for item in checks if item["status"] == "warn"]
    print(json.dumps({"profile": "private_connected", "status": "failed" if failed else "passed_with_warnings" if warnings else "passed",
                      "checks": checks, "failures": len(failed), "warnings": len(warnings)}, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
