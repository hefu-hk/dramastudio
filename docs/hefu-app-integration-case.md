# Case study: integrating HeFu OAuth and shared-wallet ext billing in a production SaaS

This document explains how DramaStudio (an open-source short-drama preproduction and production SaaS) integrates the HeFu AI Platform's OAuth login and ext model billing. It is written for developers who want to build or port an AI application onto HeFu.

- App integration guide: [hefu.hk/app-integration](https://hefu.hk/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource) (China site: [hefuhui.com/app-integration](https://hefuhui.com/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource))
- API reference: [hefu.hk/docs](https://hefu.hk/docs) · Models & pricing: [hefu.hk/models](https://hefu.hk/models) / [hefu.hk/pricing](https://hefu.hk/pricing)
- 中文版案例拆解：[hefu-app-integration-case.zh-CN.md](hefu-app-integration-case.zh-CN.md)

## 1. Billing and trust model: the app never holds end-user model API keys

DramaStudio separates three execution paths behind one `ModelGateway` interface:

- **Offline / Mock mode**: no OAuth, no API keys. Local mock generators produce placeholder scripts, images, videos, TTS audio and real ffmpeg-composed exports. Useful for CI and evaluation.
- **Self-managed gateway mode**: an instance admin configures their own model provider in global gateway settings.
- **HeFu OAuth users (SaaS production path)**:
  - Users sign in with their HeFu account via OAuth authorization code flow. The backend stores `access_token` and `refresh_token` encrypted with Fernet (`backend/app/token_crypto.py`).
  - All model calls for that user (script, storyboard, image, video, TTS) go to the HeFu **ext API** with **`Authorization: Bearer <that user's OAuth access_token>`** (`backend/app/gateway/ext.py`).
  - Billing happens on the main platform against **the user's own shared wallet**, charged by model tier (`basic`, `standard`, `premium`). There is no local credit balance, no local wallet, and no per-user API key stored by the app.
  - The app's `client_secret` stays on the server, encrypted at rest (`enc:v1:` prefix in `config.json`), and is never sent to the browser.

## 2. OAuth authorization code flow: where things live

| Concern | Code location | Implementation notes |
|---|---|---|
| Scopes | `backend/app/hefu_oauth.py` (`OAUTH_SCOPES`) | `ext_api ext_models:read ext_balance:read ext_usage:read` |
| CSRF state | `backend/app/hefu_oauth.py` (`make_state` / `verify_state`) | HMAC-SHA256 signed, 10-minute expiry, single-use (replay rejected) |
| Authorize redirect | `backend/app/routers/auth.py` (`hefu_authorize`) | 302 to `<main_site_url>/oauth/authorize`. Only allow-listed marketing params (`utm_*`, `gclid`, etc.) are forwarded — arbitrary redirect targets are rejected |
| Callback URI resolution | `backend/app/routers/auth.py` (`redirect_uri_for`) | Loopback hosts (`127.0.0.1`, `localhost`) are built from the request Host for local dev; every other request uses the configured public callback (`public_base_url` + `/api/auth/hefu/callback`) so hostile `Host` headers cannot poison the OAuth redirect |
| Code exchange | `backend/app/hefu_oauth.py` (`exchange_code`) | `POST <api_base_url>/api/v1/oauth/token` with `grant_type=authorization_code` and the exact same `redirect_uri` |
| Refresh rotation | `backend/app/hefu_oauth.py` | Token refresh runs under a global lock so concurrent requests do not race rotating refresh tokens |
| Token encryption | `backend/app/token_crypto.py`, `backend/app/config.py` | Fernet symmetric encryption rooted in `data/secret.key` (never regenerate `secret.key` on an existing deployment — it also signs sessions and config secrets) |
| App session | `backend/app/security.py` | App issues its own HMAC-SHA256 stateless session token (7-day TTL); frontend keeps it in `localStorage` (`ds_token`), never the HeFu token |

### Derived configuration (`backend/app/site_config.py`)

Configure only three origins (in admin gateway settings or `data/config.json`); `get_oauth_config` derives every URL:

- `oauth.main_site_url` (e.g. `https://hefu.hk` or `https://hefuhui.com`) → `authorize_url = <main_site_url>/oauth/authorize`
- `oauth.api_base_url` (e.g. `https://api.hefu.hk` or `https://api.hefuhui.com`) → `token_url`, `ext_base_url`
- `video.public_base_url` (your deployment's public origin) → `redirect_uri = <public_base_url>/api/auth/hefu/callback`

> HeFu OAuth redirect URI allow-lists match **exactly** and cannot be edited after approval. Check scheme (`https`), apex vs `www`, and port before submitting.

## 3. Calling ext endpoints and handling billing errors

`ExtGateway` (`backend/app/gateway/ext.py`):

- Before each call, `valid_access_token(user)` returns a valid OAuth access token (refreshing via the global lock when needed). Requests go to `{ext_base_url}{path}` with `Authorization: Bearer <token>`.
- Endpoints used by DramaStudio:
  - Text / script / storyboard: `POST /chat/completions`
  - Image generation: `POST /images/generations` (supports optional `model` override for A/B selection)
  - Voiceover: `POST /audio/speech`
  - Video submit: `POST /videos/generations`
  - Video poll: `GET /videos/generations/{task_id}`
  - Character virtual assets: `POST /assets/groups`, `POST /assets`, `GET /assets/{id}`
- **402 vs 401 semantics**:
  - `401` (token invalid/revoked or refresh failed): surface a re-authorization prompt to the user; do not hammer the upstream.
  - `402` (billing): parse the upstream `detail` to distinguish a third-party app's daily free-tier cap from insufficient cash wallet balance, and tell the user to top up on the main site. Batch orchestration (`gen_pipeline`) **stops scheduling further media jobs on 402** and keeps what already succeeded instead of failing shot after shot.
- **No silent Mock fallback in live mode**: failed live media calls return real errors. Only TTS has an explicit fallback chain (primary provider → Edge-TTS → error).

## 4. Async jobs and bounded polling (no public callback URL required)

- **Local Job table**: every generation action creates a row in `jobs` (`pending → running → done|failed`), processed by a worker in `backend/app/jobs.py` (atomic claim via UPDATE, semaphore-limited concurrency, running jobs reset to pending on restart, 30-minute watchdog).
- **Progress to browser**: WebSocket push (`/api/jobs/ws`) authenticated by a short-lived 10-minute jobs-only ticket from `/api/auth/ws-ticket` (main session token never goes into a WebSocket URL), plus a 2-second polling fallback in the frontend.
- **Upstream video polling**: ext video generation is asynchronous. DramaStudio submits `POST /videos/generations`, receives a task ID and **actively polls `GET /videos/generations/{task_id}` on a bounded interval**. **No public HTTP callback endpoint is required** — deployments behind NAT only need outbound HTTPS access to the ext API.

## 5. Two production details worth reusing

1. **Billing context is snapshotted at job creation**: `deps.create_job` stores `uid` and `mode` in the job payload at submission time. Switching global mode or revoking OAuth authorization while a job is queued cannot change how it bills; live jobs whose authorization was revoked fail explicitly.
2. **Multi-tenant isolation & signed media URLs**: resource access goes through owner/org membership checks in `routers/deps.py` (`own_project`, `own_episode`, `own_shot`). Removing an org member revokes their access to team projects immediately. Media files are served via 1-hour HMAC-signed URLs (`/api/assets/{id}/file`), and external client review links are time-limited and revocable.

## 6. Try it and connect your own HeFu OAuth app

1. Run locally in Mock mode (`./run.sh`, see README) — zero cost.
2. Register an OAuth app in your HeFu console with exact callback `<your-public-origin>/api/auth/hefu/callback` and scopes `ext_api ext_models:read ext_balance:read ext_usage:read`.
3. In DramaStudio admin settings, fill in `main_site_url`, `api_base_url`, `public_base_url`, `client_id` and `client_secret` (secrets are encrypted on save). Do not reuse DramaStudio's official production OAuth client ID on your own domain — its callback allow-list will reject you.
4. Authorize in a separate browser profile and run a script → storyboard flow, then test a single image or video shot and verify the charge on the main-site account page.
