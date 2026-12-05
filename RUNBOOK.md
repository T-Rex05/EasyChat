# EasyChat RUNBOOK（运维手册）

入口与日常开发见 `CLAUDE.md`；本文记录部署开关、能力恢复与升级操作。

## 从微信意见到可升级版本

1. 为目标仓库配置超级代理及验证命令。在微信发 `/开发 <需求及验收条件>`。拿到 Draft PR 后可发 `/返工 <短号> <修改意见>`。任务沿用原分支，维护者在 GitHub 决定何时合并。
2. 在目标仓库将 GitHub Webhook 指向服务的 `/api/superagent/webhook`，选 JSON 并设置与 `EASYCHAT_GITHUB_WEBHOOK_SECRET` 相同的密钥。订阅 Pull requests、Pull request reviews、Issue comments 和 Check runs。自动修复由管理员通过 `PUT /api/superagent/settings` 显式设置 `auto_fix_enabled` 和 `auto_fix_max_rounds`。
3. 本仓库的 CI 监听 main/master。默认分支收到 push 后，后端测试、严格 lint 与前端检查通过，才构建该提交的镜像。CI 在断网的临时容器里测试 Web、Git、研究引擎和账单 PDF 的登录下载。本地可执行 `python docker/verify_candidate.py --image <本地镜像>`。
4. 若要分发镜像，在 GitHub Actions 仓库变量中设置 `EASYCHAT_PUBLISH_CANDIDATE=true` 并允许工作流写入仓库对应的 GHCR 包。成功后从该次 CI 的 Summary 获取 `ghcr.io/组织/仓库@sha256:…`。仓库自身的分支保护负责强制人工评审。
5. 维护者选择升级时，先记录正在运行的镜像摘要、部署配置和密钥。在维护窗口停止写入，对整个 `/app/data` 做一致快照。在部署目录的 `.env` 中将 `EASYCHAT_IMAGE` 设为候选摘要，执行 `docker compose pull easychat`，然后执行 `docker compose up -d --no-build --wait easychat`，检查 `/readyz` 和业务能力。微信回信领取文件需要填写手机可达的 `EASYCHAT_PUBLIC_BASE_URL`。
6. 回退时选择先前验证过的摘要。若代码与当前数据格式不兼容，先隔离现场并核对升级后新增的数据，再决定恢复与旧版本匹配的快照。0042 清理遗忘记录，恢复更早的备份时要重新处理其中仍留存的隐私数据。

### 微信纠正账单月份

已启用超级代理并指向 EasyChat 代码库时，可发 `/修复月报 2026-11 月初一笔交易被算到上月`。月份按北京时间，回放使用合成账单。任务页可核对原版和候选版各自下载的 CSV、每笔明细、金额与文件摘要。原版复现且候选通过目标月和三个留出月份后才进入 Draft PR 发布，维护者决定合并。首次导入时已经保存的历史交易需要单独核对。

可在离线副本复验指定版本，以下命令在控制端仓库运行。退出码 0 表示账本与预期一致，1 表示已取得真实 CSV 并观察到差异，2 表示执行或取证失败。

```powershell
python -m backend.modules.superagent.ledger_replay --workspace <待验的EasyChat检出目录> --month 2026-11 --artifacts-dir <本次证据目录>
```

### Hermes 聊天的工具结果策略

默认 `EASYCHAT_CONTEXT_POLICY=off`。试用时在服务环境或部署目录的 `.env` 设为 `task-aware-v1`，重启服务使配置生效。候选策略用本轮问题选择工具返回中优先呈现的字段，保存在本轮内存中的原文可通过 `context_read` 和 `context_search` 取回。设回 `off` 后重启即可回退。离线对照的复现方法见 [context_budget 评测说明](eval/context_budget/README.md)。

### 微信用 Python 组合账本和研究查询

微信已绑定用户且 `EASYCHAT_HERMES_ENABLED=true` 时，将服务环境中的 `EASYCHAT_CODE_MODE_ENABLED` 设为 `true` 并重启。研究对比还需要 `EASYCHAT_RESEARCH_ENABLED=true` 和两份本人已完成的研究。源码部署需要 Python 3.11 及以上，可运行 `python -m pip install -r docker/requirements-code-mode.txt`。项目镜像已包含固定版本 Monty 及其子进程，无须配置额外容器或挂载 Docker socket。

可以在微信问「把十月和十一月各类支出的差额从大到小排，附两个月金额和统计范围」，或「对比研究 A 和 B，列出 B 新增的原文链接和证据编号」，将 A、B 换成实际任务编号。单次查询可直接调业务工具。涉及多份结果时，Hermes 可以调用 `query_with_code` 写 Python 汇总。执行记录包含实际运行的查询和分析或任务编号。账本分组以流水口径和整数最小货币单位给出，回读以原查询的 `top_n` 为界；研究每份最多返回 100 条证据。覆盖不足的月份、已达到分组上限的查询和截断的研究均应在回答中说明。

能力默认关闭。回退时设 `EASYCHAT_CODE_MODE_ENABLED=false` 并重启；已保存的分析仍可按编号读取。微信开发任务继续用 `/开发 <需求及验收条件>` 进入 Draft PR 流程。

## 近期研究与热榜（2026-11-23 方案）

引擎：`third_party/last30days-cn/`（last30days-cn 4.0.0-cn @
`f560345767af3ff89733d2c2b15714eac6a8f436`，MIT，零修改分发；来源与契约
见该目录 `UPSTREAM.md`）。

### 开关与配置（默认全部关闭/安全值）

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `EASYCHAT_RESEARCH_ENABLED` | false | 控制新采集。关闭后，本人仍可查询已有任务和报告 |
| `EASYCHAT_RESEARCH_CN_ROOT` | 仓库内 `third_party/last30days-cn` | 自定义目录在装配时核对 CLI 版本号。部署者另行核对分发来源及提交 |
| `EASYCHAT_RESEARCH_ALLOWED_SOURCES` | 全部公开来源 | 逗号分隔管理员允许清单（如 `bilibili,toutiao,wechat,baidu`） |
| `EASYCHAT_RESEARCH_RUN_TIMEOUT` | 180 | 单次处理预算（秒）；必须小于队列租约 300s |
| `EASYCHAT_RESEARCH_MAX_CONCURRENT` | 2 | 单机全局并发 |
| `EASYCHAT_RESEARCH_MAX_PER_USER` | 1 | 单用户运行中上限 |
| `EASYCHAT_RESEARCH_DAILY_LIMIT` | 10 | 用户时区自然日受理上限 |

启动告警：worker 启动时校验 `RUN_TIMEOUT+30s < lease(300s)`，不满足会在
日志给出调参指引（发布窗口不足会按可重试失败退回队列）。

### 启用步骤

1. 镜像确认：`python third_party/last30days-cn/scripts/last30days.py --version`
   输出 `last30days-cn 4.0.0-cn`（Dockerfile 构建期已强制校验）。
2. 设置 `EASYCHAT_RESEARCH_ENABLED=true`（来源清单与限额按需）。
3. 启动自动应用研究相关的 0039–0041 迁移，分别创建任务、增加定时研究配置和固定回信来源。
4. 默认使用公开来源和 `--no-browser`。百度、B站、抖音、今日头条、微博和知乎使用各自的公开榜单接口。主题搜索使用另一组接口，各平台的登录要求和可用性以本次来源状态为准。

### 从微信看热点

- 发 `/热榜`，采集部署允许的榜单。发 `/热榜 来源=百度,知乎 人工智能`，只在选中平台各自返回的前 20 条标题里查找连续的“人工智能”。英文字母忽略大小写。可在「提醒」创建同条件的定时热榜。
- 回执列出采集时间、来源覆盖和带证据编号的摘要。配置手机可达的 `EASYCHAT_PUBLIC_BASE_URL` 后，「详情」链接直接打开本人这次任务。也可发 `/研究状态 <任务编号>`。
- 在收到推送的微信私聊里，直接问「第三点怎么回事？有原文吗？」即可。例如 `3. [4]` 表示这期摘要的第三个热点，对应原报告的第四条证据。追问旧推送时可以长按引用，或在问题里带上那期的 `res_…` 任务号。如果两期的末段文字完全相同，引用含标题和任务号的首段就能区分。助手可从当期报告核对分榜名次、摘录和可用链接。
- 跨平台热点沿用引擎按标题相似度形成的分组。点证据编号可核对原始标题和各榜名次。热度数字由各平台定义，名次按原榜保留。报告记录的采集时间指快照抓取完成的时刻。
- 本地联网冒烟可运行 `python -m pytest tests/integration/test_hot_boards_live.py -q -s`。它使用临时 SQLite 和合成微信入站，真实读取公开榜单，核对微信待发回执及本人的 HTTP 报告。

### 故障与恢复

- **任务卡 queued**：查看 jobs 表 `kind='research.collect'`；租约过期由
  `recover_expired_leases` 自动回收重试（max_attempts=2）。
- **任务 failed（schema_incompatible）**：上游引擎输出形态变化——核对
  `third_party/last30days-cn/UPSTREAM.md` 契约记录与失败信息，升级引擎
  属供应链变更：换固定提交 → 重跑 `tests/research`（含真实 fixture）→
  交付记录说明版本差异。
- **来源状态**见任务详情的 `coverage.sources`。请求成功且筛选无命中记为 `empty`。部分榜源失败时保留其他来源的结果和错误原因。全数失败记为 `sources_all_failed`。来自微信的热榜任务在最终失败后向仍有效的原绑定发回执。
- **取消**：queued 立即取消；running 写 cancel_requested，runner 观察
  后树杀子进程（Windows taskkill /T /F、POSIX 进程组），任务收敛
  cancelled。服务 shutdown 也会清理在管子进程。

### 升级引擎（供应链变更，需人工评审）

上游升级 = 更换 `third_party/last30days-cn` 固定提交 + 更新
`UPSTREAM.md` + 重跑 `tests/research`（真实采集 fixture 对比）+ 本文件
版本号。海外原版桥接（第二阶段）另行装配 `LAST30DAYS_UPSTREAM`，凭据
走 AES-GCM，不进环境白名单。

## 命令审批与工作区边界（2026-12-05）

服务端的 run 默认没有人可以回答「是否允许」。需确认的命令分三类：内核的危险命令检测标记的、引用了会话工作区之外位置的（用户目录、父目录、工作区外的绝对路径）、要求提权的。无人值守的 run（微信、定时、记忆、演化、超级代理）遇到这三类命令一律拒绝，模型会收到说明并被告知不要换写法绕过。

Web 聊天默认同样拒绝。把服务环境中的 `EASYCHAT_EXEC_APPROVAL_ENABLED` 设为 `true` 并重启后，Web run 遇到需确认的命令会在页面弹出审批卡片，由本人选择允许本次或拒绝；超过 `EASYCHAT_EXEC_APPROVAL_TIMEOUT` 秒（默认 120，可设 10–900）没有答复即拒绝。决议只对发起请求的本人、本人的该会话有效，「允许会话」只在本轮运行内有效，且只对同类调用生效（终端命令、文件读取、文件写入分别计帐）。

边界守卫默认开启。部署依赖工作区之外的绝对路径（例如固定的工具链目录）时，用 `EASYCHAT_TERMINAL_TRUSTED_ROOTS` 声明这些目录。确需恢复旧行为时设 `EASYCHAT_TERMINAL_BOUNDARY=off` 并重启，启动日志会以 WARNING 记录这次关闭。

边界守卫分两层：终端守卫只检查命令文本里的路径线索，file 工具守卫（read_file/write_file/patch/search_files）对结构化 path 参数做确定性判定（写仅限工作区，读可加可信根）。两者都不是沙箱：经变量间接引用的路径与由解释器发起的文件访问（python -c / 脚本内 IO）不在覆盖范围内。符号链接与 junction 在判定时按真实指向解析，工作区内的链接指到外部时按外部处理。

## 其他能力

- 微信账单 PDF 使用登录后领取的链接。设置 `EASYCHAT_PDF_ENABLED=true` 和手机可访问的 `EASYCHAT_PUBLIC_BASE_URL`。原生附件投递属于单独的渠道能力。
- 语音/邮件/渠道等开关见 `backend/platform/settings.py` 注释与
  `docs/architecture/operations.md`。
