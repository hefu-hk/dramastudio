# 合富宝应用接入生产案例拆解：DramaStudio 如何接入 OAuth 与共享钱包计费

> 面向开发者：本文拆解合富剧创（DramaStudio）作为一个**真实上线运行**的第三方应用，如何接入合富宝（HeFu AI Platform）的账号授权（OAuth）与 ext 按量计费（用户共享钱包），并说明哪些代码可以直接复用到你自己的 SaaS / AI 工具中。

- 主站应用接入总文档：[hefu.hk/app-integration](https://hefu.hk/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource)（中国站：[hefuhui.com/app-integration](https://hefuhui.com/app-integration?utm_source=github&utm_medium=referral&utm_campaign=drama-opensource)）
- 接口参考：[hefu.hk/docs](https://hefu.hk/docs) · 模型与价格：[hefu.hk/models](https://hefu.hk/models) / [hefu.hk/pricing](https://hefu.hk/pricing)

## 1. 整体模型：应用不碰模型 Key，用户授权后按本人钱包计费

DramaStudio 对接入合富宝的架构做了明确切分：

- **普通本地/私有化模式（Mock 或平台自有网关）**：不配 OAuth 时可用 Mock 网关离线跑全流程；或管理员在全局网关设置中配置自有模型渠道。
- **合富宝 OAuth 用户（SaaS 正式模式）**：
  - 用户在合富宝主站完成 OAuth 授权，DramaStudio 后端拿到 `access_token` / `refresh_token`（Fernet 加密落库）。
  - 用户的剧本、生图、生视频、配音等模型调用统一走 **ext 端点**（`https://api.hefu.hk/api/v1/ext` 或中国站 `https://api.hefuhui.com/api/v1/ext`，由站点配置自动派生），请求头为 **`Authorization: Bearer <该用户 OAuth access_token>`**。
  - 计费直接发生在主站**该用户本人的共享钱包**，按任务档位 `tier`（`basic` / `standard` / `premium`）结算。应用本地**没有积分、没有本地钱包、不保存用户模型 API Key**。
  - 应用自己在配置里保存的 OAuth `client_secret` 仅用于服务端换 token，绝不暴露给浏览器。

## 2. OAuth 授权码登录：代码地图与安全细节

| 环节 | 代码位置 | 说明 |
|---|---|---|
| Scope 常量 | `backend/app/hefu_oauth.py`（`OAUTH_SCOPES`） | `ext_api ext_models:read ext_balance:read ext_usage:read` |
| state 生成与一次性校验 | `backend/app/hefu_oauth.py`（`make_state` / `verify_state`） | HMAC-SHA256 签名 + 10 分钟有效期，消费后即失效防 CSRF 重放 |
| 发起授权与参数透传 | `backend/app/routers/auth.py`（`hefu_authorize`） | 302 到 `{main_site_url}/oauth/authorize`；仅透传白名单营销参数（`utm_*`、`gclid` 等），不透传任意回跳地址 |
| 回调地址计算 | `backend/app/routers/auth.py`（`redirect_uri_for`） | 仅 `127.0.0.1` / `localhost` 按请求 Host 构造（方便本机调试）；其余一律使用配置的本站公开地址（`public_base_url`）派生，防 Host 头注入污染回调地址 |
| 授权码换 token | `backend/app/hefu_oauth.py`（`exchange_code`） | `POST {api_base_url}/api/v1/oauth/token`，`grant_type=authorization_code`；回调 `redirect_uri` 必须与发起时严格一致 |
| 刷新锁与令牌轮换 | `backend/app/hefu_oauth.py`（refresh 函数，全局锁串行） | refresh_token 轮换并发会互踩，因此用进程内全局锁串行刷新 |
| 令牌加密落库 | `backend/app/token_crypto.py`、`backend/app/config.py` | 主站 OAuth 令牌与 `client_secret` 均以 Fernet 加密存储；根密钥为 `data/secret.key`（绝不可删除或重生成） |
| 登录后站内会话 | `backend/app/security.py` | 签发本站 HMAC-SHA256 无状态会话 token（7 天），前端存 localStorage；与主站令牌完全隔离 |

### 配置项（统一派生，`backend/app/site_config.py`）

只需要配三个源地址，其余 URL 全部自动派生（`get_oauth_config`）：

- `oauth.main_site_url`：主站源（如 `https://hefu.hk`）→ 派生 `authorize_url = <main_site_url>/oauth/authorize`
- `oauth.api_base_url`：应用接入 API 源（如 `https://api.hefu.hk`）→ 派生 `token_url`、`ext_base_url`
- `video.public_base_url`：本应用公开源（如 `https://drama.hefu.hk`）→ 派生 `redirect_uri = <public_base_url>/api/auth/hefu/callback`

> 主站 OAuth 回调白名单是**精确匹配且审批后不可改**的，注册应用时务必核对协议（http/https）与域名（裸域与 www 不同）。

## 3. ext 模型调用与共享钱包计费

核心封装在 `backend/app/gateway/ext.py`（`ExtGateway`）：

- **统一 Bearer 用户令牌**：`_request()` 每次先调 `valid_access_token(user)` 获取（必要时自动刷新）有效的用户 access_token，再请求 `{ext_base_url}{path}`。
- **实际使用的 ext 接口**：
  - 文本/剧本/分镜：`POST /chat/completions`
  - 生图：`POST /images/generations`（支持模型覆盖参数用于 A/B 选优）
  - 配音：`POST /audio/speech`
  - 生视频提交：`POST /videos/generations`
  - 生视频查询：`GET /videos/generations/{task_id}`
  - 角色虚拟素材：`POST /assets/groups`、`POST /assets`、`GET /assets/{id}`
- **档位与计费**：实例化时根据用户选择的 `tier`（`basic` / `standard` / `premium`）写入请求参数，主站按 tier 从用户共享钱包扣费。
- **401 与 402 语义分离**：
  - `401`：授权过期/被撤销/刷新失败 → 前端提示用户重新授权登录（见 `backend/app/gateway/ext.py` 错误处理），不静默重试打爆上游。
  - `402`：额度或余额不足 → 解析主站返回的 `detail`（区分“第三方应用赠送额度当日上限”与“现金余额不足”），明确提示用户去主站充值；批量流水线（`gen_pipeline`）遇 402 立即停止后续媒体调度、保留已生成结果，不逐镜重复扣费重试。
- **不静默降级**：live 模式失败不会偷偷改用 Mock 图片/视频糊弄用户（仅配音有明确链：主 provider → Edge-TTS → 报错）。

## 4. 异步任务与视频协议：Job ID + 有界主动轮询

- **应用侧任务表**：所有生成动作（剧本/分镜/图/视频/配音/合成/一键成片）都写进本地 `jobs` 表（`pending → running → done|failed`），由 `backend/app/jobs.py` 的后台 worker 认领执行（原子 UPDATE 认领、asyncio 信号量限并发默认 2、重启时把 running 重置为 pending、30 分钟看门狗防挂死）。
- **进度推送**：状态变化经 WebSocket（`/api/jobs/ws`，使用 `/api/auth/ws-ticket` 签发的 10 分钟 jobs 专用票据，主会话 token 不进 URL）推送，前端同时保留 2 秒轮询兜底。
- **上游视频轮询**：ext 生视频是异步任务——**提交拿 task_id，然后有界间隔主动轮询 `GET /videos/generations/{task_id}`，不需要公网回调地址（callback）**。这避免了内网/NAT 部署时收不到回调的问题，只需部署机能访问公网 ext API 即可。

## 5. 附带两个值得参考的工程点

1. **任务提交时固定计费上下文**：`deps.create_job` 在创建 Job 时把 `uid` 与 `mode` 快照写进 payload。任务排队期间用户切换模式或撤销授权，不会串改计费路径；LIVE 任务授权已撤销则明确失败。
2. **多租户与数据隔离**：资源访问统一经 `routers/deps.py` 的属主/组织成员校验（`own_project` / `own_episode` / `own_shot` 等）；组织移除成员后其立即失去团队项目访问权；素材直链使用 1 小时 HMAC 签名 URL（`/api/assets/{id}/file`），免登录审阅链接限时且可随时撤销。

## 6. 跑起来并接入你自己的主站应用

1. 按 README 用 Mock 模式本地启动（零成本离线跑通）；
2. 到 [合富宝应用接入控制台](https://hefu.hk/app-integration) 注册 OAuth 应用、配置精确回调地址 `<你的域名>/api/auth/hefu/callback`、申请上述 4 个 scope；
3. 在本站后台网关设置填入 `main_site_url` / `api_base_url` / `public_base_url` / `client_id` / `client_secret`（保存后密钥自动 Fernet 加密落盘）；
4. 用另一个浏览器会话走一次 OAuth 授权，跑一集“剧本 → 分镜文本”（文本生成成本低），再在确认后按需测试单镜生图/生视频，在主站账户页核对钱包扣费记录。

> 许可说明：本仓库采用 Apache-2.0 开源。若你的应用也基于本代码改造接入合富宝，请在你的部署中如实配置自己的 `client_id` 与回调域名，不要复用 DramaStudio 官方在线站的 OAuth 客户端标识（浏览器侧公开的 client_id 也无法通过 redirect_uri 白名单校验）。
