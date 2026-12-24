# DramaStudio 镜像：python-slim + 无构建前端（静态文件随代码拷入）
FROM python:3.12-slim

# imageio-ffmpeg 自带静态 ffmpeg；Noto CJK 供字幕/标题卡中文渲染（缺字体会变豆腐块）
ARG APT_MIRROR=deb.debian.org
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN if [ "$APT_MIRROR" != "deb.debian.org" ]; then \
      sed -i "s|deb.debian.org|$APT_MIRROR|g" /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get update && apt-get install -y --no-install-recommends tzdata fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend
COPY run.sh .

# 数据目录（SQLite/配置/secret.key/素材/成片）—— compose 里挂宿主卷持久化
ENV DRAMASTUDIO_DATA=/app/data \
    PORT=8300 \
    TZ=Asia/Shanghai \
    PYTHONDONTWRITEBYTECODE=1 \
    XDG_CACHE_HOME=/tmp/.cache
RUN useradd --uid 10001 --user-group --create-home --shell /usr/sbin/nologin dramastudio \
    && mkdir -p /app/data \
    && chown -R dramastudio:dramastudio /app
VOLUME ["/app/data"]

USER dramastudio
EXPOSE 8300

# 直接跑 uvicorn（容器内依赖已装，run.sh 的安装逻辑不重复执行）
CMD ["sh", "-c", "umask 077; exec python3 -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8300"]
