# DramaStudio (合富剧创)

[![tests](https://github.com/hefu-hk/dramastudio/actions/workflows/test.yml/badge.svg)](https://github.com/hefu-hk/dramastudio/actions/workflows/test.yml)

**Open-source AI short-drama preproduction & production studio — and a production reference implementation of the HeFu AI Platform OAuth + shared-wallet ext billing integration.**

- Live SaaS (global, English default): [drama.hefu.hk](https://drama.hefu.hk/home.html?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource)
- Live SaaS (China, Chinese default): [drama.hefuhui.com](https://drama.hefuhui.com/home.html?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource)
- Build your own AI app on HeFu (OAuth / ext / shared wallet): [hefu.hk/app-integration](https://hefu.hk/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource) · [CN: hefuhui.com/app-integration](https://hefuhui.com/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource)

## Why this repository exists

Two audiences:

1. **Developers building AI SaaS / tools on HeFu.** DramaStudio is a complete, production-running example of integrating HeFu's app platform: OAuth authorization code flow with one-time CSRF state, encrypted token storage and serialized refresh-token rotation, per-user ext model calls billed from the end user's own shared wallet (tiered `basic` / `standard` / `premium`), job-based video generation with bounded polling (job ID + polling, no callback required), and `402` quota/balance handling. See [docs/hefu-app-integration-case.md](docs/hefu-app-integration-case.md) for a code-level walkthrough.
2. **Short-drama studios, localization teams and self-hosters.** A full pipeline from idea/script to reviewable storyboard, shot review, media generation and composed MP4/subtitle/asset exports — with a built-in Mock gateway so you can run and test the entire product offline at zero cost.

> Scope & honesty: AI outputs are reviewable first drafts that need human editorial review. DramaStudio does not claim one-click broadcast-ready or guaranteed ad-performance quality.

## What it does

- **Scripts & localization**: script and copy generation in Chinese, English, Japanese and Korean; episodic outlines with version history; preset story structures.
- **Editable storyboards & subjects**: shot size, camera movement, visual prompt, dialogue, video prompt and subject links per shot. Reusable subject library (characters / scenes / props) with reference images; regenerate a single shot instead of a whole episode.
- **Team review + no-login client approval**: shot-by-shot comments for organization members, and **expiring, revocable review links** that let external clients view enabled shots (visuals + voiceover) and submit pass/change feedback **without creating an account**.
- **Media & video modes**: text-to-image, image-to-video (`i2v` with public-URL first frame), text-to-video (`t2v`), and motion reference (`motion`); explicit `i2v` errors rather than silent fallback.
- **Compose & delivery**: local ffmpeg composition at 9:16 / 16:9 / 1:1 with burned-in subtitles (character names), intro/outro cards, loudness normalization (-14 LUFS) and an optional AI-generated label; export MP4, ZIP asset packs, SRT / VTT / CSV. `compose` is local and consumes no model quota.
- **Multi-tenant & deployment**: personal vs organization projects, organization roles (owner / admin / member), platform admin metadata governance, and a `private_connected` deployment profile with admin-managed local accounts and a customer model gateway.

## Architecture

```mermaid
flowchart LR
  U[Creator / Team] --> SPA[Frontend: vanilla ES modules SPA<br/>hash router + i18n zh/en/ja/ko + PWA]
  C[External Client] --> RL[Public review link<br/>expiring, revocable, no login]
  SPA --> API[FastAPI backend<br/>15+ routers, owner/org checks]
  RL --> API
  API --> J[(SQLite Job table<br/>pending → running → done/failed)]
  W[Job worker] --> J
  W --> SVC[services/: script / storyboard /<br/>media / compose / pipeline]
  SVC --> GW[ModelGateway abstraction]
  GW --> MOCK[MockGateway<br/>offline placeholder media]
  GW --> EXT[ExtGateway<br/>HeFu ext endpoints + user OAuth token]
  EXT --> HF[HeFu main platform<br/>OAuth + shared wallet billing]
  SVC --> FF[Local ffmpeg + edge-tts fallback]
```

Backend: FastAPI, SQLAlchemy 2.0, SQLite (PostgreSQL supported via `DATABASE_URL`), httpx, Pillow, imageio-ffmpeg, edge-tts. Frontend: native ES modules (no Node/npm build step).

## Quick start (offline Mock, zero keys)

```bash
# Requires Python 3.10+
./run.sh
# Open http://localhost:8300 (Mock mode works without HeFu OAuth; ops login at #/ops-login)
```

Or with Docker:

```bash
cp .env.example .env
# Edit .env: set DRAMASTUDIO_ADMIN and DRAMASTUDIO_ADMIN_PASSWORD
docker compose up -d --build
```

**Note on upload antivirus:** `docker-compose.yml` defaults `UPLOAD_AV_REQUIRED=true` and expects a reachable ClamAV daemon (`CLAMD_HOST` / `CLAMD_PORT`, default `host.docker.internal:3310`). For isolated local development without ClamAV you may set `UPLOAD_AV_REQUIRED=false` in `.env`; keep it `true` for any internet-facing deployment.

**Data & secrets:** all runtime state (`data/app.db`, `data/config.json`, `data/secret.key`, uploaded and generated media) lives under `data/`, which is git-ignored. Never delete or regenerate `data/secret.key` on an existing deployment — it signs sessions and encrypts configuration secrets.

**Known dependency advisory:** `pip-audit` flags Pillow (`CVE-2026-137940`, no upstream fix version at time of release). DramaStudio does not call Pillow's `ImageMath` module (the affected surface), and tracks upstream releases for upgrades. Upload antivirus and non-root, read-only-container settings are enabled by default.

## Connecting to the HeFu main platform (应用接入)

1. Register an OAuth application in your HeFu console ([app-integration guide](https://hefu.hk/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource)). Set its redirect URI to exactly `<public_base_url>/api/auth/hefu/callback` — HeFu matches redirect URIs exactly and they cannot be changed after approval.
2. Request scopes: `ext_api ext_models:read ext_balance:read ext_usage:read`.
3. In DramaStudio admin gateway settings (or `data/config.json` `oauth` / `video` sections), set:
   - `oauth.main_site_url` (e.g. `https://hefu.hk` or `https://hefuhui.com`)
   - `oauth.api_base_url` (e.g. `https://api.hefu.hk` or `https://api.hefuhui.com`)
   - `video.public_base_url` (this deployment's public origin, used for OAuth redirect, SEO and i2v public media URLs)
   - OAuth `client_id` and `client_secret` (`client_secret` is stored Fernet-encrypted as `enc:v1:...`)
4. Users log in via HeFu OAuth. Their chat / image / video / TTS tasks route through `ExtGateway` (`gateway/ext.py`) using their own OAuth access token and bill their HeFu wallet by tier (`basic` / `standard` / `premium`). No local credits or local wallet exist.

## Code map for HeFu app integration

| Concern | File | What to look at |
|---|---|---|
| OAuth state, scopes, token exchange & refresh lock | `backend/app/hefu_oauth.py` | HMAC one-time state (10 min TTL), `exchange_code`, `refresh` under a global lock |
| OAuth endpoints & session issuance | `backend/app/routers/auth.py` | `/hefu/authorize`, `/hefu/callback`, `redirect_uri_for` (localhost by Host, otherwise configured public origin), `/api/auth/ws-ticket` |
| Site-origin & URL derivation | `backend/app/site_config.py` | Unified `main_site_url` / `api_base_url` / `public_base_url` and callback derivation |
| Encrypted secret storage | `backend/app/config.py`, `token_crypto.py` | `enc:v1:` Fernet encryption for `client_secret`, API keys, OAuth tokens |
| Model gateway abstraction & routing | `backend/app/gateway/__init__.py` | `ModelGateway` interface, Mock vs platform vs user-bound ExtGateway |
| HeFu ext calls (user wallet billing) | `backend/app/gateway/ext.py` | Bearer user token on `/chat/completions`, `/images/generations`, `/videos/generations` (+ bounded polling), `/audio/speech`, `/assets` |
| Async jobs & bounded polling | `backend/app/jobs.py`, `routers/jobs.py` | Job state machine, semaphore-bounded worker pool, WS notifications + client polling |

Full walkthrough: **[docs/hefu-app-integration-case.md](docs/hefu-app-integration-case.md)** ([中文详版](docs/hefu-app-integration-case.zh-CN.md)).

## Tests

```bash
python3 -m pytest tests/ -q
```

All tests run offline against the Mock gateway (no API keys, no external network calls, temp `DRAMASTUDIO_DATA`).

## License

Apache License 2.0. See [LICENSE](LICENSE). The code license does not grant rights to the HeFu / 合富宝 brand names or logos; self-hosted deployments should configure their own branding and their own OAuth client credentials. Built-in sample assets under `frontend/samples/` are provided under the same repository license for demo/testing use.

---

## 中文说明

**合富剧创（DramaStudio）** 是一套开源的短剧前期制作与生产工作台：创意/剧本 → 可编辑分镜 → 团队逐镜评论与**客户免登录审阅链接** → 按需生图/生视频/配音 → 本地 ffmpeg 合成导出（9:16 / 16:9 / 1:1，字幕烧制、响度归一、AI 生成标识）。

它同时是合富宝 AI 平台**应用接入（OAuth + 用户共享钱包 ext 按量计费）的生产级参考案例**：完整演示了授权码登录、令牌加密落库与刷新锁、用户本人钱包按 tier 结算、视频任务有界轮询（无需回调）、402 额度与余额不足处理。接入拆解详见 **[docs/hefu-app-integration-case.md](docs/hefu-app-integration-case.md)**。

### 本地体验（Mock 离线模式，不需要任何 Key）

```bash
./run.sh
# 浏览器打开 http://localhost:8300
```

Mock 模式用本地占位媒体跑通全流程（合成、字幕、导出均为真实 ffmpeg 产物）。接主站 OAuth 后真实媒体生成按用户主站钱包实际用量计费，**AI 生成需用户主动提交，不承诺直接投流品质**。

### 接入主站与在线体验

- 在线体验（海外/英文默认）：https://drama.hefu.hk
- 在线体验（国内/中文默认）：https://drama.hefuhui.com
- 主站应用接入文档：https://hefu.hk/app-integration （CN：https://hefuhui.com/app-integration ）
- 部署与 ClamAV 上传杀毒说明、环境变量见上文英文段落及 `.env.example`。请勿把 `.env` 或 `data/` 提交到 Git。
