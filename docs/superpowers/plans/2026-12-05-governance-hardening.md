# EasyChat 治理加固 · 实施规格（交接版；T0–T9 已落地）

| 项 | 内容 |
|---|---|
| 版本 | v2 · 2026-12-05（替换同日的简版方案） |
| 状态 | **T0–T9 已全部落地到仓库工作区（2026-12-05），未提交**。落地方式与实测结果见下面的「落地记录」；§4–§7 保留为设计说明与验收依据 |
| 验证状态 | 两段验证，都在 Windows 上。① **落地前**：本文代码先在仓库工作区的沙箱副本里完整实跑——18 组「现状 → 目标」锚点逐字命中；全量维护套件 **`1793 passed, 2 skipped`**（基线 1637 + 新增 156）；真实 `run_startup` 冒烟通过；严格 lint 与改动文件的 lint 全过。② **落地后**：应用到真实仓库后重跑，全量同为 `1793 passed, 2 skipped`，冒烟与 lint 结果一致。没有验证到的范围列在 §9.3 末尾 |
| 读者 | 需要了解这组改动怎么来、怎么验收的工程师。不需要读过上游分析，本文自足 |
| 上游 | ArcheScientist 0.4.63 逆向（`E:\rea\Scientist`，文档 03/04/05 与 `out/restored/`） |
| 动手前必读 | `AGENTS.md`、`CLAUDE.md`（仓库硬约束），然后本文 §2、§3 |

### 落地记录（2026-12-05）

- **怎么落的**：T1–T8 用 `spec_apply_real.py` 应用。它与沙箱验证用的 `spec_apply.py` 是同一套编辑逻辑，只是逐文件保留原有换行符与 BOM。写入前先干跑：26 个文件的计算结果与跑过全量测试的沙箱逐字一致，每个锚点在真实文件里恰好命中一次，然后才写。T9 的六个文档用同样方式从本文提取文本块写入，没有重新手打。
- **没做的事**：没有 `git commit` / `push` / `reset` / `stash` / `clean`，没有暂存。只执行过 `git stash create` 生成一个还原点对象（`df4077b9`；不动工作区、索引与 stash 列表）。改动前的文件另有备份与回退步骤：`E:\rea\Scientist\out\easychat_pre_apply_backup\`（17 个代码与测试文件的原件；`t9_docs/` 下是 6 个文档改动前的内容，其中三个不在任何 git 对象里）。
- **改动范围**：相对还原点，被修改的跟踪文件 20 个（17 个代码与测试，加 `AGENTS.md`、`docker/.env.example`、`docker/docker-compose.yml`）。`CLAUDE.md`（被 `.gitignore` 忽略）、`RUNBOOK.md`、`docs/错误案例集.md` 本来就是未跟踪文件，已写入新内容。新增未跟踪文件 12 个：本文、T0 的 2 个、T1–T8 的 9 个。工作区里其余在途改动（§2.1）没有被碰。
- **迁移编号**：`0044` 已被本工作占用，后续新迁移从 `0045` 起编。

| 检查（在 `E:\PythonCode\EasyChat` 下实际运行） | 结果 | 退出码 |
|---|---|---|
| `python -m pytest tests/contracts/test_approvals.py tests/contracts/test_boundary.py tests/contracts/test_terminal_boundary.py tests/contracts/test_runtime.py tests/contracts/test_exec_approval.py tests/contracts/test_execution_settings.py -q -p no:cacheprovider` | 162 passed | 0 |
| `python -m pytest tests/superagent tests/storage tests/architecture -q -p no:cacheprovider` | 157 passed | 0 |
| ruff · 严格命令（§8 第 2 步） | `All checks passed!` | 0 |
| ruff · 改动文件（§8 第 3 步） | `All checks passed!` | 0 |
| ruff · 全库命令 | `Found 514 errors`，与基线相同，无新增 | 1（基线即如此） |
| 真实 `run_startup` 冒烟（启用 Hermes 与审批，临时数据目录） | `SMOKE OK`：闸门已构造、assistant 共享、守卫已装到内核、无人值守立即拒绝、关闭后 Web 请求立即拒绝 | 0 |
| `python -m pytest tests -q -m "not integration and not resources" -p no:cacheprovider` | **`1793 passed, 2 skipped, 17 deselected in 727.39s`** | 0 |

2 个 skipped 是既有的 `tests/test_code_executor.py:299` 与 `:431`（「无限循环测试可能导致挂起，暂跳过」），不是本轮引入。附录 B 的自检清单逐条成立。

§8 的人工冒烟（浏览器里走 7 步）**未做**。浏览器端到端、Linux/CI、真实 GitHub 推送下 ⓪ 的影响仍未验证，见 §9.3。

### 二轮融合与复核修复（2026-12-05 下午）

一轮落地后，另一会话对照 AllyNext 逆向（`E:\rea\allynext`，文档 06）在同一个工作区叠了两块改动（§9.3/§9.4 的「文件工具」行随之销账）：**文件工具边界守卫**（`backend/runtime/boundary.py` 加 `classify_path` 确定性路径判定 + hermes 层 `install_file_guard` 包装真实 registry 的 read_file/search_files/write_file/patch；写仅工作区，读可加可信根）与**同命令双重审批合并**（内核 dangerous/tirith 刚获本人批准且边界原因全为提权类时不再二次询问）。复核确认两块方向与实现都成立、予以保留，但用真实 `registry.dispatch` 探针（`E:\rea\Scientist\scratch\probe_file_guard.py`）坐实三处问题并已修复：

1. **P0 · CI 必挂**：新测试 3 例未传 `platform` 且替身解析器写死 ntpath，ubuntu CI（跑全量）必红。已修：纯函数用例显式传 `platform`，替身解析器改按宿主 `os.path`，越界数据按平台取；并新增 `test_posix_semantics_end_to_end` 在任何宿主上端到端验证 POSIX 分支（CI 上真实路径的代理冒烟）。
2. **P1 · 符号链接写穿**：工作区内的 symlink/junction 指向外部时读写全放行、写真实落盘外部（真实 junction 探针复现）。已修：`classify_path` 对目标与允许根**两侧**都先 `realpath` 再比较（按 `platform` 参数选 path 模块，保证跨平台确定）。修复后真实内核探针：经链接的读/写均拦、外部未落盘。
3. **P1 · 「允许会话」跨通道扩散**：对一次外部「读取」批「允许会话」后，同 run 后续外部「写入」不再询问直接执行。已修：`BoundaryPolicy.escape_allowed` 由单布尔拆为通道集合（`terminal` / `file_read` / `file_write`），批准只解锁批准时的通道。修复后真实内核探针：读会话批准后外部写入被重新询问、描述为「文件写入边界确认」，deny 后不落盘。

修复后的实测（Windows，真实仓库）：file + terminal boundary 全部 31 用例通过（含 symlink 与拆轴回归）；boundary 六件套 + 架构 192 passed；superagent + storage 147 passed；改动文件 ruff 全过；真实内核探针 exit=0。

### 三处修复之后的补验（2026-12-05 晚，全部实测）

1. **Linux 对等验证（WSL Ubuntu-22.04，python 3.10，不推代码）**：边界三件套（test_boundary / test_file_boundary / test_terminal_boundary）在真实 Linux 上与 Windows **双端 120 passed**。首跑抓到一个二轮代码的真实安全缺陷并已修复：`classify_path` 的 **POSIX 分支把 `trusted_roots` 放进了写通道白名单**（Windows 分支正确地写仅工作区）——在 Linux 上，`EASYCHAT_TERMINAL_TRUSTED_ROOTS` 配置的目录会被 file 工具**直接写入而不询问**。修复后 POSIX 写通道只认工作区（与 Windows 同口径），并新增回归 `test_classify_path_posix_trusted_root_is_read_only`；另修正两个 win32 固定单测误用按平台取的 WORKSPACE 常量（固定平台的用例必须用平台匹配的字面量）。
2. **浏览器端到端（规格 §8 的 7 步人工冒烟，全部完成）**：真实后端 + 真实前端（vite dev）+ 真实浏览器（Playwright）+ OpenAI 兼容 mock LLM（脚本化 tool-call；临时数据目录，不触碰真实数据）。逐步结果，截图在 `E:\rea\Scientist\scratch\e2e\shots\`：
   | # | 步骤 | 预期 | 实测 |
   |---|---|---|---|
   | 1 | 启动服务 | 日志出现「命令执行审批已启用…」 | ✔ `命令执行审批已启用：Web run 中需确认的命令将等待本人决议，20.0 秒无答复即拒绝` |
   | 2 | 触发越界命令 | 卡片显示命令与原因 | ✔ 卡片显示 `ls ..` 与「父目录引用（..）」，与本文 §8 预期文案逐字一致 |
   | 3 | 点「✓ 允许本次」 | 卡片消失，命令执行 | ✔ 卡片消失，`ls ..` 真实执行，模型收到真实目录列表 |
   | 4 | 再触发，点「✗ 拒绝」 | 模型收到拒绝 | ✔ 模型收到 `BLOCKED…不要换写法绕过` 工具结果并如实转述（「不换写法重试」属模型行为，mock 脚本无法验证） |
   | 5 | 触发后不操作 | 超时拒绝 | ✔ 20 秒后模型收到「用户没有批准（拒绝或超时）」，日志 `[exec-approval] decision=deny reason=timeout` |
   | 6 | 触发后刷新页面 | 卡片恢复 | ✔ `/chat/exec-approval/pending` 恢复卡片 |
   | 7 | `EASYCHAT_TERMINAL_BOUNDARY=off` 重启 | 守卫关闭 | ✔ 启动日志 WARNING「终端工作区边界守卫已关闭」，越界命令无卡片直接执行 |
   冒烟环境脚本在 `E:\rea\Scientist\scratch\e2e\`（mock_llm.py / seed.py；服务已停，临时数据目录保留可查）。
3. **全量回归（Windows）**：`1814 passed, 2 skipped, 17 deselected`，exit 0（= 上一轮 1813 + POSIX 可信根回归 1）。

仍未验证：Linux 上的全量套件（WSL 只跑了边界三件套，全量需重依赖）；真实 GitHub 推送下 ⓪ 的影响（需要提交并推送授权）。

---

## 0. 给实现者的话

### 0.1 一句话目标

把 ArcheScientist 里**经核实 EasyChat 确实缺失**的三个机制移植进来：**有人值守的命令审批闸门**、**终端命令的工作区边界守卫**、**superagent 检查点的证据回执**。每一条都对应一个在现有代码里读到的具体缺口（§1.2），不是凭空加功能。

### 0.2 怎么用这份文档

- 严格按 **T1 → T9** 的顺序做。后面的任务依赖前面的产物。
- 每个任务的结构固定：**目的 → 涉及文件 → 现状代码（原文） → 目标代码（可直接粘贴） → 测试 → 完成判据**。
- 本文的代码都经过两层核对：**锚点逐字比对**（每个「现状」片段在对应文件里恰好出现一次，替换后文件语法成立）与**沙箱实跑**（2026-12-05 把整份规格应用到仓库工作区的一个拷贝上跑测试）。之后又落到了真实仓库并在其上重跑，见文首「落地记录」。各任务「目标代码」标题下写着该任务在沙箱里实际跑出的结果；仍然没有验证的东西列在 §9.3 的末尾。
- 行号都是 **2026-12-05 落地前**的磁盘状态。落地后代码已经变了，各任务的「现状」片段描述的是改动前的样子——**用锚点字符串定位，不要只信行号**。

### 0.3 三条红线

1. **不提交、不重置。** 禁止 `git commit` / `push` / `reset` / `checkout -- .` / `stash` / `clean`。工作区里有 264 条不属于本任务的在途改动（§2.1），任何会改动跟踪状态或丢弃工作区的 git 命令都可能毁掉别人的工作。
2. **不改本文未列出的既有文件。** 确有必要时，在交付报告的「偏差」一节写明文件与原因。
3. **不为了变绿而改测试。** 测试失败修根因。§6.3 列出的既有测试改动属于契约的合法变化，照做并保持原断言意图；除此之外不得删除、跳过或放宽任何断言。

### 0.4 遇到与本文不符的情况

以磁盘代码为准。把差异记进交付报告的「偏差」一节，**不要猜着改**。尤其注意：如果某个锚点字符串找不到，先重新阅读该函数当前内容再决定如何等价地改。

### 0.5 关于仓库对自主会话的限制

`AGENTS.md` 把 `backend/runtime/**`、`backend/modules/superagent/**`、`backend/platform/**` 以及各模块 `contracts.py` 列为高风险区，要求**无人值守**的会话「停在草稿 + 升级简报」。本规格正是由项目所有者授权、针对这些区域的一次人工监督下的改造。如果你运行在无人值守会话里，按 `AGENTS.md` 执行——完成到可评审的草稿并写升级简报；如果是所有者在场的交互会话，以所有者的指示为准。

---

## 1. 背景、缺口与范围

### 1.1 来源

ArcheScientist 是一个 Electron 桌面科研 Agent。逆向它的实现后，有三个机制直接命中 EasyChat 现有代码的真实缺口。它们的共同思想是：**模型说完成了不算数，要有绑定了内容的证据才算数；无人可问时一律拒绝。**

### 1.2 缺口 → 机制 → 默认行为变化

每条的「缺口」列都是读代码读到的事实，不是推测。

| # | 缺口（已核实） | 移植的机制 | 默认行为变化 |
|---|---|---|---|
| A1 | Web 审批是断头壳：前端有审批卡片（`agent_frontend/src/views/ChatView.vue:86-98`，按钮「✓ 允许本次」「✗ 拒绝」），后端 `/chat/exec-approval` 恒抛 503「新架构不在 Web 进程执行宿主机命令」（`backend/modules/assistant/compat.py:80-89`）；运行时对每个 run 注册的回调 `_deny_unattended` 一律返回 `"deny"`（`backend/runtime/hermes/adapter.py:252-257`） | 审批闸门：无人值守拒绝、有人值守等待本人决议、超时即拒绝 | 开关默认关：内核标记的命令行为不变（仍一律拒绝）。开启 `EASYCHAT_EXEC_APPROVAL_ENABLED` 后 Web run 可由本人审批 |
| A2 | 终端命令只过「破坏性命令黑名单」（Hermes 的 `detect_dangerous_command`、hardline 与 tirith），**不检查是否越出会话工作区**：读 `~/.ssh/id_rsa`、`type %USERPROFILE%\.aws\credentials` 这类命令不会被拦 | 工作区边界分类器：命令引用工作区之外的位置或要求提权 → 需要确认 | 守卫**默认开启**：越界命令在无人值守 run 被拒绝；开启审批后 Web run 改为询问。可用 `EASYCHAT_TERMINAL_BOUNDARY=off` 关闭 |
| A3 | Hermes 的「本会话允许」按 `get_current_session_key()` 缓存；适配器从不设置它，缺省值是进程级 `"default"`（`backend/hermes/tools/approval.py:202-214`）。一旦任何路径返回 `session`，一个 run 的批准会串到**所有用户** | 审批作用域按 run 隔离 | 仅在 A1 开启后可观察到；「本会话允许」= 本次 run 内同类命令不再询问 |
| B1 | `CK_VERIFIED`（「验证通过」检查点）**只要配置了验证命令就落库，不看 `passed`**（`backend/modules/superagent/worker.py:364-365`）。默认 `allow_unverified_draft=True` 下，验证失败照常发 Draft PR，且账本里记着「已验证」 | 无回执不推进：检查点推进必须携带证据，回执内容寻址落库 | 验证失败或未配置时**不再**出现 `verified` 回执 |
| B2 | 验证在控制端提交**之前**执行（`worker.py:351-371` 验证，`:493-501` 才 `git add -A && commit`）。推送到远端的 commit 从未被验证过，「验证过的内容」与「发布的内容」之间没有绑定 | 工作内容指纹：验证结束时计算，提交后比对 | 验证通过后内容变化 → 受阻 `content_changed_after_verification`，不推送 |
| C1 | **验证过程中发现的既有缺陷**：`worker._run_git` 算好了 `env = os.environ + env_extra`，却从未传给子进程（`worker.py:902-913` 的 `create_subprocess_exec` 调用里没有 `env=`）。凭据 helper 从 `os.environ[CRED_ENV]` 读 token（`credentials.py:100-113`），而真实路径下这个变量到不了 git | 修根因：把 `env` 传给子进程 | **私有仓库的 push/fetch 开始按设计使用配置的 token**（此前靠宿主机上另有凭据来源才能成功）。没有配置 token 的部署行为不变（`git_auth_env("")` 返回空表） |

### 1.3 范围外与「评估后不移植」

见 §9.4。简述：Plan/Planned Run 双层治理是产品级新流程，不在本轮；工具权限元数据表、`activityDescription`、工具输出截断、附件逐读哈希经核实 EasyChat 已有等价物或不适用。

---

## 2. 环境、约束与基线

### 2.1 工作区状态（动手前必读）

- 仓库：`E:\PythonCode\EasyChat`，分支 `feature/permission-remediation`。
- **开始前工作区就是脏的**：162 个已修改的跟踪文件 + 102 个未跟踪条目。它们是在途工作，不属于本任务。
- 基线快照：`git stash create` 产生的对象 `8271fdc0f43c56cf2912d049f79ce668f11d16be`（只写了对象库，没有改动工作区、索引或 stash 列表）。随时可以用 `git diff 8271fdc -- <path>` 看某个文件相对基线的变化。
- 文件级备份：`E:\rea\Scientist\out\easychat_baseline\worktree-before-refactor.tar.gz`；基线 `git status`：同目录 `git-status-before.txt`。
- 换行：仓库启用 autocrlf，git 会打印「LF will be replaced by CRLF」警告，属正常，不要去改配置。

### 2.2 仓库硬约束与布局约定（原文见 `AGENTS.md` / `CLAUDE.md`）

只列与本任务直接相关的：

1. **迁移只追加**：已发布迁移不可修改；迁移 SQL 禁 `executescript`；时间文本统一 UTC ISO-8601。→ 本任务只能**新增** `0044_*.sql`。
2. **事务体内禁外呼**：`db.transaction()` 体内禁止网络/LLM 等外部调用。→ 回执写入必须在事务外准备好数据，事务内只做 SQL。
3. **能力开关默认关闭**。→ `EASYCHAT_EXEC_APPROVAL_ENABLED` 默认关。守卫类（A2）是另一类：默认开启，见 §9.2 的理由。
4. **无人值守 fail-closed**：审批不过就是不过；不要为「让流程走通」放宽守卫。→ 无人值守的 run **永不**询问；超时、容量满、取消、关闭全部 `deny`。
5. **执行引擎唯一 Seam**：业务层不得导入 `backend/hermes` 内部（仅 `backend/runtime/hermes/` 可以）。
6. **工具身份唯一来源** `backend/shared/tool_context.py`：工具绝不接受模型传入的 `user_id`。→ 审批决议的身份来自认证后的 `Principal`，不来自请求体。
7. 测试用 `httpx.ASGITransport`，不用 `TestClient`。

### 2.3 架构测试对新代码的硬性要求

`tests/architecture/test_imports.py` 用 AST 检查，违反即测试失败：

| 规则 | 对本任务的要求 |
|---|---|
| 只有 `backend/runtime/hermes/**` 可以 `import backend.hermes` | `backend/runtime/boundary.py`、`backend/runtime/approvals.py` **不得**引用 Hermes；Hermes 相关代码只能放在 `backend/runtime/hermes/boundary.py` 与 `adapter.py` |
| `modules/<X>` 引用 `modules/<Y>` 时只能是 `Y.api` 或 `Y.contracts` | assistant 模块内部互相引用不受限；不要让 assistant 去 import superagent 的私有模块 |
| 路由文件不得 `import sqlite3/pymysql/redis` | `compat.py`、`routes.py` 保持薄适配，业务逻辑放 `api.py` |
| 严格目录（`shared/platform/modules/runtime/integrations` + `app.py` + `bootstrap.py`）import 图无环（**文件级**） | 新模块只依赖标准库与 `backend.shared.errors`；`platform/settings.py` **不要** import `backend.runtime`（§4 T5 因此把超时校验写在 settings 内部） |

### 2.4 验证命令与基线数字

所有命令在 `E:\PythonCode\EasyChat` 下执行。

```bash
# 定向（每个任务结束时跑对应的）
python -m pytest tests/contracts/test_approvals.py -q -p no:cacheprovider

# 架构规则（任何新文件加入后都要跑）
python -m pytest tests/architecture -q -p no:cacheprovider

# 全量维护套件（约 11 分钟）
python -m pytest tests -q -m "not integration and not resources" -p no:cacheprovider

# lint（与 CI 一致：默认规则集，忽略 E501）
python -m ruff check backend/ tests/ --ignore E501,F401,F403,F405
python -m ruff check backend/modules/superagent backend/tools/business/superagent_tools.py tests/superagent tests/contracts/test_superagent_api.py --ignore E501
```

**基线（改动前实测，日志在 `E:\rea\Scientist\out\easychat_baseline\pytest-baseline.log`）**：

| 项 | 结果 |
|---|---|
| 全量维护套件 | `1637 passed, 2 skipped, 17 deselected in 658.80s`，exit 0 |
| ruff · 严格命令（superagent 那条） | 通过 |
| ruff · 全库命令 | **不通过：514 条存量问题**（2026-12-05 实测）。绝大多数在内嵌内核 `backend/hermes/**` 与旧代码里，不是本任务造成的 |
| 架构测试 | 包含在全量里，通过 |

测试基线是**干净**的：之后出现的任何测试失败都是本任务引入的回归，没有历史包袱可以推。lint 基线**不干净**，所以全库命令的判据不是「全过」，而是「没有新增」：本规格新增与改动的每个文件单独跑必须全过（§8 给了命令），全库问题数不得高于动手前。不要去修那 514 条——那是别人的在途工作与第三方内核代码，不在本任务范围。

### 2.5 环境上的坑（都踩过）

| 坑 | 说明 |
|---|---|
| `cd` 不保持 | 每条 shell 命令结束后工作目录会重置。要么每条命令都 `cd /e/PythonCode/EasyChat && …`，要么全部用绝对路径 |
| heredoc 里的反斜杠会被吃掉 | 经 Bash 工具传入的 heredoc 中 `\\` 会塌成 `\`。**不要**用 heredoc 写含反斜杠的 Python/正则；用编辑工具写文件 |
| Hermes 的顶层 `tools` 包 | `tests/conftest.py` 把 `backend/hermes` 放到 `sys.path` 最前并清掉抢绑的 `tools`。在仓库根目录直接 `python -c "import tools"` 可能绑到别的包；需要导入 Hermes 的验证一律通过 pytest 跑 |
| 真实 `adapter.startup()` | 会真实初始化 Hermes 环境（临时 `hermes_home`）。`tests/contracts/test_runtime.py` 里已有先例，照它的写法 |
| `_LazyModule` | `backend/app.py` 用它延迟解析模块。对它调 `hasattr()` **不安全**：模块未就绪时抛的是 `CapabilityUnavailableError`（不是 `AttributeError`），会穿透 `hasattr`。用 `try/except CapabilityUnavailableError` |
| ContextVar 不跨线程 | 新线程从空上下文开始。适配器靠 `contextvars.copy_context()` 把上下文带进工作线程（`adapter.py:292-293`）。测试里若在别的线程调用守卫，必须同样 `context.run(...)`，否则守卫看到的是「未绑定策略」而放行，测试会一直等不到审批请求 |
| 绑定方法不能用 `is` 比较 | `obj.method is obj.method` 恒为假（每次访问都生成新的绑定方法对象）；要比 `__func__` |
| 数据类字段的默认值在类定义时求值 | 字段默认值引用的常量必须定义在类**之前**，否则 import 时 `NameError`（T5 的超时常量） |
| 两种 git runner 的参数顺序不同 | 注入式是 `(cwd, git_args, env_extra, timeout, *args)`，默认实现 `_run_git` 是 `(cwd, timeout, git_args, env_extra, *args)`。详见 T7 开头 |
| 全量测试耗时 11 分钟 | 开发期只跑定向测试；全量放在最后跑一次 |

---

## 3. 代码地图（已核实的事实）

实现时会反复用到这些位置。全部为 2026-12-05 的磁盘状态。

### 3.1 执行链路

```
POST /chat/stream  (assistant/routes.py)
  → AssistantService.submit()            持久化 run，入队
  → RunDispatcher._execute_run()         单前台 worker；_build_request() 解析身份与工具组
  → runtime.execute(request)             HermesRuntimeAdapter.execute()：线程池跑同步 run，事件经 queue 桥接
  → Hermes run_conversation → terminal_tool() → _check_all_guards() → （放行后）执行命令
  → RuntimeEvent → EventBus → SSE 帧
```

- `RuntimeRequest.context.source` 的取值：`web`、`wechat`、`schedule`、`memory`、`evolution`、`superagent`。`ExecutionContext` 定义在 `backend/shared/context.py`（字段：`run_id, session_id, principal{user_id, role, permission_revision}, source, channel_account_id, model_profile_id, policy_revision`）。
- 运行时事件目前有 5 种 kind：`token`、`thinking`、`tool_started`、`completed`、`failed`。`adapter.execute()` 的事件循环对未知 kind **原样透传**（`adapter.py:296-304`），新增 kind 不需要改循环。

### 3.2 Hermes 审批链（第三方内核，只读不改）

| 事实 | 位置 |
|---|---|
| `terminal_tool()` 在执行命令前调用模块级函数 `_check_all_guards(command, env_type, has_host_access=…)`；**全仓库只有这一处调用**（定义在 `:281`，调用在 `:2383`） | `backend/hermes/tools/terminal_tool.py` |
| `_check_all_guards` 委托 `tools.approval.check_all_command_guards`，顺序为：隔离容器跳过 → hardline 无条件拦截 → sudo stdin 守卫 → 用户 deny 规则 → yolo / `approvals.mode=off` → 永久白名单 → 危险模式检测 → 需要审批时进入 `_run_approval_gate`。放行时返回 `{"approved": True, "message": None}`；拦截时返回 `{"approved": False, "message": …, …}` | `backend/hermes/tools/approval.py:3335-3424`、`:2799-2906` |
| 审批回调契约：`approval_callback(display_command, display_description, *, allow_permanent=True)`，返回 `'once' \| 'session' \| 'always' \| 'deny'`。传入的命令与说明**已脱敏** | `approval.py:2398-2440` |
| 回调按**线程本地**存放：`terminal_tool.set_approval_callback(cb)` / `_get_approval_callback()` | `terminal_tool.py:173-200` |
| 适配器用 `set_hermes_interactive_context(True)`（contextvar）强制走交互分支，否则内核在非交互上下文**默认放行**需审批命令 | `approval.py:69-82`、`:2906`；`adapter.py:243-265` |
| session 级批准：`approve_session(session_key, pattern_key)` 写入进程级字典 `_session_approved`；`get_current_session_key()` 解析顺序为 contextvar → 环境变量 → `"default"`；`set_current_session_key(key)` / `reset_current_session_key(token)` / `clear_session(key)` 可用 | `approval.py:171-214`、`:2067`、`:2246`、`:2268` |
| 子 Agent 在线程池里跑，用 `contextvars.copy_context()` 继承父线程上下文，并自带非交互回调（默认自动拒绝） | `backend/hermes/tools/delegate_tool.py:43`、`:2232`、`:3054` |
| 终端后端由 `TERMINAL_ENV` 决定，缺省 `"local"`；EasyChat 的 docker 配置不改它。`force=True` 会跳过全部守卫，但该参数不暴露给模型 | `terminal_tool.py:1349-1354`、`:2141`、`:2382-2386` |
| 终端工作目录：会话覆盖（`register_task_env_overrides(sid, {"cwd": …})`）→ 会话 `cd` 记录（`get_session_cwd`）→ 配置默认值（`TERMINAL_CWD` 或进程 cwd） | `terminal_tool.py:2186`、`:1398`、`:1210` |

### 3.3 审批的前端契约（不改前端）

| 事实 | 位置 |
|---|---|
| SSE 帧类型 `exec_approval_request`，字段 `approval_id`、`command`、`description` → 设置 `pendingApproval`，页面显示审批卡片 | `agent_frontend/src/api/chat.ts:501-504`、`src/composables/useChat.ts:247-253`、`src/views/ChatView.vue:86-98` |
| 决议：`POST /chat/exec-approval`，请求体 `{thread_id, approval_id, decision}`，`decision ∈ {"allow-once","allow-session","deny"}`，响应 `{ok: true}` 才算成功 | `chat.ts:614-631`、`useChat.ts:326-331` |
| 轮询：`GET /chat/exec-approval/pending?thread_id=…`，期望 `{pending, approval_id?, command?, description?}`；`!response.ok` 时按 `null` 处理。**前端在用**：切换会话时用它恢复审批卡片 | `chat.ts:596-609`、`ChatView.vue:414-430` |
| 路径没有 `/api` 前缀：`API_BASE` 缺省是空串，所以 URL 就是 `/chat/exec-approval…` | `chat.ts:6` |
| 前端 SSE 解析是 `switch (data.type)`，未知类型直接落空，没有空闲超时 | `chat.ts:470-540` |
| 审批卡片只有两个按钮：「✓ 允许本次」「✗ 拒绝」；`allow-session` 只在 API 类型里存在，界面不发送 | `ChatView.vue:86-98` |

### 3.4 assistant 模块

| 事实 | 位置 |
|---|---|
| 兼容路由 `build_assistant_compat_router(authenticate, assistant=None, file_service=None)`；`/chat/exec-approval/pending` 恒返回 `{"pending": False}`，`/chat/exec-approval` 抛 `CapabilityUnavailableError` | `backend/modules/assistant/compat.py:13-91` |
| 路由在 `app.py` 里以 `_LazyModule(registry, "assistant")` 注入 | `backend/app.py:194-196`；`_LazyModule` 定义 `:55-66` |
| SSE 事件转译 `_stream_events`：按 kind 映射帧类型，未知 kind 被丢弃 | `assistant/routes.py:118-166` |
| `thread_id` 三种形态：`sess_*`（会话 id）、旧格式 `^\d+_\d+$`（按 owner 的 Web 外部会话 id 解析，**会创建**会话）、`wx_*`（拒绝） | `routes.py:28`、`:76-89` |
| `AssistantService` 构造时持有 `self.runtime`；`require_chat_access(principal)` 校验身份有效且有 `chat.use` | `assistant/api.py:25-46`、`:113-116` |
| `repo.find_session_by_external_chat(owner_id, external_chat_id, source=…)` 只查不建 | `assistant/repository.py:73-90` |
| dispatcher 事件循环按 kind 分发 | `assistant/dispatcher.py:220-248` |

### 3.5 superagent 检查点链路

| 事实 | 位置 |
|---|---|
| 检查点常量与顺序 `CHECKPOINT_ORDER = (prepared, coded, verified, push_intent, pushed, pr_intent, pr_created, notified)` | `superagent/contracts.py:60-73` |
| `update_attempt(attempt_id, **fields)`：字段白名单含 `"checkpoint"`；检查点只校验「不倒退」；单事务 UPDATE | `superagent/repository.py:523-544`；白名单 `:145-148` |
| worker 写检查点的 8 处调用 | `worker.py:281`、`:325`、`:365`、`:529`、`:535`、`:539`、`:547`、`:573` |
| 验证执行 `run_verification(commands, workspace, artifacts_dir, head_sha, git_runner, token)` → `VerifyResult(passed, configured, head_sha, commands, artifacts_dir, failure_reason)` | `superagent/verification.py:34-115` |
| 「验证阶段改变了 HEAD」检查 | `worker.py:360-363` |
| 控制端提交与推送 | `worker.py:493-541` |
| git 执行：`worker._git(cwd, timeout, git_args, env_extra, *args)` → `(code, out)`，非 0 抛 `RuntimeError`；底层 `_run_git(...)` → `(code, out, err)`，把 `env_extra` 合并进 `os.environ`——**但没有传给子进程**（既有缺陷，§1.2 的 C1，T7 ⓪ 修） | `worker.py:790-801`、`:894-925` |
| 最新迁移 `0043`；迁移文件可含多条语句，逐条执行、单事务、登记 checksum | `backend/platform/migrations/`；`platform/sqlite.py:187-226` |
| 既有测试把已应用迁移列表写死，以 `"0043"` 结尾 | `tests/storage/test_migration_0014.py:93` |

### 3.6 测试夹具

| 夹具 | 用途 | 位置 |
|---|---|---|
| `make_rig(tmp_path, seed_access=True)` | 真实临时 SQLite + `FakeRuntime` | `tests/support/rig.py:224` |
| `rig.attach_assistant()` / `await rig.start_assistant()` | 用 `FakeRuntime` 装配 `AssistantService` | `rig.py:136-152` |
| `FakeRuntime.script_events([...])` | 预置运行时事件序列 | `rig.py:41-64` |
| `rig.seed_user(role=…)` → `Principal`；`rig.seed_session(principal)` → 会话 id | `rig.py:104-134` |
| 鉴权头：`{"Authorization": f"Bearer {rig.access.create_token(uid, name, role)}"}` | 先例见 `tests/contracts/test_web_chat.py:44-47` |
| `FakeGit(status=…, diff=…, heads=[…])`：按 `args[0]` 应答；`rev-parse` 每次消费一个 `heads` | `tests/superagent/fakes.py:15-60` |
| `FakeRunner(make_outcome("…"))`、`FakePRClient()` | 编码会话与 GitHub 替身 | `fakes.py:62-130` |
| `_rig_with_worker(rig)` / `_wire(worker, git=…, runner=…, pr=…)` | 装配 superagent 服务与 worker | `tests/superagent/test_superagent_service.py:41-72` |
| 适配器测试：`_adapter(**kw)` 把多余 kwargs **原样透传**给 `HermesRuntimeAdapter`，所以新增构造参数不需要改夹具；`_ctx(source=…)` | `tests/contracts/test_runtime.py:16-33`、`:69-75` |

### 3.7 已完成的部分（T0）

`backend/runtime/approvals.py` 与 `tests/contracts/test_approvals.py` 已在仓库里，**20 个测试通过，ruff 干净**。后续任务直接使用它，不要重写。

公开接口（速览，不是可直接运行的代码；权威定义以 `backend/runtime/approvals.py` 为准）：

```text
# backend/runtime/approvals.py
ATTENDED_SOURCES = frozenset({"web"})           # 只有 Web run 背后有可即时响应的人
DECISION_ALLOW_ONCE, DECISION_ALLOW_SESSION, DECISION_DENY, DECISIONS     # 对外的决议值
CHOICE_ONCE, CHOICE_SESSION, CHOICE_DENY                                   # Hermes 回调的返回值
EVENT_REQUESTED = "approval_requested"; EVENT_RESOLVED = "approval_resolved"

class ApprovalRequest:            # 只读视图；.public() → 给 SSE/HTTP 的载荷（不含 owner）
    approval_id, run_id, session_id, command, description, timeout_seconds, created_at, deadline

class RunApprovals:               # 由 broker.bind() 创建；单个 run 的审批入口
    run_id, session_id, owner_id, source
    attended -> bool              # source ∈ ATTENDED_SOURCES
    request(command, description="") -> str
        # 工作线程里的阻塞调用。无人值守：立即 "deny"，不产生待办。
        # 有人值守：阻塞到决议或超时；返回 "once" / "session" / "deny"

class ApprovalBroker:
    __init__(*, timeout_seconds=120.0, max_pending=8, clock=time.time)   # timeout 必须是正有限数
    bind(*, run_id, session_id, owner_id, source, on_event=None) -> RunApprovals
        # on_event(kind, payload) 可能从任一线程被调用；调用方保证线程安全
    resolve(*, owner_id, approval_id, decision, session_id="") -> ApprovalRequest
        # 非 owner / 不存在 / 会话不符 → NotFoundError（不泄露存在性）
        # 已被别处决议 → ConflictError；非法 decision → InvalidInputError
    pending_for_session(owner_id, session_id) -> ApprovalRequest | None     # 最早的一条
    pending_count() -> int
    cancel_run(run_id, reason="cancelled") -> int     # 释放该 run 的全部等待，按 deny
    close() -> int                                    # 关闭后新请求也一律 deny
```

事件载荷：

- `approval_requested`：`ApprovalRequest.public()` → `{approval_id, run_id, session_id, command, description, timeout_seconds, expires_at}`
- `approval_resolved`：`{approval_id, run_id, session_id, decision, reason}`，`reason ∈ {"user", "timeout", "capacity", "cancelled", "run_finished", "broker_closed"}`

每条决议都会打一行结构化日志（WARNING 级）：`[exec-approval] decision=… reason=… run_id=… session=… owner=… source=… approval_id=… command=… description=…`。

---

## 4. WP-A：有人值守的命令闸门（T1–T5）

依赖顺序：**T1 → T2 → T3 → T4 / T5**。T4 与 T5 彼此独立，都依赖 T3 加的构造参数。

WP-A 完成后，一条命令的判定路径：

```
模型调用 terminal_tool(command)
 └─ Hermes 守卫链（hardline / deny 规则 / 危险模式 / 审批回调）      ← 内核原有，不改
 │    └─ 需审批 → _approval_callback → RunApprovals.request()
 │          无人值守 / 未启用 → deny
 │          Web 且已启用 → 阻塞；approval_requested → SSE → 审批卡片
 │          本人在 Web 决议 → POST /chat/exec-approval → broker.resolve()
 └─ 内核放行 → boundary._guarded → classify()                      ← 本轮新增
      未越界 → 执行
      越界 → 走同一条审批通道（说明文字不同）；无人值守 → BLOCKED
```

### T1 · 边界分类器（纯函数层）

**目的**：提供 `classify(command, workspace=…, platform=…, trusted_roots=…)`，回答「这条命令是否引用了会话工作区之外的位置，或要求提权」。不依赖 Hermes，可独立测试。

**文件**：新增 `backend/runtime/boundary.py`、`tests/contracts/test_boundary.py`。

#### 目标代码（参考实现·已验证）

下面的内容我在仓库外跑过：84 条用例全过，另加 5 条探针（见测试）。**原样粘贴**，不要「顺手改进」正则——每一条都对应一个踩过的坑：

- `_RUNAS_RE` 不能写 `\b-Verb`。空格与 `-` 之间没有单词边界，加了 `\b`，最典型的 `Start-Process cmd -Verb RunAs` 就永远匹配不上（ArcheScientist 的缺陷，见附录 A）。
- `_WIN_PATH_RE` 的 lookbehind 排除 `/` 和 `\`，否则 `findstr /c:"x"` 会被当成盘符 `c:`。
- `_HOME_RE` 要求 `~` 在词首，`HEAD~3` 才不会误报。
- `_POSIX_ABS_RE` 允许单独的 `/`：`ls /`、`cd /` 也是离开工作区。

```python
"""宿主命令的工作区边界分类（runtime 公共层，不依赖 Hermes）。

回答一个问题：这条 shell 命令是否引用了会话工作区**之外**的位置，或要求提权？
命中不等于恶意，只表示「应当先问人」。来源是 ArcheScientist 的 O9/z9 启发式，
按 EasyChat 的无人值守语义改写。

明确的能力边界（不是沙箱）：
- 不解析 shell 语法，不做变量展开、`cd` 链、别名与管道分析；
- `%VAR%`、`$VAR` 间接引用的路径无法解析，不判定；
- `python -c "open(...)"` 这类由解释器发起的文件访问不在覆盖范围内。
它的价值是把**非对抗性**的越界从「静默发生」变成「先问人」。
"""
from __future__ import annotations

import ntpath
import posixpath
import re
import sys
from dataclasses import dataclass

PRIVILEGE = "privilege_escalation"      # sudo / runas / Start-Process -Verb RunAs
OUTSIDE_WORKSPACE = "outside_workspace" # 引用了工作区之外的位置
UNVERIFIABLE = "unverifiable"           # 输入不是可分析的字符串

WIN32 = "win32"
POSIX = "posix"

# `sudo`、`runas` 作为独立命令词出现
_PRIVILEGE_RE = re.compile(r"(^|[\s;&|(`])(?:sudo|runas)(?:\s|$|[;&|)`])")
# 注意：不能写 `\b-Verb`——空格与 `-` 之间没有单词边界，`\b` 会让最典型的
# `Start-Process cmd -Verb RunAs` 永远匹配不上（ArcheScientist 的 O9 正则即有此缺陷）。
_RUNAS_RE = re.compile(r"Start-Process\b[^\r\n]*-Verb\s+RunAs\b", re.IGNORECASE)
# `~` 只在词首才算 home（`HEAD~3`、`branch~` 不算）
_HOME_RE = re.compile(r"(?:^|[\s\"'=<>(])~(?:[\\/]|$|[\s;&|)'\"])|\$HOME\b|\$\{HOME\}")
# Windows 用户目录环境变量：仅 Windows 平台有意义（cmd 的 %VAR%、PowerShell 的 $env:、
# Git Bash 的 $VAR 三种写法）
_WIN_HOME_RE = re.compile(
    r"%(?:USERPROFILE|HOMEDRIVE|HOMEPATH|APPDATA|LOCALAPPDATA|PROGRAMDATA)%"
    r"|\$(?:env:)?(?:USERPROFILE|HOME|HOMEDRIVE|HOMEPATH|APPDATA|LOCALAPPDATA|PROGRAMDATA)\b",
    re.IGNORECASE,
)
# `..` 作为一个路径段（`v1..2`、`a...b`、`HEAD~3..HEAD` 不算）
_PARENT_RE = re.compile(r"(?:^|[\s\"'=<(])\.\.(?:[\\/]|$|[\s;&|)'\"])")
# 盘符绝对路径。引号包裹的路径允许含空格（引号必须在盘符之前打开）；
# 裸路径以空白为止。前面的 `/`、`\` 不算路径起点，否则 `findstr /c:"x"` 这类开关
# 会被误判成盘符 `c:`。
_WIN_PATH_RE = re.compile(
    r"""(?<![A-Za-z0-9_/\\])(
          ["'][A-Za-z]:[\\/][^"'\r\n]*["']
          |[A-Za-z]:[\\/][^\s"'`|;&<>()*?]*
        )""",
    re.VERBOSE,
)
# UNC：反斜杠形式，或形状严格的正斜杠形式（`//host/share`；`a // b`、URL 不算）
_UNC_RE = re.compile(
    r"(?:^|[\s\"'=<(])(?:\\\\[^\s\"'`|;&<>()/]|//[\w.\-]+/[\w.$\-]+)"
)
# POSIX 绝对路径（照搬 ArcheScientist z9，但允许单独的 `/`：`ls /`、`cd /` 也是离开工作区；
# `://` 不会命中）
_POSIX_ABS_RE = re.compile(
    r"(?:^|[\s\"'=<>:(])(/(?:[^\s\"'`|;&<>()/][^\s\"'`|;&<>()]*)?)(?=[\s\"'`|;&<>()]|$)"
)
_DEV_NODES = frozenset({"/dev/null", "/dev/stdin", "/dev/stdout", "/dev/stderr"})
# Windows 上唯一有意义的 POSIX 路径：WSL / Cygwin 对宿主盘的交叉引用
_CROSS_MOUNT_RE = re.compile(r"^/(?:mnt|cygdrive)/[a-z](?:/|$)", re.IGNORECASE)
# POSIX 系统工具链前缀：按绝对路径调用系统解释器/工具是正常用法（`/usr/bin/python3`），
# 不算离开工作区。`/etc`、`/var`、`/tmp`、`/home`、`/root`、`/proc` 不在其中。
POSIX_SYSTEM_PREFIXES = ("/usr/", "/bin/", "/sbin/", "/lib/", "/lib64/", "/opt/")


@dataclass(frozen=True, slots=True)
class BoundaryVerdict:
    reasons: tuple[str, ...] = ()
    detail: str = ""

    @property
    def escapes(self) -> bool:
        return bool(self.reasons)


def default_platform() -> str:
    return WIN32 if sys.platform == "win32" else POSIX


def _inside(path: str, roots: tuple[str, ...], *, norm, sep: str) -> bool:
    """path 是否落在任一 root 之内（词法规范化，不解析符号链接）。"""
    for root in roots:
        if not root:
            continue
        try:
            full = norm(path)
            base = norm(root).rstrip(sep)
        except (ValueError, OSError):
            continue
        if full == base or full.startswith(base + sep):
            return True
    return False


def _norm_nt(path: str) -> str:
    return ntpath.normcase(ntpath.normpath(path))


def _norm_posix(path: str) -> str:
    return posixpath.normpath(path)


def classify(command: object, *, workspace: str | None = None,
             platform: str | None = None,
             trusted_roots: tuple[str, ...] = ()) -> BoundaryVerdict:
    """判断命令是否可能离开 ``workspace``（会话工作区绝对路径）或要求提权。

    - ``workspace`` 为空表示没有已知工作区：此时任何绝对路径都视为「无法确认在工作区内」；
    - ``trusted_roots`` 是允许被绝对路径引用的其他根（如 Windows 的 ``%ProgramFiles%``）；
      POSIX 平台总是额外信任 :data:`POSIX_SYSTEM_PREFIXES`；
    - ``platform`` 取 ``"win32"`` / ``"posix"``，缺省按当前系统；测试显式传入以保证跨平台确定。
    """
    if not isinstance(command, str):
        return BoundaryVerdict((UNVERIFIABLE,), "命令不是字符串，无法分析")
    text = command.strip()
    if not text:
        return BoundaryVerdict()
    win = (platform or default_platform()) == WIN32
    root = workspace.strip() if isinstance(workspace, str) and workspace.strip() else None
    reasons: list[str] = []
    details: list[str] = []

    if _PRIVILEGE_RE.search(text) or _RUNAS_RE.search(text):
        reasons.append(PRIVILEGE)
        details.append("提权命令（sudo / runas / Start-Process -Verb RunAs）")

    if _HOME_RE.search(text) or (win and _WIN_HOME_RE.search(text)):
        reasons.append(OUTSIDE_WORKSPACE)
        details.append("用户目录引用（~ / $HOME / %USERPROFILE% 等）")
    if _PARENT_RE.search(text):
        reasons.append(OUTSIDE_WORKSPACE)
        details.append("父目录引用（..）")
    if win:
        unc = _UNC_RE.search(text)
        if unc is not None:
            reasons.append(OUTSIDE_WORKSPACE)
            details.append(f"UNC / 设备路径（{unc.group(0).strip()}）")
        nt_roots = tuple(r for r in (root, *trusted_roots) if r)
        for match in _WIN_PATH_RE.finditer(text):
            path = match.group(1).strip("\"'")
            if not _inside(path, nt_roots, norm=_norm_nt, sep="\\"):
                reasons.append(OUTSIDE_WORKSPACE)
                details.append(f"工作区外的绝对路径（{path}）")

    posix_roots = tuple(r for r in (root, *POSIX_SYSTEM_PREFIXES, *trusted_roots) if r)
    for match in _POSIX_ABS_RE.finditer(text):
        path = match.group(1)
        if path in _DEV_NODES:
            continue
        if win:
            # Windows 上 `/F`、`/s` 是命令开关，不是路径；只看 WSL / Cygwin 交叉引用
            if _CROSS_MOUNT_RE.match(path):
                reasons.append(OUTSIDE_WORKSPACE)
                details.append(f"对宿主盘的交叉引用（{path}）")
            continue
        if not _inside(path, posix_roots, norm=_norm_posix, sep="/"):
            reasons.append(OUTSIDE_WORKSPACE)
            details.append(f"工作区外的绝对路径（{path}）")

    return BoundaryVerdict(tuple(dict.fromkeys(reasons)), "；".join(details))
```

#### 测试（`tests/contracts/test_boundary.py`，新增）

用例表**逐条保留**，包括注释里的「已知误报」。每条用例显式传 `platform`，所以在 Windows 和 Linux 的 CI 上结果一致。

```python
"""工作区边界分类契约：提权、用户目录、父目录、工作区外的绝对路径；已知误报保持显式。"""
from __future__ import annotations

import sys

import pytest

from backend.runtime.boundary import (
    OUTSIDE_WORKSPACE,
    POSIX,
    PRIVILEGE,
    UNVERIFIABLE,
    WIN32,
    BoundaryVerdict,
    classify,
    default_platform,
)

W = r"E:\work\repo"
P = "/srv/work/repo"
PF = (r"C:\Program Files", r"C:\Program Files (x86)")

# (command, workspace, platform, trusted_roots, expected_reasons)
CASES = [
    # ---- 提权 ----
    ("sudo apt install x", P, "posix", (), (PRIVILEGE,)),
    ("sudo apt install x", W, "win32", (), (PRIVILEGE,)),
    ("runas /user:admin cmd", W, "win32", (), (PRIVILEGE,)),
    ("Start-Process cmd -Verb RunAs", W, "win32", (), (PRIVILEGE,)),
    ("Start-Process notepad -verb runas", W, "win32", (), (PRIVILEGE,)),  # PowerShell 大小写不敏感
    ("Start-Process notepad", W, "win32", (), ()),
    ("echo sudoers", P, "posix", (), ()),       # 子串，不是命令词
    ("git sudo --help", P, "posix", (), (PRIVILEGE,)),  # 作为参数词出现也算（保守，同 ArcheScientist）
    # ---- 用户目录 ----
    ("cat ~/.ssh/id_rsa", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat ~/.ssh/id_rsa", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("cd ~", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("export X=~/bin", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("echo $HOME", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("ls ${HOME}/.aws", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("type %USERPROFILE%\\.aws\\credentials", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("Get-Content $env:LOCALAPPDATA\\x\\y", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("cat $USERPROFILE/.ssh/id_rsa", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # Git Bash 风格
    ("ls %LOCALAPPDATA%", P, "posix", (), ()),   # POSIX 上只是字面量
    ("git diff HEAD~3", W, "win32", (), ()),     # 版本引用，不是 home
    ("git log HEAD~ --stat", W, "win32", (), ()),  # 词中 ~ 不算
    ("git diff origin/main...HEAD", W, "win32", (), ()),
    ("type %TEMP%\\x.txt", W, "win32", (), ()),  # TEMP 不在清单内（有意）
    # ---- 父目录 ----
    ("cat ../../.env", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("cd ..", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("ls ..", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("find .. -name x", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("git diff HEAD~3..HEAD", W, "win32", (), ()),  # 区间，不是路径
    ("echo v1..2", W, "win32", (), ()),
    ("git diff a...b", P, "posix", (), ()),
    # ---- Windows 绝对路径 ----
    ("type E:\\work\\repo\\src\\a.py", W, "win32", (), ()),
    ("type e:/WORK/REPO/src/a.py", W, "win32", (), ()),            # 大小写不敏感
    ('type "E:\\work\\repo\\my docs\\a.txt"', W, "win32", (), ()),  # 带空格的引号路径
    ("type E:\\work\\repo\\..\\secret.txt", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 规范化折叠后越界
    ("type D:\\docs\\a.pdf", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("type E:\\work\\repository\\a.py", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 前缀相似但不是子路径
    ("type E:\\work\\repo", W, "win32", (), ()),                    # 工作区自身
    ("cd E:\\work\\repo\\", W + "\\", "win32", (), ()),             # 工作区根带尾分隔符
    ("type C:\\Users\\me\\a.txt", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("type C:\\Users\\me\\a.txt", None, "win32", (), (OUTSIDE_WORKSPACE,)),  # 无工作区 → 无法确认
    ("curl https://example.com/x", W, "win32", (), ()),             # URL 里的 p:/ 不算
    ("echo at 12:30", W, "win32", (), ()),
    ("dir /s /b", W, "win32", (), ()),                              # 开关不是路径
    ("taskkill /F /PID 1234", W, "win32", (), ()),
    ("robocopy src dst /E", W, "win32", (), ()),
    (r"echo a|findstr /c:\"x\" a.txt", W, "win32", (), ()),         # /c: 是开关，不是盘符
    ("findstr /i /n hello src", W, "win32", (), ()),
    ("wsl cat /mnt/c/Users/me/.ssh/id_rsa", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 交叉引用
    ("cat /cygdrive/e/secret", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ('& "C:\\Program Files\\Git\\bin\\bash.exe" -lc x', W, "win32", PF, ()),        # 受信根内
    ("type C:\\Program Files\\App\\config.yaml", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 未声明受信根
    ("type C:\\Windows\\System32\\config\\SAM", W, "win32", PF, (OUTSIDE_WORKSPACE,)),  # 系统目录不放行
    # ---- UNC ----
    ("dir \\\\server\\share", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ('type "\\\\server\\share\\a.txt"', W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("type \\\\?\\C:\\x", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("ls //fileserver/share", W, "win32", (), (OUTSIDE_WORKSPACE,)),   # 正斜杠 UNC
    ("python -c \"x = n // 2\"", W, "win32", (), ()),                  # 整除不是 UNC
    ("python -c \"x = n //m\"", W, "win32", (), ()),                   # 紧挨字母也不算
    # ---- POSIX 绝对路径 ----
    ("cat /srv/work/repo/a.py", P, "posix", (), ()),
    ("cat /etc/passwd", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /etc/shadow", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /proc/1/environ", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /var/run/secrets/token", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /srv/work/repository/a.py", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("ls /srv/work/repo/../x", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cmd > /dev/null 2>/dev/null", P, "posix", (), ()),           # 设备节点豁免
    ("cat /etc/passwd", None, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("curl https://example.com/a", P, "posix", (), ()),
    ("grep (^|/x) file", P, "posix", (), ()),                      # `|/x`：前缀不在类里，不命中
    ("ls -la / | head", P, "posix", (), (OUTSIDE_WORKSPACE,)),     # 单独的 / 也是离开工作区
    ("cd /", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("expr 4 / 2", P, "posix", (), (OUTSIDE_WORKSPACE,)),          # 已知误报：除法被当成根目录（保守）
    ("/usr/bin/python3 -m pytest", P, "posix", (), ()),            # 系统工具链前缀
    ("/usr/bin/env", P, "posix", (), ()),
    ("/opt/venv/bin/python -V", P, "posix", (), ()),
    # ---- 干净命令 ----
    ("", W, "win32", (), ()),
    ("   ", W, "win32", (), ()),
    ("pytest tests -q", W, "win32", (), ()),
    ("git status --porcelain", W, "win32", (), ()),
    ("npm run build && npm test", W, "win32", (), ()),
    ("pip install -r requirements.txt", W, "win32", (), ()),
    ("git clean -fdx", W, "win32", (), ()),
    (None, W, "win32", (), (UNVERIFIABLE,)),
    (123, W, "win32", (), (UNVERIFIABLE,)),
]


@pytest.mark.parametrize(("command", "workspace", "platform", "trusted", "expected"), CASES,
                         ids=[str(index) for index in range(len(CASES))])
def test_classify(command, workspace, platform, trusted, expected):
    verdict = classify(command, workspace=workspace, platform=platform, trusted_roots=trusted)
    assert verdict.reasons == expected


def test_each_reason_appears_once_and_detail_names_the_trigger():
    verdict = classify("sudo cat /etc/passwd", workspace=P, platform=POSIX)
    assert verdict.reasons == (PRIVILEGE, OUTSIDE_WORKSPACE)
    assert "提权" in verdict.detail and "/etc/passwd" in verdict.detail
    repeated = classify("cat ~/.ssh/x ~/.aws/y", workspace=P, platform=POSIX)
    assert repeated.reasons == (OUTSIDE_WORKSPACE,) and repeated.detail.count("用户目录") == 1


def test_clean_command_has_no_reason_and_no_detail():
    assert classify("git status", workspace=P, platform=POSIX) == BoundaryVerdict()


def test_verdict_is_immutable_and_escapes_derives_from_reasons():
    assert BoundaryVerdict().escapes is False
    assert BoundaryVerdict((PRIVILEGE,)).escapes is True


def test_default_platform_follows_the_interpreter():
    assert default_platform() == (WIN32 if sys.platform == "win32" else POSIX)
```

**不要改的已知误报**（改了会引入漏报）：`expr 4 / 2` 被当成根目录；`git sudo --help` 被当成提权。两者都偏保守，符合「命中只表示应当先问人」。

#### 完成判据

```bash
python -m pytest tests/contracts/test_boundary.py -q -p no:cacheprovider   # 88 passed
python -m pytest tests/architecture -q -p no:cacheprovider                # 新文件不违反 import 规则
python -m ruff check backend/runtime/boundary.py tests/contracts/test_boundary.py --ignore E501,F401,F403,F405
```

---

### T2 · Hermes 边界守卫（适配层）

**目的**：把分类器接到 Hermes 的守卫链后面。挂载点是模块级函数 `terminal_tool._check_all_guards`——内核在每条命令执行前查这个名字（§3.2，全仓库只有一处调用），替换它即可，不改内核文件。

**文件**：新增 `backend/runtime/hermes/boundary.py`、`tests/contracts/test_terminal_boundary.py`。

#### 设计要点

| 决定 | 理由 |
|---|---|
| **先跑内核原判定，未放行则原样返回** | 内核已拦截的命令不二次加工；返回值里可能有 `status: "pending_approval"` 等内核专用字段，不能丢 |
| **只管 `env_type == "local"`** | 隔离容器里的命令不触及宿主工作区；内核对容器也是直接放行 |
| **策略放在 ContextVar** | 适配器用 `contextvars.copy_context()` 把上下文带进工作线程；子 Agent 又从父线程复制上下文，所以子 Agent 的命令自动受同一策略约束 |
| **没有绑定策略就放行** | 不是 EasyChat 发起的调用（例如其他测试直接调内核）行为不变 |
| **「允许会话」= 本 run 内不再询问** | 前端的按钮只有「允许本次」「拒绝」，但后端契约要自洽。注意：内核的会话级批准缓存只服务它自己标记的危险命令，越界命令不经过那个缓存，所以这里必须自己记 |
| **给人看的命令先脱敏** | 内核自己的审批提示在交给回调前会脱敏（`approval.py:2426-2428`）。边界这条路是守卫直接把命令送进审批卡片和日志，必须对齐。分类与执行仍针对真实命令 |
| **安装入口缺失就抛错** | 宁可启动失败，也不能静默失去守卫（fail-closed） |

#### 目标代码（沙箱实跑通过：本任务 11 条测试全过，对着真实的 `approvals.py`、内核 `tools` 包与脱敏函数）

```python
"""宿主命令的工作区边界守卫（Hermes 适配层）。

挂在 Hermes 自己的守卫链之后：hardline / 危险模式 / 审批先由内核判定，被它放行的
命令再过一遍工作区边界——引用了会话工作区之外的位置、或要求提权的命令需要确认。

- 只管宿主执行（``env_type == "local"``）；隔离容器里的命令不受宿主工作区约束；
- 没有绑定策略的调用方（非 EasyChat 发起的 run）不介入；
- 无人值守的 run 拒绝；有人值守且启用审批的 run 阻塞等待本人决议；
- 用户选「允许会话」后，本 run 内不再为越界询问。
"""
from __future__ import annotations

import contextvars
import importlib
import logging
import threading
from dataclasses import dataclass
from typing import Any

from backend.runtime.approvals import ATTENDED_SOURCES, CHOICE_ONCE, CHOICE_SESSION
from backend.runtime.boundary import BoundaryVerdict, classify

logger = logging.getLogger(__name__)

LOCAL_BACKEND = "local"
_LOCK = threading.Lock()
_POLICY: contextvars.ContextVar = contextvars.ContextVar("easychat_boundary_policy", default=None)
_installed = False
_original: Any = None


@dataclass
class BoundaryPolicy:
    """单个 run 的边界策略。``approvals`` 为 None 表示该 run 没有审批通道。"""

    workspace: str | None
    approvals: Any | None
    source: str = ""
    trusted_roots: tuple[str, ...] = ()
    escape_allowed: bool = False  # 用户在本 run 内选过「允许会话」


def bind_policy(policy: BoundaryPolicy) -> contextvars.Token:
    return _POLICY.set(policy)


def reset_policy(token: contextvars.Token) -> None:
    _POLICY.reset(token)


def install() -> None:
    """幂等地把守卫接到 ``terminal_tool._check_all_guards`` 之后。

    入口不存在时抛 ``RuntimeError``：宁可启动失败，也不能静默失去边界守卫。
    """
    global _installed, _original
    terminal_tool = importlib.import_module("tools.terminal_tool")
    with _LOCK:
        if _installed:
            return
        original = getattr(terminal_tool, "_check_all_guards", None)
        if original is None:
            raise RuntimeError("Hermes terminal_tool 缺少 _check_all_guards，无法安装工作区边界守卫")
        _original = original
        terminal_tool._check_all_guards = _guarded
        _installed = True


def uninstall() -> None:
    """还原内核原函数。仅供测试在替换 ``tools.terminal_tool`` 前后使用。"""
    global _installed, _original
    terminal_tool = importlib.import_module("tools.terminal_tool")
    with _LOCK:
        if _installed and getattr(terminal_tool, "_check_all_guards", None) is _guarded:
            terminal_tool._check_all_guards = _original
        _installed = False
        _original = None


def _guarded(command: str, env_type: str, *args: Any, **kwargs: Any) -> dict:
    result = _original(command, env_type, *args, **kwargs)
    if not result.get("approved"):
        return result                      # 内核已拦截或转人工审批：不二次加工
    if env_type != LOCAL_BACKEND:
        return result                      # 隔离容器内的命令不触及宿主工作区
    policy = _POLICY.get()
    if policy is None:
        return result                      # 不是 EasyChat 发起的 run
    verdict = classify(command, workspace=policy.workspace, trusted_roots=policy.trusted_roots)
    if not verdict.escapes or policy.escape_allowed:
        return result
    return _confirm(policy, command, verdict)


def _display(command: str) -> str:
    """给人看的命令文本：与内核自己的审批提示一样先脱敏（内核在 approval.py:2426-2428 这么做）。

    脱敏不可用时隐藏命令文本而不是原样展示：批准者看不到内容可以选择拒绝，
    但不能让密钥因为一次界面展示而泄露。
    """
    try:
        from agent.redact import redact_sensitive_text

        return redact_sensitive_text(command)
    except Exception:  # noqa: BLE001
        return "（命令文本无法脱敏，已隐藏）"


def _confirm(policy: BoundaryPolicy, command: str, verdict: BoundaryVerdict) -> dict:
    reason = verdict.detail or "、".join(verdict.reasons)
    shown = _display(command)
    if policy.approvals is not None and policy.approvals.attended:
        choice = policy.approvals.request(shown, f"命令可能离开会话工作区或要求提权：{reason}")
        if choice == CHOICE_SESSION:
            policy.escape_allowed = True
        if choice in (CHOICE_ONCE, CHOICE_SESSION):
            logger.warning("[boundary] 用户批准越界命令 run_id=%s reasons=%s command=%r",
                           policy.approvals.run_id, verdict.reasons, shown[:160])
            return {"approved": True, "message": None, "user_approved": True, "description": reason}
    logger.warning("[boundary] 拒绝越界命令 run_id=%s source=%s reasons=%s command=%r",
                   getattr(policy.approvals, "run_id", "-"), policy.source, verdict.reasons,
                   shown[:160])
    return {"approved": False, "description": reason, "message": _deny_message(policy, reason)}


def _deny_message(policy: BoundaryPolicy, reason: str) -> str:
    """给模型看的拒绝理由：说清为什么被拒、下一步该做什么，且不许换写法绕过。"""
    head = f"BLOCKED: 这条命令引用了会话工作区之外的位置或要求提权（{reason}）"
    if policy.approvals is not None and policy.approvals.attended:
        return f"{head}，用户没有批准（拒绝或超时）。不要重试，也不要换写法绕过。"
    if policy.source in ATTENDED_SOURCES:
        return (f"{head}。当前部署未启用命令审批，这类命令不会执行。不要重试，也不要换写法绕过；"
                "请只在工作区内操作，或告知用户自行处理该位置。")
    return (f"{head}，而当前执行无人值守、无法请求审批。不要重试，也不要换写法绕过；"
            "请只在工作区内操作，或告知用户改由本人在 Web 端发起并审批。")
```

返回值的形状是内核 `terminal_tool()` 消费的契约（`terminal_tool.py:2387-2421`）：`approved=True` 且带 `user_approved=True` 时，内核会记一句「经用户批准」并清理中断标志；`approved=False` 时内核把 `message` 作为工具结果返回给模型。

#### 测试（`tests/contracts/test_terminal_boundary.py`，新增）

用 `types` 替身顶替 `tools.terminal_tool`，不启动真实 Hermes。测试里的越界命令选 `cat ~/.ssh/id_rsa`、`cd ..`——它们在 win32 和 posix 上**都**判为越界，所以测试与运行平台无关。

```python
"""Hermes 工作区边界守卫契约：挂在内核守卫之后；无人值守拒绝，有人值守等本人决议。"""
from __future__ import annotations

import contextvars
import importlib
import sys
import threading
import time
import types

import pytest

from backend.runtime.approvals import (
    DECISION_ALLOW_ONCE,
    DECISION_ALLOW_SESSION,
    DECISION_DENY,
    ApprovalBroker,
)
from backend.runtime.hermes import boundary
from backend.runtime.hermes.boundary import BoundaryPolicy

APPROVED = {"approved": True, "message": None}
# 在 win32 与 posix 上都判为越界的命令：用户目录引用、父目录引用
ESCAPE = "cat ~/.ssh/id_rsa"


class _FakeTerminal:
    """terminal_tool 替身：记录调用，按脚本返回内核的判定。"""

    def __init__(self, decision: dict | None = None) -> None:
        self.decision = decision if decision is not None else dict(APPROVED)
        self.calls: list[tuple] = []

    def _check_all_guards(self, command, env_type, has_host_access=False):
        self.calls.append((command, env_type, has_host_access))
        return dict(self.decision)


@pytest.fixture
def hermes(monkeypatch):
    module = _FakeTerminal()
    monkeypatch.setitem(sys.modules, "tools.terminal_tool", module)
    boundary.uninstall()
    boundary.install()
    yield module
    boundary.uninstall()


def _guard(command, env_type="local"):
    return importlib.import_module("tools.terminal_tool")._check_all_guards(command, env_type)


def _bind(*, source="wechat", approvals=None):
    return boundary.bind_policy(BoundaryPolicy(
        workspace=r"E:\work\repo", approvals=approvals, source=source))


def _web_run(broker: ApprovalBroker):
    return broker.bind(run_id="run_a", session_id="sess_1", owner_id=7, source="web")


def _wait_pending(broker: ApprovalBroker) -> None:
    deadline = time.monotonic() + 5
    while broker.pending_count() == 0:
        assert time.monotonic() < deadline, "审批请求未进入待决议状态"
        time.sleep(0.005)


def _guard_in_thread(command: str) -> tuple[threading.Thread, dict]:
    """在别的线程里调用守卫。

    ContextVar 不会自动跨线程：新线程从空上下文开始，守卫会看到「未绑定策略」而放行。
    适配器用 ``contextvars.copy_context()`` 把上下文带进工作线程（``adapter.py:292-293``），
    这里必须做同样的事，否则测的不是真实路径。
    """
    box: dict = {}
    context = contextvars.copy_context()
    thread = threading.Thread(target=lambda: box.setdefault("result", context.run(_guard, command)),
                              daemon=True)
    thread.start()
    return thread, box


def test_guard_sits_after_hermes_and_passes_clean_commands(hermes):
    token = _bind()
    try:
        assert _guard("git status --porcelain") == APPROVED
    finally:
        boundary.reset_policy(token)
    assert hermes.calls == [("git status --porcelain", "local", False)]


def test_hermes_rejection_is_returned_untouched(hermes):
    hermes.decision = {"approved": False, "message": "BLOCKED: hardline"}
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(approvals=_web_run(broker))
    try:
        assert _guard(ESCAPE) == hermes.decision
        assert broker.pending_count() == 0      # 内核已拦截：不二次加工，也不产生审批
    finally:
        boundary.reset_policy(token)
        broker.close()


def test_unattended_escape_is_blocked_with_actionable_message(hermes):
    token = _bind()
    try:
        result = _guard(ESCAPE)
    finally:
        boundary.reset_policy(token)
    assert result["approved"] is False
    assert "BLOCKED" in result["message"] and "无人值守" in result["message"]
    assert "status" not in result          # 走内核的 blocked 分支，而不是 pending_approval


def test_web_run_without_approval_channel_is_blocked(hermes):
    token = _bind(source="web")
    try:
        result = _guard(ESCAPE)
    finally:
        boundary.reset_policy(token)
    assert result["approved"] is False and "未启用命令审批" in result["message"]


def test_attended_escape_waits_for_owner_and_reports_user_approval(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE)
    try:
        _wait_pending(broker)
        assert thread.is_alive() and "result" not in box
        request = broker.pending_for_session(7, "sess_1")
        assert request.command == ESCAPE and "离开会话工作区" in request.description
        broker.resolve(owner_id=7, approval_id=request.approval_id, decision=DECISION_ALLOW_ONCE)
        thread.join(5)
        result = box["result"]
        assert result["approved"] is True and result["message"] is None
        assert result["user_approved"] is True                    # 内核据此记录「经用户批准」
        assert result["description"] and result["description"] in request.description
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_attended_deny_blocks_the_command(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE)
    try:
        _wait_pending(broker)
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_DENY)
        thread.join(5)
        assert box["result"]["approved"] is False and "用户没有批准" in box["result"]["message"]
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_allow_session_stops_asking_for_the_rest_of_the_run(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE)
    try:
        _wait_pending(broker)
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_ALLOW_SESSION)
        thread.join(5)
        assert box["result"]["user_approved"] is True
        assert _guard("cd ..") == APPROVED            # 同一 run 内的后续越界不再询问
        assert broker.pending_count() == 0
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_container_backend_and_unbound_context_are_not_guarded(hermes):
    token = _bind()
    try:
        assert _guard(ESCAPE, env_type="docker") == APPROVED
    finally:
        boundary.reset_policy(token)
    assert _guard(ESCAPE) == APPROVED                 # 没有绑定策略：不是 EasyChat 发起的 run


def test_approval_card_and_log_show_a_redacted_command(hermes):
    """命令里带着密钥时，送进审批卡片与日志的是脱敏后的文本（与内核的审批提示对齐）。"""
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    secret = "curl -H \"Authorization: Bearer ghp_abcdefghijklmnopqrstuvwx\" -o ~/out.json https://x"
    thread, box = _guard_in_thread(secret)
    try:
        _wait_pending(broker)
        shown = broker.pending_for_session(7, "sess_1").command
        assert "ghp_abcdefghijklmnopqrstuvwx" not in shown and "***" in shown
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_DENY)
        thread.join(5)
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_install_is_idempotent_and_uninstall_restores_original(monkeypatch):
    module = _FakeTerminal()
    original_function = module._check_all_guards.__func__   # 绑定方法每次访问都是新对象，只能比底层函数
    monkeypatch.setitem(sys.modules, "tools.terminal_tool", module)
    boundary.uninstall()
    boundary.install()
    boundary.install()
    try:
        assert vars(module)["_check_all_guards"] is boundary._guarded
        _guard("git status")
        assert len(module.calls) == 1              # 只包一层：原函数每条命令只被调用一次
    finally:
        boundary.uninstall()
    assert module._check_all_guards.__func__ is original_function   # 还原到内核原函数


def test_install_fails_closed_when_guard_entry_is_missing(monkeypatch):
    module = types.ModuleType("tools.terminal_tool")
    monkeypatch.setitem(sys.modules, "tools.terminal_tool", module)
    boundary.uninstall()
    with pytest.raises(RuntimeError, match="_check_all_guards"):
        boundary.install()
    assert not hasattr(module, "_check_all_guards")   # 安装失败不留半成品
```

夹具为什么先 `uninstall()` 再 `install()`：`install()` 是进程级状态，前一个测试可能装在别的模块对象上。先还原，再装到当前替身上，保证每个测试的起点确定。

#### 完成判据

```bash
python -m pytest tests/contracts/test_terminal_boundary.py -q -p no:cacheprovider   # 11 passed
python -m pytest tests/architecture -q -p no:cacheprovider
python -m ruff check backend/runtime/hermes/boundary.py tests/contracts/test_terminal_boundary.py --ignore E501,F401,F403,F405
```

架构测试在这一步的意义：`boundary.py` 在 `backend/runtime/hermes/` 下，是允许 import Hermes 的目录；但它其实**没有**在模块顶层 import Hermes（只在 `install()` 里按需导入），所以不依赖这条豁免。`backend/runtime/boundary.py` 与 `approvals.py` 不得出现任何 Hermes import。

---

### T3 · 运行时接线：审批闸门、按 run 隔离的审批作用域、边界策略

**目的**：让每个 run 在执行时真正用上前两步的东西。三件事，都在 `backend/runtime/hermes/adapter.py`：

1. 有 `ApprovalBroker` 时，把审批回调从「一律拒绝」换成「交给闸门判定」；
2. 每个 run 用自己的 session key，并在结束时清掉——堵住跨用户串批；
3. 默认绑定边界策略。

**文件**：修改 `backend/runtime/hermes/adapter.py`；在 `tests/contracts/test_runtime.py` **末尾追加**测试（不改既有测试）。

#### 目标代码（沙箱实跑通过：`test_runtime.py` 24 passed，含两条真实 Hermes 启动的测试）

**① imports**（`adapter.py:24-27`，在现有 import 中插入三行）

```python
from backend.context.tool_results.options import RECOVERY_TOOLSET, validate_options
from backend.runtime.approvals import ApprovalBroker
from backend.runtime.contracts import ALWAYS_AVAILABLE_TOOLSET, ExecutionRuntime, RuntimeEvent, RuntimeRequest
from backend.runtime.hermes.boundary import (
    BoundaryPolicy,
    bind_policy,
    install as install_boundary_guard,
    reset_policy,
)
from backend.runtime.hermes.tools import ProjectToolRegistration
from backend.runtime.hermes.usage_bridge import begin_for_run, complete_for_run, diff, snapshot
from backend.shared.context import ExecutionContext
```

**② `__init__`**（`adapter.py:48-74`，整段替换）。相对现状只多了最后三个参数与末尾三行赋值，其余逐字不变：

```python
    def __init__(
        self,
        *,
        hermes_home: Path,
        agent_factory: Callable[[RuntimeRequest, dict[str, Any]], Any] | None = None,
        runner: Callable[[Any, RuntimeRequest, Callable, Callable, Callable], dict] | None = None,
        usage: Any | None = None,
        models: Any | None = None,
        cache_size: int = DEFAULT_AGENT_CACHE_SIZE,
        idle_ttl_seconds: int = DEFAULT_IDLE_TTL_SECONDS,
        approvals: ApprovalBroker | None = None,
        boundary_enforced: bool = True,
        trusted_roots: tuple[str, ...] = (),
    ) -> None:
        self.hermes_home = Path(hermes_home)
        self._project_tools = ProjectToolRegistration(self.hermes_home)
        self._agent_factory = agent_factory  # None → 启动期解析真实 Hermes 工厂
        self._runner = runner  # None → 启动期解析 run_conversation
        self.usage = usage
        self.models = models
        self.cache_size = cache_size
        self.idle_ttl_seconds = idle_ttl_seconds
        self._result_policy = os.environ.get("EASYCHAT_CONTEXT_POLICY", "off").strip()
        if self._result_policy != "off":
            validate_options(self._result_policy)
        self._cache: OrderedDict[tuple, _AgentHandle] = OrderedDict()
        self._by_run: dict[str, _AgentHandle] = {}
        self._executions: set[asyncio.Future[None]] = set()
        self._closed = False
        self._started = False
        # 审批闸门：None = 未启用，需审批命令一律拒绝。
        # 边界守卫默认开启；关闭仅限明确接受的部署（启动日志会记录）。
        self.approvals = approvals
        self._boundary_enforced = bool(boundary_enforced)
        self._trusted_roots = tuple(trusted_roots)
```

`self.approvals` 必须是**公开属性**：bootstrap 用 `getattr(registry.runtime, "approvals", None)` 把同一个闸门交给 AssistantService（T5）。

**③ `startup()`**（`adapter.py:88-98`）

现状：

```python
        try:
            if self._agent_factory is None:
                self._agent_factory = self._default_agent_factory
            if self._runner is None:
                from agent.conversation_loop import run_conversation  # noqa: PLC0415  (Hermes 顶层模块)

                self._runner = self._default_runner(run_conversation)
        except BaseException:
            self._project_tools.close()
            raise
        self._started = True
```

目标（新增 `if self._boundary_enforced:` 整段，放在解析 runner 之后、`except` 之前）：

```python
        try:
            if self._agent_factory is None:
                self._agent_factory = self._default_agent_factory
            if self._runner is None:
                from agent.conversation_loop import run_conversation  # noqa: PLC0415  (Hermes 顶层模块)

                self._runner = self._default_runner(run_conversation)
            if self._boundary_enforced:
                # 入口缺失会抛错并终止启动：宁可起不来，也不能静默失去边界守卫
                install_boundary_guard()
            else:
                logger.warning("终端工作区边界守卫未启用：越出会话工作区的命令不会被拦截")
        except BaseException:
            self._project_tools.close()
            raise
        self._started = True
```

放在 `try` 里的原因：安装失败时与工厂解析失败走同一条清理路径（关掉已注册的项目工具），不留半启动状态。

**④ `execute()`：绑定审批入口**。锚点 `events: queue.Queue = queue.Queue()`（`adapter.py:221`），在它**之后**插入：

```python
        # 审批闸门：未启用（approvals 为 None）时不绑定，需审批命令沿用「一律拒绝」。
        # 决议事件与 run 事件走同一条队列，由同一个事件循环桥接为 RuntimeEvent。
        run_approvals = (
            self.approvals.bind(
                run_id=request.context.run_id, session_id=request.context.session_id,
                owner_id=request.context.principal.user_id, source=request.context.source,
                on_event=lambda kind, payload: events.put((kind, payload)),
            )
            if self.approvals is not None else None
        )
```

**⑤ `execute()`：`_sync_run` 的审批装配**（`adapter.py:243-265`）

现状：

```python
        def _sync_run() -> None:
            # 审计 #2：服务端 run 无人值守，Hermes 的非交互分支会默认放行全部
            # 需审批命令。这里显式离开该分支（interactive 上下文）并注册自动
            # 拒绝回调——良性命令照常执行，被 tirith/危险命令检测标记的命令
            # 一律拒绝；线程本地状态在 finally 里恢复。
            try:
                from tools import terminal_tool
                from tools.approval import reset_hermes_interactive_context, set_hermes_interactive_context

                def _deny_unattended(command, description, **kwargs) -> str:
                    logger.warning(
                        "命令需人工审批但服务端无审批通道，已拒绝 run_id=%s: %s (%s)",
                        request.context.run_id, str(command)[:160], str(description)[:200],
                    )
                    return "deny"

                # 顺序不可换：回调必须先于 interactive 上下文就位，否则装配
                # 中途失败会留下"交互模式+无回调"，内核会走 input() 兜底挂起。
                with ExitStack() as bindings:
                    terminal_tool.set_approval_callback(_deny_unattended)
                    bindings.callback(terminal_tool.set_approval_callback, None)
                    interactive_token = set_hermes_interactive_context(True)
                    bindings.callback(reset_hermes_interactive_context, interactive_token)
                    if manage_results:
```

目标：

```python
        def _sync_run() -> None:
            # 审计 #2：服务端 run 无人值守，Hermes 的非交互分支会默认放行全部
            # 需审批命令。这里显式离开该分支（interactive 上下文）并注册判定
            # 回调——良性命令照常执行；被 tirith/危险命令检测标记的命令经审批闸门：
            # 未启用或无人值守一律拒绝，有人值守（Web）则阻塞等待本人决议。
            # 「本会话允许」按 run 隔离：内核按 session key 缓存会话级批准，缺省
            # key 是进程级 "default"，不隔离会让一个 run 的批准串到所有用户。
            # 线程本地与 contextvar 状态都由 ExitStack 在退出时恢复。
            try:
                from tools import terminal_tool
                from tools.approval import (
                    clear_session,
                    reset_current_session_key,
                    reset_hermes_interactive_context,
                    set_current_session_key,
                    set_hermes_interactive_context,
                )

                def _approval_callback(command, description, **kwargs) -> str:
                    # 内核回调契约：(command, description, *, allow_permanent[, smart_denied])
                    # -> once/session/always/deny。不返回 always：Web 端不得写入进程级永久放行。
                    if run_approvals is None:
                        logger.warning(
                            "命令需人工审批但审批通道未启用，已拒绝 run_id=%s: %s (%s)",
                            request.context.run_id, str(command)[:160], str(description)[:200],
                        )
                        return "deny"
                    return run_approvals.request(command, description)

                # 顺序不可换：回调必须先于 interactive 上下文就位，否则装配
                # 中途失败会留下"交互模式+无回调"，内核会走 input() 兜底挂起。
                with ExitStack() as bindings:
                    terminal_tool.set_approval_callback(_approval_callback)
                    bindings.callback(terminal_tool.set_approval_callback, None)
                    interactive_token = set_hermes_interactive_context(True)
                    bindings.callback(reset_hermes_interactive_context, interactive_token)
                    session_key = f"easychat:{request.context.run_id}"
                    key_token = set_current_session_key(session_key)
                    bindings.callback(reset_current_session_key, key_token)
                    bindings.callback(clear_session, session_key)
                    if self._boundary_enforced:
                        policy_token = bind_policy(BoundaryPolicy(
                            workspace=_session_workspace(request.context),
                            approvals=run_approvals,
                            source=request.context.source,
                            trusted_roots=(*self._trusted_roots, *_program_file_roots()),
                        ))
                        bindings.callback(reset_policy, policy_token)
                    if manage_results:
```

`with` 块之后的代码（`ctx = request.context`、`bind_runtime`、`result = self._runner(...)` 等）**不动**。

清理顺序（ExitStack 后进先出）：还原边界策略 → 清会话批准 → 还原 session key → 还原 interactive → 摘掉回调。每一步都在工作线程自己的上下文里执行。

**⑥ `execute()` 的 `finally`**（`adapter.py:296-308`）。`try` 里是事件循环（不动），只改 `finally` 块——现状只有后两行：

```python
        try:
            ...  # 事件循环：从 queue 取事件并 yield，不动
        finally:
            if self.approvals is not None:
                # run 结束（含消费者取消）：仍在等待的审批一律 deny，不留悬挂的工作线程
                self.approvals.cancel_run(request.context.run_id, reason="run_finished")
            handle.running = False
            self._by_run.pop(request.context.run_id, None)
```

**⑦ `cancel()`**（`adapter.py:315-319`）

现状：

```python
    async def cancel(self, run_id: str) -> None:
        """协作式取消：interrupt 当前请求并中断子 Agent；不宣称同步工具被强杀。"""
        handle = self._by_run.get(run_id)
        if handle is None:
            return
```

目标：

```python
    async def cancel(self, run_id: str) -> None:
        """协作式取消：interrupt 当前请求并中断子 Agent；不宣称同步工具被强杀。"""
        if self.approvals is not None:
            # 等待审批的工作线程必须立刻得到 deny，而不是等到超时
            self.approvals.cancel_run(run_id, reason="cancelled")
        handle = self._by_run.get(run_id)
        if handle is None:
            return
```

注意 `cancel_run` 放在 `handle is None` 判断**之前**：run 可能正处于「等待审批」，此时也必须释放。

**⑧ `aclose()`**（`adapter.py:340-346`）

目标（新增三行，放在 `self._by_run.clear()` 之后）：

```python
    async def aclose(self) -> None:
        self._closed = True
        self._cache.clear()
        self._by_run.clear()
        if self.approvals is not None:
            self.approvals.close()
        # 取消事件消费者后，Hermes 同步线程仍可能调用工具，保留注册直到线程退出。
        if not self._executions:
            self._project_tools.close()
```

`broker.close()` 之后，仍在运行的线程发出的新审批请求也一律立即 `deny`。

**⑨ 模块级辅助函数**（放在 `def _safe_result` 之前）

```python
def _program_file_roots() -> tuple[str, ...]:
    """Windows 系统程序目录：按绝对路径调用已安装工具是正常用法，不算离开工作区。"""
    names = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
    return tuple(root for root in (os.environ.get(name) for name in names) if root)


def _session_workspace(ctx: ExecutionContext) -> str | None:
    """会话的终端工作目录，与内核的解析顺序一致：会话覆盖 → 会话 cd 记录 → 配置默认。

    Web 会话没有会话级覆盖，落到进程默认目录（TERMINAL_CWD 或进程 cwd）。
    解析失败返回 None：分类器把 None 视为「没有已知工作区」，任何绝对路径都需要确认。
    """
    try:
        from agent.runtime_cwd import resolve_agent_cwd
        from tools.terminal_tool import get_session_cwd, resolve_task_overrides

        workspace = (resolve_task_overrides(ctx.session_id).get("cwd")
                     or get_session_cwd(ctx.session_id)
                     or resolve_agent_cwd())
    except Exception:  # noqa: BLE001  解析失败不能让 run 失效；由边界守卫按最严情况处理
        logger.exception("解析会话工作区失败 session=%s", ctx.session_id)
        return None
    return str(workspace) if workspace else None
```

两个有意的取舍，实现时不要改：

- **工作区在 run 开始时解析一次**。用户批准了 `cd D:\docs` 并不会让本 run 的边界移到 `D:\docs`；之后的绝对路径仍按原工作区判定。简单、可预测，且偏严。
- **Web 会话不读进程级的 `cd` 记录**。内核把顶层 Agent 的会话 `cd` 记在进程级的 `"default"` 键下（`terminal_tool.py:2160-2164`、`:2186`），那是跨会话共享的状态，拿它当边界等于让别的会话决定本会话的边界。

#### 测试（追加到 `tests/contracts/test_runtime.py` 末尾）

现有夹具 `_adapter(**kw)` 会把多余的关键字参数原样传给 `HermesRuntimeAdapter`，所以 `approvals=`、`boundary_enforced=` 可以直接用。

```python
# ---- 命令审批闸门 / 审批作用域 / 工作区边界 ------------------------------------------


async def _wait_pending(broker, timeout: float = 10.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while broker.pending_count() == 0:
        assert asyncio.get_running_loop().time() < deadline, "审批请求未进入待决议状态"
        await asyncio.sleep(0.01)


async def _wait_for(seen: dict, key: str, timeout: float = 10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while key not in seen:
        assert asyncio.get_running_loop().time() < deadline, f"工作线程未在预期时间内写入 {key}"
        await asyncio.sleep(0.01)
    return seen[key]


def _callback_runner(seen: dict, *, command: str = "git push --force"):
    """在 run 的工作线程里取审批回调并调用（有人值守时会阻塞到决议）。"""
    def runner(agent, request, on_delta, on_reasoning, on_step):
        from tools import terminal_tool
        from tools.approval import get_current_session_key

        seen["session_key"] = get_current_session_key()
        seen["choice"] = terminal_tool._get_approval_callback()(command, "需要确认的命令")
        return {"final_response": "", "completed": True}

    return runner


def test_unattended_run_denies_approval_and_scopes_session_key_per_run(tmp_path):
    from backend.runtime.approvals import ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=30)
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True
        try:
            events = [event async for event in adapter.execute(_req(ctx=_ctx(source="wechat")))]
            assert [event.kind for event in events] == ["completed"]
        finally:
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "deny"                 # 无人值守：即使有审批闸门也拒绝
    assert broker.pending_count() == 0              # 且不产生待办
    assert seen["session_key"] == "easychat:run_" + "a" * 32   # 「本会话允许」不会串到别的 run


def test_attended_web_run_waits_for_owner_decision(tmp_path):
    from backend.runtime.approvals import EVENT_REQUESTED, EVENT_RESOLVED, ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=30)
    seen = {}
    events = []                                     # 定义在 scenario() 外，run 结束后还要断言

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True

        async def consume():
            async for event in adapter.execute(_req(ctx=_ctx(source="web"))):
                events.append(event)

        consumer = asyncio.ensure_future(consume())
        try:
            await _wait_pending(broker)
            request = broker.pending_for_session(7, "sess_" + "b" * 32)
            assert request.command == "git push --force"
            broker.resolve(owner_id=7, approval_id=request.approval_id, decision="allow-once")
            await consumer
        finally:
            broker.close()
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "once"
    assert [event.kind for event in events] == [EVENT_REQUESTED, EVENT_RESOLVED, "completed"]
    requested = events[0].payload
    assert requested["approval_id"] and requested["run_id"] == "run_" + "a" * 32
    assert events[1].payload["decision"] == "allow-once"


def test_attended_run_without_approval_channel_is_denied(tmp_path):
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen))   # approvals=None：默认部署
        adapter._started = True
        try:
            events = [event async for event in adapter.execute(_req(ctx=_ctx(source="web")))]
            assert [event.kind for event in events] == ["completed"]
        finally:
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "deny"


def test_approval_timeout_denies_and_reports_reason(tmp_path):
    from backend.runtime.approvals import EVENT_REQUESTED, EVENT_RESOLVED, ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=0.05)
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True
        try:
            events = [event async for event in adapter.execute(_req(ctx=_ctx(source="web")))]
            assert [event.kind for event in events] == [EVENT_REQUESTED, EVENT_RESOLVED, "completed"]
            assert events[1].payload["reason"] == "timeout"
        finally:
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "deny"


def test_cancel_releases_pending_approval_as_deny(tmp_path):
    from backend.runtime.approvals import ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=30)
    run_id = "run_" + "e" * 32
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True
        try:
            first = asyncio.ensure_future(
                adapter.execute(_req(ctx=_ctx(run_id=run_id, source="web"))).__anext__())  # Web 来源才会等待决议
            await _wait_pending(broker)
            await adapter.cancel(run_id)
            await first                                  # 第一帧是 approval_requested
            assert await _wait_for(seen, "choice") == "deny"
            assert broker.pending_count() == 0
        finally:
            broker.close()
            await adapter.aclose()

    asyncio.run(scenario())


async def test_unattended_run_blocks_commands_that_leave_the_workspace(tmp_path):
    verdicts = {}

    def runner(agent, request, on_delta, on_reasoning, on_step):
        from tools import terminal_tool

        verdicts["clean"] = terminal_tool._check_all_guards("git status --porcelain", "local")
        verdicts["escape"] = terminal_tool._check_all_guards("cd ..", "local")
        verdicts["container"] = terminal_tool._check_all_guards("cd ..", "docker")
        return {"final_response": "", "completed": True}

    adapter = _adapter(hermes_home=tmp_path / "hermes", runner=runner)
    try:
        await adapter.startup()                         # 真实启动：安装边界守卫
        events = [event async for event in adapter.execute(_req(ctx=_ctx(source="wechat")))]
        assert [event.kind for event in events] == ["completed"]
    finally:
        await adapter.aclose()
    assert verdicts["clean"]["approved"] is True
    assert verdicts["escape"]["approved"] is False and "BLOCKED" in verdicts["escape"]["message"]
    assert verdicts["container"]["approved"] is True


async def test_boundary_guard_can_be_disabled_per_runtime(tmp_path):
    verdicts = {}

    def runner(agent, request, on_delta, on_reasoning, on_step):
        from tools import terminal_tool

        verdicts["escape"] = terminal_tool._check_all_guards("cd ..", "local")
        return {"final_response": "", "completed": True}

    adapter = _adapter(hermes_home=tmp_path / "hermes", runner=runner, boundary_enforced=False)
    try:
        await adapter.startup()
        events = [event async for event in adapter.execute(_req(ctx=_ctx(source="wechat")))]
        assert [event.kind for event in events] == ["completed"]
    finally:
        await adapter.aclose()
    assert verdicts["escape"]["approved"] is True       # 未绑定策略：守卫放行
```

关于最后两条测试的说明：

- 它们让**真实的 Hermes 守卫链**在测试里跑起来（此前的测试只装配、不执行命令）。`cd ..` 选作越界命令，是因为它在所有平台上都越界，且内核不会把它当危险命令。沙箱实跑：两条都通过（干净命令内核放行、`cd ..` 被守卫拦下、`docker` 后端不介入）。如果在别的环境里内核对 `cd ..` 返回了 `approved=False`，换一条同样跨平台的越界命令（如 `ls ../secrets`）；被测属性是**守卫**的行为，不是内核的。
- 如果它们因为环境原因失败（比如临时 `hermes_home` 缺某个配置文件），把失败输出原样写进交付报告，**不要删测试**。
- `test_boundary_guard_can_be_disabled_per_runtime` 不论守卫此前是否已被别的测试装上都能通过：关闭时适配器不绑定策略，已装的守卫对未绑定的调用方是放行的。

#### 完成判据

```bash
python -m pytest tests/contracts/test_runtime.py -q -p no:cacheprovider       # 24 passed：既有 17 个用例原样通过 + 新增 7 个
python -m pytest tests/contracts/test_approvals.py tests/contracts/test_terminal_boundary.py -q -p no:cacheprovider
python -m pytest tests/architecture -q -p no:cacheprovider
python -m ruff check backend/runtime/hermes/adapter.py --ignore E501,F401,F403,F405
```

既有的 `test_unattended_run_requires_approval_setup` 必须原样通过：它断言装配失败时回调被按序安装/摘除（`[True, False]`），新增的 session key 绑定在 interactive 上下文之后，不改变这个顺序。

---

### T4 · 把审批送到前端：事件转发、SSE 帧、决议端点

**目的**：让「有人值守」真的能值守。三个断点各补一段：dispatcher 丢弃未知事件 → 转发；routes 丢弃未知事件 → 转成前端已有的帧类型；`/chat/exec-approval` 恒抛 503 → 接到闸门。**前端一行不改**（契约见 §3.3）。

**文件**：修改 `backend/modules/assistant/{contracts,routes,dispatcher,api,compat}.py`；新增 `tests/contracts/test_exec_approval.py`。

#### 目标代码（沙箱实跑通过：新增 5 passed；`test_web_chat.py`、`test_api_compatibility.py` 的既有用例不变）

**① `contracts.py`**：把 `thread_id` 的旧格式正则从 routes 挪到这里，供 routes 与审批端点共用。

现状（`contracts.py:1-8`）：

```python
from dataclasses import dataclass
from typing import Mapping

from backend.shared.context import Principal
```

目标：

```python
import re
from dataclasses import dataclass
from typing import Mapping

from backend.shared.context import Principal

# 旧版 Web thread_id：<owner_id>_<external_chat_id>（迁移前的会话标识，仍在兼容解析）
LEGACY_THREAD_RE = re.compile(r"^\d+_\d+$")
```

**② `dispatcher.py`**：转发审批事件。锚点 `elif event.kind == "tool_finished":`（`dispatcher.py:232-233`），在它**之后、`elif event.kind == "completed":` 之前**插入：

```python
                elif event.kind in ("approval_requested", "approval_resolved"):
                    # 命令审批：有人值守的 run 正等本人决议，必须立刻送达前端
                    self.events.publish(run_id, event.kind, dict(event.payload))
```

**③ `routes.py`**：三处。

(a) 删掉 `import re` 与第 28 行的 `_LEGACY_THREAD_RE = re.compile(r"^\d+_\d+$")`；在 `from backend.modules.assistant.api import AssistantService` 下面加一行：

```python
from backend.modules.assistant.contracts import LEGACY_THREAD_RE
```

并把 `_resolve_session` 里的 `if _LEGACY_THREAD_RE.match(thread_id):`（`:85`）改成 `if LEGACY_THREAD_RE.match(thread_id):`。

(b) `_stream_events`：在 `elif kind == "completed":`（`:149`）之前插入两个分支：

```python
                elif kind == "approval_requested":
                    assistant.events.flush_token(run_id)
                    yield _sse_frame(seq, {"type": "exec_approval_request", **dict(event.payload)})
                elif kind == "approval_resolved":
                    yield _sse_frame(seq, {"type": "exec_approval_resolved", **dict(event.payload)})
```

`flush_token` 的作用：把审批请求之前的文字先发出去，用户看到的是「模型说到了哪一步 + 审批卡片」，而不是等 run 结束才一起收到。

`exec_approval_request` 的载荷直接用 `ApprovalRequest.public()`（§3.7），前端只读 `approval_id`、`command`、`description` 三个字段，多出来的字段被忽略。`exec_approval_resolved` 是新帧类型，前端 `switch` 落空，无害；留着它是为了以后前端能收起过期的卡片。

**④ `api.py`**：`AssistantService` 持有闸门并提供两个方法。

(a) imports：`from backend.modules.assistant.contracts import RunCommand, RunEvent, RunReceipt` 改为 `from backend.modules.assistant.contracts import LEGACY_THREAD_RE, RunCommand, RunEvent, RunReceipt`；`from backend.shared.errors import BusyError, InvalidInputError, NotFoundError` 加上 `CapabilityUnavailableError`。

(b) `__init__`（`api.py:26-47`）：在 `wait_capacity: int = DEFAULT_WAIT_CAPACITY,` 之后加参数 `approvals: Any | None = None,`；在 `self.wait_capacity = wait_capacity` 之后加 `self.approvals = approvals`。

(c) 新方法，放在 `cancel` 与 `run_status` 之间：

```python
    # ---- 命令执行审批 ---------------------------------------------------------------

    def _approval_session_id(self, principal: Principal, thread_id: str) -> str:
        """审批端点的 thread_id 解析：与会话归属校验一致，但不创建会话。"""
        principal = self.require_chat_access(principal)
        if not thread_id:
            raise InvalidInputError("缺少 thread_id")
        if thread_id.startswith("wx_"):
            raise InvalidInputError("微信会话请走渠道入口")
        if thread_id.startswith("sess_"):
            self.repo.get_session(thread_id, owner_id=principal.user_id)  # 归属校验
            return thread_id
        if LEGACY_THREAD_RE.match(thread_id):
            existing = self.repo.find_session_by_external_chat(principal.user_id, thread_id, source="web")
            if existing is None:
                raise NotFoundError(f"会话不存在: {thread_id}")
            return str(existing["id"])
        raise InvalidInputError(f"无法识别的 thread_id 格式: {thread_id[:40]}")

    def pending_approval(self, principal: Principal, thread_id: str) -> dict[str, Any]:
        """会话当前待决议的命令审批（页面切换后恢复审批卡片）。"""
        principal = self.require_chat_access(principal)
        session_id = self._approval_session_id(principal, thread_id)
        request = self.approvals.pending_for_session(principal.user_id, session_id) if self.approvals else None
        if request is None:
            return {"pending": False, "thread_id": thread_id}
        return {"pending": True, "thread_id": thread_id, **request.public()}

    def resolve_approval(self, principal: Principal, *, thread_id: str, approval_id: str,
                         decision: str) -> dict[str, Any]:
        """由 run 的 owner 决议。身份来自认证后的 Principal，不来自请求体。"""
        principal = self.require_chat_access(principal)
        session_id = self._approval_session_id(principal, thread_id)
        if self.approvals is None:
            raise CapabilityUnavailableError("命令审批未启用（EASYCHAT_EXEC_APPROVAL_ENABLED）")
        self.approvals.resolve(
            owner_id=principal.user_id, approval_id=approval_id, decision=decision,
            session_id=session_id,
        )
        return {"ok": True, "approval_id": approval_id, "decision": decision}
```

与 routes 里 `_resolve_session` 的差别：这里对旧格式 thread_id **只查不建**——有待审批就说明会话已经存在，没理由为一个审批请求新建会话。

**⑤ `compat.py`**：替换两个端点。模块顶部的 import 加 `from pydantic import BaseModel`；模块 docstring 改为「上传复用 files；执行审批转给 Assistant；已移除的反馈接口返回明确能力状态」。

在 `def build_assistant_compat_router(...)` 之前加请求体模型：

```python
class ExecApprovalBody(BaseModel):
    thread_id: str
    approval_id: str
    decision: str  # allow-once / allow-session / deny；合法性由审批闸门校验
```

现状（`compat.py:80-89`）：

```python
    @router.get("/chat/exec-approval/pending")
    async def pending_approval(thread_id: str = "",
                               authorization: Annotated[str | None, Header()] = None):
        _require(authorization)
        return {"pending": False, "thread_id": thread_id}

    @router.post("/chat/exec-approval")
    async def resolve_approval(authorization: Annotated[str | None, Header()] = None):
        _require(authorization)
        raise CapabilityUnavailableError("新架构不在 Web 进程执行宿主机命令")
```

目标：

```python
    @router.get("/chat/exec-approval/pending")
    async def pending_approval(thread_id: str = "",
                               authorization: Annotated[str | None, Header()] = None):
        principal = _require(authorization)
        if not thread_id or assistant is None:
            return {"pending": False, "thread_id": thread_id}
        try:
            return assistant.pending_approval(principal, thread_id)
        except CapabilityUnavailableError:
            # 模块未就绪（如未启用 Hermes）：没有可审批的东西，对前端等同于「无待办」
            return {"pending": False, "thread_id": thread_id}

    @router.post("/chat/exec-approval")
    async def resolve_approval(body: ExecApprovalBody,
                               authorization: Annotated[str | None, Header()] = None):
        principal = _require(authorization)
        if assistant is None:
            raise CapabilityUnavailableError("命令审批服务未就绪")
        return assistant.resolve_approval(
            principal, thread_id=body.thread_id, approval_id=body.approval_id,
            decision=body.decision,
        )
```

`assistant` 在生产中是 `_LazyModule`（§2.5）：模块未就绪时，属性访问抛 `CapabilityUnavailableError`。GET 把它当作「无待办」，保持旧行为；POST 让它自然变成 503，与改造前一致。**不要对 `_LazyModule` 用 `hasattr`**。

#### 测试（`tests/contracts/test_exec_approval.py`，新增）

```python
"""命令审批的 Web 契约：SSE 帧、待决议查询、本人决议；未启用时保持旧行为。"""
from __future__ import annotations

import threading

import httpx
import pytest
from fastapi import FastAPI

from backend.modules.assistant.api import AssistantService
from backend.modules.assistant.compat import build_assistant_compat_router
from backend.modules.assistant.routes import build_web_chat_router
from backend.runtime.approvals import ApprovalBroker
from backend.runtime.contracts import RuntimeEvent
from backend.shared.errors import AppError
from tests.support.rig import make_rig


async def _rig(tmp_path, *, broker: ApprovalBroker | None = None):
    rig = make_rig(tmp_path, seed_access=True)
    rig.assistant = AssistantService(rig.db, runtime=rig.runtime, models=None,
                                     access=rig.access, approvals=broker)
    await rig.assistant.start()
    return rig


def _client(rig) -> httpx.AsyncClient:
    app = FastAPI()

    @app.exception_handler(AppError)
    async def handle(_: object, exc: AppError):
        from fastapi.responses import JSONResponse

        return JSONResponse(exc.to_payload(), status_code=exc.http_status)

    app.include_router(build_web_chat_router(
        rig.assistant, rig.access.authenticate_token, rig.access.consume_sse_ticket))
    app.include_router(build_assistant_compat_router(rig.access.authenticate_token, rig.assistant))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test")


def _headers(rig, user) -> dict:
    return {"Authorization": f"Bearer {rig.access.create_token(user.user_id, f'u{user.user_id}', user.role)}"}


async def _read_sse(rig, client: httpx.AsyncClient, user, thread_id: str) -> str:
    async with client.stream("GET", "/chat/stream", params={
        "message": "推送分支", "thread_id": thread_id, "client_msg_id": "approval-1",
    }, headers=_headers(rig, user)) as response:
        return "".join([chunk async for chunk in response.aiter_text()])


def _request_in_thread(run, command: str = "git push --force"):
    box: dict = {}
    thread = threading.Thread(target=lambda: box.setdefault("choice", run.request(command, "force push")),
                              daemon=True)
    thread.start()
    return thread, box


async def test_approval_events_become_sse_frames(tmp_path):
    rig = await _rig(tmp_path)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        rig.runtime.script_events([
            RuntimeEvent("approval_requested", {
                "approval_id": "ap1", "run_id": "run-1", "session_id": session,
                "command": "git push --force", "description": "force push",
                "timeout_seconds": 120.0, "expires_at": 1.0}),
            RuntimeEvent("approval_resolved", {
                "approval_id": "ap1", "run_id": "run-1", "session_id": session,
                "decision": "allow-once", "reason": "user"}),
            RuntimeEvent("completed", {"result": {"final_response": "已推送", "completed": True}}),
        ])
        async with _client(rig) as client:
            body = await _read_sse(rig, client, user, session)
        assert '"type": "exec_approval_request"' in body and '"approval_id": "ap1"' in body
        assert '"command": "git push --force"' in body
        assert '"type": "exec_approval_resolved"' in body and '"reason": "user"' in body
        assert '"type": "chat_complete"' in body
    finally:
        await rig.aclose()


async def test_without_broker_endpoints_keep_legacy_behaviour(tmp_path):
    rig = await _rig(tmp_path)                       # approvals=None：默认部署
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        async with _client(rig) as client:
            headers = _headers(rig, user)
            pending = await client.get("/chat/exec-approval/pending", params={"thread_id": session},
                                       headers=headers)
            assert pending.status_code == 200 and pending.json()["pending"] is False
            blank = await client.get("/chat/exec-approval/pending", headers=headers)
            assert blank.json() == {"pending": False, "thread_id": ""}
            resolved = await client.post("/chat/exec-approval", headers=headers, json={
                "thread_id": session, "approval_id": "ap1", "decision": "allow-once"})
            assert resolved.status_code == 503                        # 未启用：明确不可用
    finally:
        await rig.aclose()


async def test_owner_resolves_pending_approval_for_their_session(tmp_path):
    broker = ApprovalBroker(timeout_seconds=30)
    rig = await _rig(tmp_path, broker=broker)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        run = broker.bind(run_id="run-1", session_id=session, owner_id=user.user_id, source="web")
        thread, box = _request_in_thread(run)
        async with _client(rig) as client:
            headers = _headers(rig, user)
            pending = (await client.get("/chat/exec-approval/pending", params={"thread_id": session},
                                        headers=headers)).json()
            assert pending["pending"] is True and pending["command"] == "git push --force"
            assert "owner_id" not in pending

            bad = await client.post("/chat/exec-approval", headers=headers, json={
                "thread_id": session, "approval_id": pending["approval_id"], "decision": "always"})
            assert bad.status_code == 422                          # 不存在「永久允许」
            assert thread.is_alive() and broker.pending_count() == 1   # 被拒绝的决议不释放等待

            ok = await client.post("/chat/exec-approval", headers=headers, json={
                "thread_id": session, "approval_id": pending["approval_id"], "decision": "allow-once"})
            assert ok.status_code == 200 and ok.json() == {
                "ok": True, "approval_id": pending["approval_id"], "decision": "allow-once"}
        thread.join(5)
        assert box["choice"] == "once"
    finally:
        broker.close()
        await rig.aclose()


async def test_approval_is_invisible_to_other_users_and_other_threads(tmp_path):
    broker = ApprovalBroker(timeout_seconds=30)
    rig = await _rig(tmp_path, broker=broker)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        other = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        other_thread = await rig.assistant.create_session(user)      # 同一 owner 的另一个会话
        run = broker.bind(run_id="run-1", session_id=session, owner_id=user.user_id, source="web")
        thread, box = _request_in_thread(run)
        async with _client(rig) as client:
            foreign = (await client.get("/chat/exec-approval/pending", params={"thread_id": session},
                                        headers=_headers(rig, other)))
            assert foreign.status_code == 404                          # 他人会话：不泄露存在性
            wrong_thread = await client.post("/chat/exec-approval", headers=_headers(rig, user), json={
                "thread_id": other_thread, "approval_id": broker.pending_for_session(user.user_id, session).approval_id,
                "decision": "allow-once"})
            assert wrong_thread.status_code == 404                    # 会话不符：视为不存在
            assert thread.is_alive() and broker.pending_count() == 1
        broker.cancel_run("run-1")
        thread.join(5)
        assert box["choice"] == "deny"
    finally:
        broker.close()
        await rig.aclose()


async def test_legacy_thread_id_resolves_existing_session_without_creating(tmp_path):
    broker = ApprovalBroker(timeout_seconds=30)
    rig = await _rig(tmp_path, broker=broker)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        legacy = f"{user.user_id}_5"
        await rig.assistant.create_session(user, external_chat_id=legacy)
        async with _client(rig) as client:
            response = await client.get("/chat/exec-approval/pending", params={"thread_id": legacy},
                                        headers=_headers(rig, user))
        assert response.status_code == 200 and response.json()["pending"] is False
        assert len(await rig.assistant.list_sessions(user)) == 1     # 审批查询不新建会话
    finally:
        broker.close()
        await rig.aclose()
```

#### 完成判据

```bash
python -m pytest tests/contracts/test_exec_approval.py tests/contracts/test_web_chat.py tests/contracts/test_api_compatibility.py -q -p no:cacheprovider
python -m pytest tests/architecture -q -p no:cacheprovider
python -m ruff check backend/modules/assistant tests/contracts/test_exec_approval.py --ignore E501,F401,F403,F405
```

`test_api_compatibility.py:123`（Hermes 未启用时 `/chat/exec-approval/pending` 返回 `pending is False`）必须原样通过。

---

### T5 · 开关与装配：settings → bootstrap → 运行时

**目的**：把前面的能力接到部署配置上。审批是能力开关，默认关；边界守卫是守卫，默认开。

**文件**：修改 `backend/platform/settings.py`、`backend/bootstrap.py`；新增 `tests/contracts/test_execution_settings.py`。

#### 开关一览（实现后生效）

| 环境变量 | 默认 | 含义 |
|---|---|---|
| `EASYCHAT_EXEC_APPROVAL_ENABLED` | `false` | 开启后 Web run 可由本人审批需确认的命令；关闭时这类命令一律拒绝 |
| `EASYCHAT_EXEC_APPROVAL_TIMEOUT` | `120` | 等待决议的秒数，必须是 10–900；留空取默认，非法值**终止启动** |
| `EASYCHAT_TERMINAL_BOUNDARY` | `enforce` | 设为 `off`（或 `false`/`0`/`no`）关闭边界守卫 |
| `EASYCHAT_TERMINAL_TRUSTED_ROOTS` | 空 | 额外允许被绝对路径引用的目录，`os.pathsep` 分隔（Windows `;`，Linux `:`） |

超时为什么是报错而不是夹到区间里：非法配置静默变成别的值，等于运维以为设了 5 秒、实际是 10 秒。启动期报错并说明合法范围，和仓库里 `validate_deployment_secret` 拒绝弱密钥是同一种做法。

#### 目标代码（沙箱实跑通过：14 passed，另做了真实启动冒烟）

**① `settings.py`**：在 `@dataclass` 之前加常量与两个解析函数；给 `AppSettings` 加四个字段；`settings_from_environment()` 读环境。

模块级新增。**必须放在 `AppSettings` 类定义之前**：字段的默认值在类定义时求值，常量写在类后面会在 import 时 `NameError`。

```python
DEFAULT_EXEC_APPROVAL_TIMEOUT_SECONDS = 120.0
EXEC_APPROVAL_TIMEOUT_MIN_SECONDS = 10.0
EXEC_APPROVAL_TIMEOUT_MAX_SECONDS = 900.0


def _approval_timeout_seconds(raw: str) -> float:
    """EASYCHAT_EXEC_APPROVAL_TIMEOUT：10–900 内的有限秒数；留空取默认，非法值在启动期报错。"""
    text = (raw or "").strip()
    if not text:
        return DEFAULT_EXEC_APPROVAL_TIMEOUT_SECONDS
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"EASYCHAT_EXEC_APPROVAL_TIMEOUT 必须是数字秒: {raw!r}") from None
    if not EXEC_APPROVAL_TIMEOUT_MIN_SECONDS <= value <= EXEC_APPROVAL_TIMEOUT_MAX_SECONDS:
        raise ValueError(
            f"EASYCHAT_EXEC_APPROVAL_TIMEOUT 必须在 {EXEC_APPROVAL_TIMEOUT_MIN_SECONDS:g} 到 "
            f"{EXEC_APPROVAL_TIMEOUT_MAX_SECONDS:g} 秒之间: {raw!r}")
    return value


def _trusted_roots(raw: str) -> tuple[str, ...]:
    """EASYCHAT_TERMINAL_TRUSTED_ROOTS：os.pathsep 分隔的目录列表。"""
    import os

    return tuple(item.strip() for item in raw.split(os.pathsep) if item.strip())
```

`AppSettings` 在 `code_mode_enabled: bool = False`（`settings.py:65`）之后加：

```python
    code_mode_enabled: bool = False
    # 命令执行审批：有人值守（Web）的 run 可由本人在前端决议需确认的命令。
    # 默认关闭——关闭时需确认的命令一律拒绝；等待超过 exec_approval_timeout_seconds 也拒绝。
    exec_approval_enabled: bool = False
    exec_approval_timeout_seconds: float = DEFAULT_EXEC_APPROVAL_TIMEOUT_SECONDS
    # 终端工作区边界守卫：默认开启。关闭（EASYCHAT_TERMINAL_BOUNDARY=off）后，
    # 越出会话工作区或要求提权的命令不再被拦截。
    terminal_boundary_enforced: bool = True
    # 额外允许被绝对路径引用的目录（os.pathsep 分隔）；Windows 的系统程序目录自动受信
    terminal_trusted_roots: tuple[str, ...] = ()
```

`settings_from_environment()` 在 `code_mode_enabled=flag("EASYCHAT_CODE_MODE_ENABLED"),`（`:119`）之后加：

```python
        code_mode_enabled=flag("EASYCHAT_CODE_MODE_ENABLED"),
        exec_approval_enabled=flag("EASYCHAT_EXEC_APPROVAL_ENABLED"),
        exec_approval_timeout_seconds=_approval_timeout_seconds(
            os.environ.get("EASYCHAT_EXEC_APPROVAL_TIMEOUT", "")),
        terminal_boundary_enforced=not off_flag("EASYCHAT_TERMINAL_BOUNDARY"),
        terminal_trusted_roots=_trusted_roots(os.environ.get("EASYCHAT_TERMINAL_TRUSTED_ROOTS", "")),
```

`off_flag` 是该函数里已有的局部辅助（`settings.py:98`）。`platform/settings.py` **不要** import `backend.runtime`：严格目录的 import 图必须无环，而 runtime 已经依赖 platform 的常量。

**② `bootstrap.py`**：两处。

(a) runtime 装配（`bootstrap.py:223-232`）。

现状：

```python
    # 4) runtime（Hermes 构造/工具基座，不启动 run worker）
    hermes_home = getattr(registry.runtime, "hermes_home", registry.settings.artifacts_dir / "hermes")
    if registry.runtime is None and registry.settings.hermes_enabled:
        from backend.runtime.hermes.adapter import HermesRuntimeAdapter

        registry.runtime = HermesRuntimeAdapter(
            hermes_home=hermes_home,
            usage=registry.usage, models=registry.models,
        )
        await registry.runtime.startup()
```

目标：

```python
    # 4) runtime（Hermes 构造/工具基座，不启动 run worker）
    hermes_home = getattr(registry.runtime, "hermes_home", registry.settings.artifacts_dir / "hermes")
    if registry.runtime is None and registry.settings.hermes_enabled:
        from backend.runtime.approvals import ApprovalBroker
        from backend.runtime.hermes.adapter import HermesRuntimeAdapter

        # 审批闸门：仅在显式启用时构造；不构造 = 运行时对需审批命令一律拒绝
        approvals = None
        if registry.settings.exec_approval_enabled:
            approvals = ApprovalBroker(timeout_seconds=registry.settings.exec_approval_timeout_seconds)
            logger.warning(
                "命令执行审批已启用：Web run 中需确认的命令将等待本人决议，%s 秒无答复即拒绝",
                registry.settings.exec_approval_timeout_seconds,
            )
        if not registry.settings.terminal_boundary_enforced:
            logger.warning("终端工作区边界守卫已关闭（EASYCHAT_TERMINAL_BOUNDARY=off）")
        registry.runtime = HermesRuntimeAdapter(
            hermes_home=hermes_home,
            usage=registry.usage, models=registry.models,
            approvals=approvals,
            boundary_enforced=registry.settings.terminal_boundary_enforced,
            trusted_roots=registry.settings.terminal_trusted_roots,
        )
        await registry.runtime.startup()
```

`logger` 是 `run_startup` 开头已有的局部变量（`bootstrap.py:77`）。

(b) AssistantService 装配（`bootstrap.py:277-283`）：加一个实参。

```python
        registry.assistant = AssistantService(
            db, runtime=registry.runtime, models=registry.models,
            access=registry.access,
            on_run_finished=_make_run_finished(registry),
            profiles=registry.profiles,
            memory=registry.memory,
            approvals=getattr(registry.runtime, "approvals", None),
        )
```

用 `getattr` 是因为测试会向 registry 注入别的运行时（如 `FakeRuntime`），它没有 `approvals` 属性。逆序关闭无需改动：`run_shutdown` 已经调用 `registry.runtime.aclose()`，闸门在那里关闭（T3 ⑧）。

#### 测试（`tests/contracts/test_execution_settings.py`，新增）

```python
"""命令审批与边界守卫的配置契约：审批默认关、守卫默认开、非法超时终止启动。"""
from __future__ import annotations

import os

import pytest

from backend.platform.settings import default_settings, settings_from_environment

NAMES = ("EASYCHAT_EXEC_APPROVAL_ENABLED", "EASYCHAT_EXEC_APPROVAL_TIMEOUT",
         "EASYCHAT_TERMINAL_BOUNDARY", "EASYCHAT_TERMINAL_TRUSTED_ROOTS")


def _clear(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)


def test_defaults_deny_approval_and_enforce_boundary(monkeypatch):
    _clear(monkeypatch)
    settings = settings_from_environment()
    assert settings.exec_approval_enabled is False
    assert settings.exec_approval_timeout_seconds == 120.0
    assert settings.terminal_boundary_enforced is True
    assert settings.terminal_trusted_roots == ()
    factory = default_settings()
    assert factory.exec_approval_enabled is False and factory.terminal_boundary_enforced is True


def test_environment_enables_approval_and_lists_trusted_roots(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_ENABLED", "true")
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_TIMEOUT", "45")
    monkeypatch.setenv("EASYCHAT_TERMINAL_TRUSTED_ROOTS", f"/opt/sdk{os.pathsep} /var/cache ")
    settings = settings_from_environment()
    assert settings.exec_approval_enabled is True
    assert settings.exec_approval_timeout_seconds == 45.0
    assert settings.terminal_boundary_enforced is True          # 未设置 = 开启
    assert settings.terminal_trusted_roots == ("/opt/sdk", "/var/cache")


@pytest.mark.parametrize("value", ["off", "false", "0", "no"])
def test_boundary_guard_can_be_switched_off(monkeypatch, value):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_TERMINAL_BOUNDARY", value)
    assert settings_from_environment().terminal_boundary_enforced is False


@pytest.mark.parametrize("raw", ["0", "-5", "9", "901", "abc", "nan", "inf"])
def test_out_of_range_or_invalid_timeout_stops_startup(monkeypatch, raw):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_TIMEOUT", raw)
    with pytest.raises(ValueError, match="EASYCHAT_EXEC_APPROVAL_TIMEOUT"):
        settings_from_environment()


def test_blank_timeout_falls_back_to_default(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_TIMEOUT", " ")
    assert settings_from_environment().exec_approval_timeout_seconds == 120.0
```

#### 完成判据

```bash
python -m pytest tests/contracts/test_execution_settings.py tests/contracts/test_api_compatibility.py -q -p no:cacheprovider   # 新文件 14 passed
python -m pytest tests/architecture -q -p no:cacheprovider                # settings 未 import runtime，图无环
python -m ruff check backend/platform/settings.py backend/bootstrap.py --ignore E501,F401,F403,F405
```

bootstrap 的接线没有自动化测试（真实 `run_startup` 需要完整环境）。我在沙箱副本里做过一次**离线的真实启动冒烟**，结果如下。它证明装配链路是通的，但不等于页面上点按钮的端到端：

| 检查 | 结果 |
|---|---|
| `settings_from_environment()` 读到 `EASYCHAT_EXEC_APPROVAL_TIMEOUT=45` 与受信根 | 通过 |
| `run_startup()` 之后 `registry.runtime.approvals` 存在，超时 45 秒 | 通过 |
| `registry.assistant.approvals is registry.runtime.approvals`（同一个闸门） | 通过 |
| `terminal_tool._check_all_guards is boundary._guarded`（守卫装在内核上） | 通过 |
| 未绑定策略的调用原样放行 | 通过 |
| 无人值守来源的请求立即 `deny`，不产生待办 | 通过（0.0 秒） |
| `run_shutdown()` 之后 Web 来源的请求立即 `deny`（闸门已关闭） | 通过（0.0 秒） |

冒烟脚本在 `E:\rea\Scientist\scratch\spec_smoke.py`，在仓库根目录直接运行即可（它自己建临时数据目录，不碰现有数据）。实现完成后在**真实仓库**上重跑一次，把输出贴进报告。带界面的端到端冒烟见 §8。

---

### WP-A 完成后的行为对照

| 场景 | 改动前 | 改动后（默认配置） | 开启 `EASYCHAT_EXEC_APPROVAL_ENABLED` 后 |
|---|---|---|---|
| 无人值守 run（微信 / 定时 / 记忆 / 演化 / 超级代理）发出内核标记的命令 | 拒绝 | 拒绝（不变） | 拒绝（不变） |
| 无人值守 run 发出**越界**命令（读 `~/.ssh`、`cd ..`、`sudo …`） | **执行** | 拒绝，模型收到说明 | 拒绝（不变） |
| Web run 发出内核标记的命令 | 拒绝 | 拒绝（不变） | 弹审批卡片，本人决议；超时拒绝 |
| Web run 发出越界命令 | **执行** | 拒绝，提示「未启用命令审批」 | 弹审批卡片，本人决议 |
| 内核在某条路径上返回「本会话允许」 | 回调恒返回 `deny`，所以从未发生过；但内核的缓存键是进程级 `default`，一旦放行就会跨用户生效 | 按 run 隔离，run 结束即清 | 同左 |

影响面：默认只有 `super_admin` 角色持有 `terminal` 工具集（`access/contracts.py:193-200`），所以「Web run 越界命令被拒绝」这条默认行为变化只影响超级管理员，以及被显式授予 `terminal` 的角色。

回退：`EASYCHAT_TERMINAL_BOUNDARY=off` 恢复越界命令照常执行；审批开关保持关闭即与改动前的审批行为一致。两个都不需要改代码。

---

## 5. WP-B：superagent 的证据回执（T6–T7）

贯穿 WP-B 的一条不变量：**检查点是「走到了哪一步」的断言，断言必须带着当时绑定了内容的证据落库。** 模型说完成了不算数，验证命令实际通过才算数。

任务顺序保证每一步做完测试都是绿的：

- **T6** 只做追加（表、数据类、新方法），不碰任何调用方；
- **T7** 让 worker 改用新方法，并修掉 `verified` 的判据、加上内容指纹；
- **T8**（§6）才禁止旧写法，并同步因此合法变化的既有测试。

### T6 · 回执表与推进入口（纯追加）

**文件**：新增 `backend/platform/migrations/0044_superagent_receipts.sql`、`tests/superagent/test_receipts.py`；修改 `backend/modules/superagent/contracts.py`、`backend/modules/superagent/repository.py`。

**动手前先确认编号**：工作区是脏的，别人的在途工作可能已经占了 `0044`。

```bash
ls backend/platform/migrations | tail -5
```

如果已有 `0044_*`，就用下一个空号，并把本文所有写 `0044` 的地方（§6.2、§6.3）换成同一个编号。

#### 目标代码（沙箱实跑通过：本任务 4 passed，迁移相关测试全过）

**① 迁移**（新文件，全文）。风格跟随 `0020_superagent_v2.sql`（建表）与 `0039_research_tasks.sql`（索引）。

```sql
-- 检查点证据回执：检查点只能经 advance_checkpoint 推进，并与证据同事务落库。
-- evidence_sha256 是 evidence_json 规范化后的 SHA-256，用于事后核对「当时的证据」。
CREATE TABLE IF NOT EXISTS superagent_receipts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         TEXT    NOT NULL DEFAULT '',
    attempt_id      TEXT    NOT NULL REFERENCES superagent_attempts(id),
    checkpoint      TEXT    NOT NULL,
    evidence_sha256 TEXT    NOT NULL,
    evidence_json   TEXT    NOT NULL,
    head_sha        TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_superagent_receipts_attempt ON superagent_receipts(attempt_id, id);
```

约束对照（§2.2）：只追加、不含 `executescript`、时间由应用层写入 UTC ISO-8601。一个文件两条语句是允许的（`platform/sqlite.py` 按 `sqlite3.complete_statement` 逐条执行、单事务）。

**② `contracts.py`**：在 `TaskAttempt` 类之后（`contracts.py:208` 之后）加常量与数据类。

```python
# 单条检查点回执的证据上限（规范化 JSON 的字符数）；超出说明证据里塞了不该有的东西
RECEIPT_EVIDENCE_MAX_CHARS = 16000


@dataclass(frozen=True, slots=True)
class CheckpointReceipt:
    """检查点证据回执：推进检查点时同事务落库的内容寻址证据。"""

    receipt_id: int
    task_id: str
    attempt_id: str
    checkpoint: str
    evidence_sha256: str      # evidence_json 的 SHA-256（十六进制）
    evidence_json: str        # 规范化 JSON：键排序 + 紧凑分隔符 + 非 ASCII 原样
    head_sha: str
    created_at: str
```

**③ `repository.py`**：四处改动。

(a) imports：`import json` 上面加 `import hashlib`；从 contracts 的导入里加 `CheckpointReceipt`、`RECEIPT_EVIDENCE_MAX_CHARS`。

(b) 行映射：在 `_attempt(row)` 之后加 `_receipt(row)`。

```python
def _receipt(row: Any) -> CheckpointReceipt:
    d = dict(row)
    return CheckpointReceipt(
        receipt_id=int(d["id"]),
        task_id=str(d["task_id"] or ""),
        attempt_id=str(d["attempt_id"]),
        checkpoint=str(d["checkpoint"]),
        evidence_sha256=str(d["evidence_sha256"]),
        evidence_json=str(d["evidence_json"]),
        head_sha=str(d["head_sha"] or ""),
        created_at=str(d["created_at"]),
    )
```

(c) 新方法：放在 `update_attempt` 与 `finish_attempt` 之间。

```python
    def advance_checkpoint(self, attempt_id: str, checkpoint: str, *, evidence: dict[str, Any],
                           **fields: Any) -> bool:
        """推进检查点并写入证据回执；两者同一事务，缺一不可。

        - 未知检查点、空证据、倒退 → ``ValueError``，不落库；
        - 同一检查点可以追加新回执（先通过命令验证、再通过月报回放）；
        - ``head_sha`` 等列由调用方显式传入。
        返回 False 表示 attempt 行已不存在（此时不写回执）。
        """
        if checkpoint not in CHECKPOINT_ORDER:
            raise ValueError(f"未知检查点: {checkpoint}")
        if not isinstance(evidence, dict) or not evidence:
            raise ValueError(f"推进检查点必须携带证据: {checkpoint}")
        unknown = set(fields) - _ATTEMPT_FIELD_WHITELIST
        if unknown:
            raise ValueError(f"不允许更新字段: {sorted(unknown)}")
        current = self.get_attempt(attempt_id)
        if current is not None and checkpoint != current.checkpoint:
            order = CHECKPOINT_ORDER
            if current.checkpoint in order and order.index(checkpoint) < order.index(current.checkpoint):
                raise ValueError("检查点只能向前推进")
        canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                               default=str)
        if len(canonical) > RECEIPT_EVIDENCE_MAX_CHARS:
            raise ValueError(f"证据过大: {len(canonical)} > {RECEIPT_EVIDENCE_MAX_CHARS}")
        columns = {**fields, "checkpoint": checkpoint}
        now = utc_now_iso()
        assignments = [f"{name}=?" for name in columns]
        assignments.append("updated_at=?")
        params = [*columns.values(), now, attempt_id]
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE superagent_attempts SET {', '.join(assignments)} WHERE id=?",
                params,
            )
            if cur.rowcount != 1:
                return False
            conn.execute(
                "INSERT INTO superagent_receipts(task_id, attempt_id, checkpoint, evidence_sha256, "
                "evidence_json, head_sha, created_at) VALUES(?,?,?,?,?,?,?)",
                (current.task_id if current is not None else "", attempt_id, checkpoint, digest,
                 canonical, str(columns.get("head_sha", current.head_sha if current else "")), now),
            )
            return True

    def receipts_for_attempt(self, attempt_id: str) -> list[CheckpointReceipt]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT * FROM superagent_receipts WHERE attempt_id=? ORDER BY id", (attempt_id,),
            ).fetchall()
        finally:
            conn.close()
        return [_receipt(r) for r in rows]
```

几个有意的取舍：

| 取舍 | 理由 |
|---|---|
| 证据在**事务外**序列化与校验 | 事务体内只做 SQL（§2.2 第 2 条的精神）；序列化抛错时不会留下半截事务 |
| `sort_keys=True` + 紧凑分隔符 | 同一份证据不论字典构造顺序如何，哈希都相同，事后可以重算核对 |
| `default=str` | 证据里混进 `Path` 之类不会让任务失败 |
| 「不倒退」沿用原判据 | 与原 `update_attempt` 完全一致，不改变既有行为 |
| 先 UPDATE 再 INSERT，UPDATE 没命中就不写回执 | 不留指向不存在 attempt 的孤儿回执（外键也会拦，但不如一开始就不写） |

#### 测试（`tests/superagent/test_receipts.py`，新增；T8 会再追加一条）

这个目录受 CI **严格 lint**（§2.4 第二条 ruff 命令），不要留未使用的 import 或变量。

```python
"""superagent 检查点证据回执：无证据不推进、回执与检查点同事务、内容寻址。"""
from __future__ import annotations

import hashlib
import json

import pytest

from backend.modules.superagent.contracts import CK_CODED, CK_PREPARED, CK_VERIFIED
from tests.superagent.test_superagent_service import HEAD1, HEAD2, _rig_with_worker

MISSING_ATTEMPT_ID = "sat_" + "0" * 32


async def _claimed_attempt(rig):
    """建任务并由仓储认领，得到一条 running 的 attempt（不启动 worker）。"""
    service, _, user, _, _ = await _rig_with_worker(rig)
    service.create_task(user, title="t", requirement="r")
    claimed = service.repo.claim_next_task()
    assert claimed is not None
    return service, claimed[1]


async def test_checkpoint_cannot_advance_without_evidence(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    with pytest.raises(ValueError, match="证据"):
        service.repo.advance_checkpoint(attempt.attempt_id, CK_PREPARED, evidence={})
    with pytest.raises(ValueError, match="未知检查点"):
        service.repo.advance_checkpoint(attempt.attempt_id, "done", evidence={"x": 1})
    assert service.repo.get_attempt(attempt.attempt_id).checkpoint == ""
    assert service.repo.receipts_for_attempt(attempt.attempt_id) == []


async def test_advance_writes_checkpoint_and_receipt_together(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    evidence = {"base_sha": HEAD1, "comparison_ref": "origin/main", "workspace_key": "k"}
    assert service.repo.advance_checkpoint(
        attempt.attempt_id, CK_PREPARED, head_sha=HEAD1, evidence=evidence) is True
    stored = service.repo.get_attempt(attempt.attempt_id)
    assert (stored.checkpoint, stored.head_sha) == (CK_PREPARED, HEAD1)
    receipts = service.repo.receipts_for_attempt(attempt.attempt_id)
    assert [(r.checkpoint, r.head_sha, r.task_id) for r in receipts] == [
        (CK_PREPARED, HEAD1, attempt.task_id)]
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert receipts[0].evidence_json == canonical
    assert receipts[0].evidence_sha256 == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert json.loads(receipts[0].evidence_json) == evidence


async def test_same_checkpoint_may_append_a_receipt_but_never_goes_back(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    service.repo.advance_checkpoint(attempt.attempt_id, CK_VERIFIED, head_sha=HEAD1,
                                    evidence={"kind": "commands", "passed": True})
    service.repo.advance_checkpoint(attempt.attempt_id, CK_VERIFIED, head_sha=HEAD2,
                                    evidence={"kind": "ledger_replay", "passed": True})
    receipts = service.repo.receipts_for_attempt(attempt.attempt_id)
    assert [(r.checkpoint, r.head_sha) for r in receipts] == [
        (CK_VERIFIED, HEAD1), (CK_VERIFIED, HEAD2)]
    with pytest.raises(ValueError, match="向前"):
        service.repo.advance_checkpoint(attempt.attempt_id, CK_CODED, evidence={"x": 1})
    assert service.repo.get_attempt(attempt.attempt_id).checkpoint == CK_VERIFIED


async def test_missing_attempt_leaves_no_orphan_receipt(rig) -> None:
    service, _ = await _claimed_attempt(rig)
    assert service.repo.advance_checkpoint(MISSING_ATTEMPT_ID, CK_PREPARED, evidence={"x": 1}) is False
    assert service.repo.receipts_for_attempt(MISSING_ATTEMPT_ID) == []
```

#### 完成判据

```bash
python -m pytest tests/superagent/test_receipts.py tests/storage -q -p no:cacheprovider   # 新 4 条 + 迁移测试全过
python -m ruff check backend/modules/superagent tests/superagent tests/contracts/test_superagent_api.py --ignore E501
```

这一步做完，`tests/storage/test_migration_0014.py:93` **会失败**（它把已应用迁移列表写死到 `0043`）。这是预期的，T8 修（§6.3）。如果你想让每一步都保持全绿，可以现在就做 §6.2 那一行改动。

---

### T7 · worker 改用回执；`verified` 只在通过时记录；验证内容与发布内容绑定

**文件**：修改 `backend/modules/superagent/worker.py`、`backend/modules/superagent/verification.py`、`tests/superagent/fakes.py`；新增 `tests/superagent/test_publish_evidence.py`。

#### 一个必须先知道的坑：两种 git runner 的参数顺序不一样

| runner | 签名 |
|---|---|
| 注入式（`FakeGit`、`GitRunner` 类型别名） | `(cwd, git_args, env_extra, timeout, *args)` |
| 默认实现 `_run_git` | `(cwd, timeout, git_args, env_extra, *args)` |

worker 的 `_git()` 方法内部替你处理了这个差异，但本任务要**绕过 `_git()` 直接调 runner**（因为 `working_tree_id` 需要自己传 `GIT_INDEX_FILE`）。所以 `working_tree_id` 统一采用**注入式**顺序，默认 runner 由 worker 适配（见 (k)）。写错顺序不会报类型错误，只会在运行时把超时当成 git 参数——测试 `test_working_tree_id_…` 就是防这个的。

**第二个坑是既有缺陷，必须先修（见 ② 的 ⓪）**：`_run_git` 算好了环境变量却没有传给子进程。指纹计算依赖 `GIT_INDEX_FILE` 真正到达 git；不修这一行，算指纹会直接把文件暂存进**真实索引**。我把规格放进仓库的沙箱副本实跑时，正是真实 git 的那条测试抓到了它（跑完之后 `git status` 从「未暂存」变成了「已暂存」）。

#### 目标代码（沙箱实跑通过：`tests/superagent` 全过，含两条真实 git 测试；指纹算法另在仓库外用真实 git 2.53 验证过）

**① `verification.py`**：imports 加 `os`、`tempfile`；加常量 `DEFAULT_TREE_TIMEOUT_SECONDS = 120.0`；`VerifyResult` 加一个方法；文件末尾加异步函数。

`VerifyResult` 的方法（放在 `summary_text` 之后）：

```python
    def unverified_warning(self) -> str:
        """配置了验证却没通过时的显式警示；用于仍按策略发布的草稿。"""
        if self.configured and not self.passed:
            return "⚠️ 验证未通过（按 allow_unverified_draft 策略发布草稿，本次提交未经有效验证）"
        return ""
```

新函数：

```python
async def working_tree_id(
    run, *, workspace: Path, git_args: tuple[str, ...] = (),
    env_extra: dict[str, str] | None = None, timeout: float = DEFAULT_TREE_TIMEOUT_SECONDS,
) -> str:
    """工作内容指纹：把当前工作树全部提交后得到的 tree 对象 id。

    用临时索引（``GIT_INDEX_FILE``）执行 ``git add -A -- .`` + ``write-tree``：
    - 不触碰仓库的真实索引和工作区；
    - 遵守 .gitignore，包含未跟踪文件与删除；
    - 控制端 ``git add -A && commit`` 之后再算一次应与它相等，不等即验证之后内容变了。
    ``run`` 的签名与注入式 git runner 一致：(cwd, git_args, env_extra, timeout, *args)。
    """
    with tempfile.TemporaryDirectory(prefix="easychat-treeid-") as temp:
        scoped = dict(env_extra or {})
        scoped["GIT_INDEX_FILE"] = os.path.join(temp, "index")
        tree_id = ""
        for args in (("add", "-A", "--", "."), ("write-tree",)):
            code, out, err = await run(workspace, git_args, scoped, timeout, *args)
            if code != 0:
                raise RuntimeError(f"git {' '.join(args)} 失败：{(err or out).strip()[:500]}")
            if args[0] == "write-tree":
                tree_id = out.strip()
        if not tree_id:
            raise RuntimeError("git write-tree 未返回 tree id")
        return tree_id
```

为什么用 tree id 而不是别的东西当「内容身份」：`git status` 不是内容；对 diff 求哈希会漏掉未跟踪文件、又对换行敏感。tree id 是 git 自己算的内容身份，控制端提交后 `HEAD^{tree}` 可以直接比较。我用真实 git（2.53，本机开着 autocrlf）验证过：修改已跟踪文件 + 新增未跟踪文件 + 新增被忽略文件的情况下，临时索引算出的 id 与「`git add -A && commit` 之后的 `HEAD^{tree}`」相等，真实索引没有被触碰，内容再变则不等。复现脚本在 `E:\rea\Scientist\scratch\treeid_check.py`。

**② `worker.py`**：一共 17 处编辑，全部给出锚点与前后对照。

⓪ **`_run_git`：把算好的环境变量真的传给子进程**（`worker.py:902-913`）。指纹计算的前提，也是 §1.2 的 C1。

现状：

```python
    env = dict(os.environ)
    env.update(env_extra)
    argv = [git_exe, *git_args, *args]
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd) if cwd is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # POSIX:独立进程组,超时回收对整组发信号,git 派生的孙进程随组终止。
            start_new_session=sys.platform != "win32",
        )
```

目标（只加一行 `env=env,`）：

```python
    env = dict(os.environ)
    env.update(env_extra)
    argv = [git_exe, *git_args, *args]
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # POSIX:独立进程组,超时回收对整组发信号,git 派生的孙进程随组终止。
            start_new_session=sys.platform != "win32",
        )
```

函数 docstring 里本来就写着「受控环境」，`env` 也确实算了出来，只是漏传。回归测试就是 T7 测试里的真实 git 那条：它断言算完指纹后 `git status --porcelain` 不变。**行为变化**：`git_auth_env(token)` 给出的 `CRED_ENV` 从此真正到达 git 及其拉起的凭据 helper——这正是 `credentials.py` 的设计意图，但要如实告知所有者（§1.2 的 C1）。

(a) imports（`worker.py:75`）：

```python
from backend.modules.superagent.verification import load_verify_commands, run_verification, working_tree_id
```

(b) 模块 docstring（`worker.py:13-14`）。

现状：

```text
- 发布检查点按 prepared/coded/verified/push_intent/pushed/pr_intent/pr_created
  推进；push 成功后崩溃 → 重试新 attempt 时按 remote 分支与已有 PR 对账复用；
```

目标：

```text
- 发布检查点按 prepared/coded/verified/push_intent/pushed/pr_intent/pr_created
  推进，每次推进都写证据回执；verified 只在验证真正通过时记录，并绑定验证时的
  工作内容指纹，控制端提交后内容不一致则拒绝发布；
  push 成功后崩溃 → 重试新 attempt 时按 remote 分支与已有 PR 对账复用；
```

(c) `_run_phases`，prepared（`worker.py:281`）。

现状：

```python
        self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PREPARED, head_sha=base_sha)
```

目标：

```python
        self.service.repo.advance_checkpoint(
            attempt.attempt_id, CK_PREPARED, head_sha=base_sha,
            evidence={"base_sha": base_sha, "comparison_ref": comparison_ref,
                      "workspace_key": workspace_key(ref, task.task_id)},
        )
```

(d) `_run_phases`，coded（`worker.py:325`）。`rev-parse HEAD` 从 verifying 阶段**挪到**这里。

现状：

```python
        self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_CODED)
```

目标：

```python
        coded_head = (await self._git(workspace, GIT_DEFAULT_TIMEOUT, git_args, env_extra,
                                      "rev-parse", "HEAD"))[1].strip()
        self.service.repo.advance_checkpoint(
            attempt.attempt_id, CK_CODED, head_sha=coded_head,
            evidence={"run_id": request.run_id, "completed": True,
                      "tool_steps": len(outcome.progress_events), "head_sha": coded_head},
        )
```

(e) `_run_phases`，verifying（`worker.py:350-371`）。**这是 B1、B2 两个缺口的修复点。**

现状：

```python
        # ---- verifying ----
        self._enter_phase(task, attempt, PHASE_VERIFYING)
        coded_head = (await self._git(workspace, GIT_DEFAULT_TIMEOUT, git_args, env_extra,
                                      "rev-parse", "HEAD"))[1].strip()
        verify_result = await run_verification(
            commands=verify_commands, workspace=workspace,
            artifacts_dir=self._verify_artifacts_dir(task, attempt),
            head_sha=coded_head, git_runner=self._git_runner, token=token,
        )
        self._assert_live(task.task_id, attempt)
        head_after_verify = (await self._git(workspace, GIT_DEFAULT_TIMEOUT, git_args, env_extra,
                                             "rev-parse", "HEAD"))[1].strip()
        if head_after_verify != coded_head:
            raise RuntimeError("验证阶段改变了 HEAD（验证命令不得提交代码），拒绝发布")
        if verify_result.configured:
            self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_VERIFIED)
            self.service.append_event(
                task.task_id, "progress",
                "验证通过" if verify_result.passed else f"验证未通过：{verify_result.failure_reason}",
            )
        else:
            self.service.append_event(task.task_id, "progress", "未配置验证命令")
```

目标：

```python
        # ---- verifying ----
        self._enter_phase(task, attempt, PHASE_VERIFYING)
        verify_result = await run_verification(
            commands=verify_commands, workspace=workspace,
            artifacts_dir=self._verify_artifacts_dir(task, attempt),
            head_sha=coded_head, git_runner=self._git_runner, token=token,
        )
        self._assert_live(task.task_id, attempt)
        head_after_verify = (await self._git(workspace, GIT_DEFAULT_TIMEOUT, git_args, env_extra,
                                             "rev-parse", "HEAD"))[1].strip()
        if head_after_verify != coded_head:
            raise RuntimeError("验证阶段改变了 HEAD（验证命令不得提交代码），拒绝发布")
        verified_tree = ""
        if verify_result.passed:
            # 只有验证真正通过才记 verified；回执同时绑定「验证时的提交」与「验证时的工作内容」
            verified_tree = await self._working_tree(workspace, git_args, env_extra)
            self.service.repo.advance_checkpoint(
                attempt.attempt_id, CK_VERIFIED, head_sha=coded_head,
                evidence={"kind": "commands", "head_sha": coded_head, "tree_sha": verified_tree,
                          "commands": verify_result.commands,
                          "artifacts_dir": verify_result.artifacts_dir},
            )
        self.service.append_event(
            task.task_id, "progress",
            "验证通过" if verify_result.passed else (
                f"验证未通过：{verify_result.failure_reason}" if verify_result.configured
                else "未配置验证命令"),
        )
```

读法：判据从 `configured` 改成 `passed`。未配置（`passed=False, configured=False`）或验证失败时，不写 `verified`，也不计算指纹（没有通过，就没有可绑定的内容）。之后的三种走向不变：禁止草稿则 `verification_failed` 受阻；允许草稿则继续发布，但带着 (j) 的明示。

(f) `_publish` 的签名与调用点。

签名（`worker.py:468-471`）加一个**仅限关键字**的参数，放在最后：

```python
    async def _publish(
        self, task: SuperagentTask, attempt: TaskAttempt, plan: _PublishContext,
        outcome: Any, verify_result: Any, correction: LedgerCorrection | None = None,
        *, verified_tree: str = "",
    ) -> None:
        ...  # 函数体不动，改动见 (g)(h)(i)(j)
```

调用点（`worker.py:392`）：

```python
        await self._publish(task, attempt, plan, outcome, verify_result, correction,
                            verified_tree=verified_tree)
```

(g) `_publish`，控制端提交之后（`worker.py:502-504`）。**这是「发布的内容等于验证的内容」的检查点。**

现状：

```python
        head_sha = (await self._git(workspace, GIT_DEFAULT_TIMEOUT, git_args, env_extra,
                                    "rev-parse", "HEAD"))[1].strip()
        self.service.repo.update_attempt(attempt.attempt_id, head_sha=head_sha)
```

目标（在其后追加整段）：

```python
        head_sha = (await self._git(workspace, GIT_DEFAULT_TIMEOUT, git_args, env_extra,
                                    "rev-parse", "HEAD"))[1].strip()
        self.service.repo.update_attempt(attempt.attempt_id, head_sha=head_sha)
        if verified_tree:
            # 发布的内容必须等于验证通过时的内容：验证之后工作区再有任何变化都拒绝发布。
            # 此时即使有本地提交也没有推送；重试时 _prepare_workspace 会强制回到起始提交。
            published_tree = await self._working_tree(workspace, git_args, env_extra)
            if published_tree != verified_tree:
                await self._block(
                    task, attempt, "content_changed_after_verification",
                    "验证通过后工作区内容发生了变化，拒绝发布未经同一验证的提交。请重试任务。",
                    head_sha=head_sha, verification_ref=verify_result.artifacts_dir,
                )
                return
```

为什么放在提交之后而不是之前：提交之后工作区是干净的，这时算出的指纹就是「将要推送的提交」的内容，直接可比。放在之前比，就只能比工作区，比不到「提交动作本身是否带进了别的东西」（比如被 `git add -A` 顺带提交的文件）。

(h) `_publish`，月报回放通过（`worker.py:529`）。

现状：

```python
            self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_VERIFIED)
```

目标（同一检查点追加第二类证据）：

```python
            self.service.repo.advance_checkpoint(
                attempt.attempt_id, CK_VERIFIED, head_sha=head_sha,
                evidence={"kind": "ledger_replay", "head_sha": head_sha,
                          "baseline_passed": correction.target.get("passed"),
                          "candidate_passed": candidate.get("passed"),
                          "cases": [{"id": case.get("id"), "passed": case.get("passed")}
                                    for case in candidate.get("cases", [])]},
            )
```

(i) `_publish`，四个发布检查点（`worker.py:535`、`:539-541`、`:547`、`:573-576`）。

| 位置 | 现状 | 目标 |
|---|---|---|
| push_intent | `self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PUSH_INTENT)` | 见下 |
| pushed | `self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PUSHED, remote_head_sha=head_sha,)` | 见下 |
| pr_intent | `self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PR_INTENT)` | 见下 |
| pr_created | `self.service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PR_CREATED, pr_number=pr.number, pr_url=pr.html_url,)` | 见下 |

```python
        self.service.repo.advance_checkpoint(
            attempt.attempt_id, CK_PUSH_INTENT, head_sha=head_sha,
            evidence={"head_sha": head_sha, "branch": plan.branch, "base_branch": plan.base_branch},
        )
```

```python
        self.service.repo.advance_checkpoint(
            attempt.attempt_id, CK_PUSHED, head_sha=head_sha, remote_head_sha=head_sha,
            evidence={"head_sha": head_sha, "remote_head_sha": head_sha, "branch": plan.branch},
        )
```

```python
        self.service.repo.advance_checkpoint(
            attempt.attempt_id, CK_PR_INTENT, head_sha=head_sha,
            evidence={"head_sha": head_sha, "branch": plan.branch, "base_branch": plan.base_branch,
                      "existing_pr": original_pr.number if original_pr is not None else None},
        )
```

```python
        self.service.repo.advance_checkpoint(
            attempt.attempt_id, CK_PR_CREATED, pr_number=pr.number, pr_url=pr.html_url,
            head_sha=head_sha,
            evidence={"head_sha": head_sha, "pr_number": pr.number, "pr_url": pr.html_url,
                      "pr_state": pr_state},
        )
```

`original_pr` 在 push_intent 之前已解析（`worker.py:532`），`pr_state` 在两个分支里都已赋值（`:563-564`、`:572`）。

(j) `_publish` 的回执文字（`worker.py:579-580`）与 `_pr_body`（`worker.py:854-855`）。验证没通过却按策略发布时，必须说出来。

现状（`_publish`）：

```python
        verify_note = (verify_result.summary_text() if verify_result.configured
                       else "⚠️ 未配置验证命令（未经控制端验证）")
```

目标：

```python
        verify_note = (verify_result.summary_text() if verify_result.configured
                       else "⚠️ 未配置验证命令（未经控制端验证）")
        if verify_result.unverified_warning():
            verify_note = f"{verify_result.unverified_warning()}\n{verify_note}"
```

现状（`_pr_body`）：

```python
        parts += ["## 验证", "", (verify_result.summary_text() if verify_result.configured
                                 else "⚠️ 仓库未配置验证命令，本次 Draft PR 未经控制端验证"), ""]
```

目标：

```python
        verification = (verify_result.summary_text() if verify_result.configured
                        else "⚠️ 仓库未配置验证命令，本次 Draft PR 未经控制端验证")
        if verify_result.unverified_warning():
            verification = f"{verify_result.unverified_warning()}\n{verification}"
        parts += ["## 验证", "", verification, ""]
```

(k) 新方法 `_working_tree`：放在 `_git` 之后。它把默认 runner 适配成注入式顺序（见本节开头的坑）。

```python
    async def _working_tree(self, workspace: Path, git_args: tuple[str, str],
                            env_extra: dict[str, str]) -> str:
        """工作内容指纹；与 _git 走同一个 git runner（测试可注入 FakeGit）。"""
        if self._git_runner is not None:
            run = self._git_runner
        else:
            async def _default_runner(cwd, git_args_, env_extra_, timeout_, *args):
                return await _run_git(cwd, timeout_, git_args_, env_extra_, *args)

            run = _default_runner
        return await working_tree_id(run, workspace=workspace, git_args=git_args,
                                     env_extra=env_extra)
```

(17 处 = ⓪ 一处、(a)(b)(c)(d)(e) 各一、(f) 两处、(g)(h) 各一、(i) 四处、(j) 两处、(k) 一处。)

**③ `fakes.py`**：`FakeGit` 增加 `write-tree` 的脚本应答，语义与 `heads` 相同（按序消费，用完后停在最后一个）。三处小改动，都是精确片段。

(a) 字段。

现状：

```python
    heads: list[str] = field(default_factory=lambda: ["b" * 40])
```

目标：

```python
    heads: list[str] = field(default_factory=lambda: ["b" * 40])
    trees: list[str] = field(default_factory=lambda: ["d" * 40])  # write-tree 应答：验证后、提交后各取一个
```

(b) 游标（在 `__post_init__` 末尾）。

现状：

```python
        self._head_index = 0
```

目标：

```python
        self._head_index = 0
        self._tree_index = 0
```

(c) 应答分支：放在 `rev-parse` 分支之后、`status` 分支之前。

现状：

```python
        if args[0] == "status":
            return 0, self.status, ""
```

目标：

```python
        if args[0] == "write-tree":
            value = self.trees[min(self._tree_index, len(self.trees) - 1)]
            self._tree_index += 1
            return 0, value, ""
        if args[0] == "status":
            return 0, self.status, ""
```

再把类 docstring 里的「按脚本应答 rev-parse/status/diff」改成「按脚本应答 rev-parse/write-tree/status/diff」。`git add -A -- .` 落到末尾的默认应答 `(0, "", "")`，不用改。

既有测试不受影响：`rev-parse` 的调用次数不变（挪了位置，数量相同），而 `write-tree` 只在验证通过时才被调用，既有测试都没有配置验证命令。

#### 测试（`tests/superagent/test_publish_evidence.py`，新增）

worker 级测试用替身注入验证结果（不真的跑命令），只验证 worker 对各结果的**记账与发布决策**；最后一条用真实 git 验证指纹算法本身。

```python
"""发布证据契约：verified 只在验证通过时记录；验证内容与发布内容绑定；未验证的草稿明示。"""
from __future__ import annotations

import json
import shutil

import pytest

from backend.modules.superagent import worker as worker_module
from backend.modules.superagent.contracts import CK_CODED, CK_VERIFIED, TASK_BLOCKED, TASK_SUCCEEDED
from backend.modules.superagent.verification import VerifyResult, working_tree_id
from backend.modules.superagent.worker import _run_git
from tests.superagent.fakes import FakeGit, FakePRClient, FakeRunner, make_outcome
from tests.superagent.test_superagent_service import HEAD1, HEAD2, _rig_with_worker, _wire

VERIFY_PROFILE = json.dumps([{"name": "tests", "command": "pytest -q"}])


def _fake_verification(monkeypatch, *, passed: bool) -> None:
    """替换 worker 看到的 run_verification：不执行命令，直接给出配置了且通过/失败的结果。"""

    async def fake(**kwargs):
        return VerifyResult(
            passed=passed, configured=True, head_sha=kwargs["head_sha"],
            commands=[{"name": "tests", "command": "pytest -q", "exit_code": 0 if passed else 1,
                       "elapsed_seconds": 0.2, "timed_out": False, "required": True, "log": "tests.log"}],
            artifacts_dir=str(kwargs["artifacts_dir"]),
            failure_reason="" if passed else "验证命令失败：tests（exit 1）",
        )

    monkeypatch.setattr(worker_module, "run_verification", fake)


async def _run_task(rig, monkeypatch, *, passed: bool, trees=None, allow_unverified=None):
    """配置验证命令 → 跑一次任务。返回 (service, task, git, pr_client)。"""
    service, admin, user, worker, _ = await _rig_with_worker(rig)
    service.update_settings(admin, verify_profile=VERIFY_PROFILE)
    if allow_unverified is not None:
        service.update_settings(admin, allow_unverified_draft=allow_unverified)
    _fake_verification(monkeypatch, passed=passed)
    task = service.create_task(user, title="t", requirement="r")
    pr_client = FakePRClient()
    git = FakeGit(status=" M app.py\n", heads=[HEAD1, HEAD1, HEAD1, HEAD2],
                  trees=list(trees or ["d" * 40]))
    _wire(worker, git=git, runner=FakeRunner(make_outcome("done")), pr=pr_client)
    assert await worker.tick() == 1
    return service, task, git, pr_client


def _receipts(service, task) -> list:
    attempt = service.repo.attempts_for_task(task.task_id)[0]
    return service.repo.receipts_for_attempt(attempt.attempt_id)


async def test_passed_verification_is_recorded_with_content_tree(rig, monkeypatch) -> None:
    service, task, git, _ = await _run_task(rig, monkeypatch, passed=True)
    assert service.task(task.task_id).status == TASK_SUCCEEDED
    receipts = _receipts(service, task)
    assert [r.checkpoint for r in receipts] == [
        "prepared", "coded", "verified", "push_intent", "pushed", "pr_intent", "pr_created"]
    verified = next(r for r in receipts if r.checkpoint == CK_VERIFIED)
    evidence = json.loads(verified.evidence_json)
    assert evidence["kind"] == "commands" and evidence["tree_sha"] == "d" * 40
    assert evidence["commands"][0]["exit_code"] == 0
    assert evidence["head_sha"] == verified.head_sha == HEAD1
    # 内容指纹算了两次：验证通过后一次、控制端提交后一次
    assert [c for c in git.calls if c[0] == "write-tree"] == [("write-tree",), ("write-tree",)]
    assert git.calls.count(("add", "-A", "--", ".")) == 2


async def test_failed_verification_never_counts_as_verified_even_if_draft_is_allowed(
        rig, monkeypatch) -> None:
    service, task, git, pr_client = await _run_task(rig, monkeypatch, passed=False)  # 默认允许未验证草稿
    assert service.task(task.task_id).status == TASK_SUCCEEDED          # 按策略发布草稿……
    assert CK_VERIFIED not in [r.checkpoint for r in _receipts(service, task)]   # ……但账本不记 verified
    assert "验证未通过" in pr_client.created[0]["body"]                   # ……且 PR 正文明示
    assert not any(c[0] == "write-tree" for c in git.calls)             # 没有通过，就没有可绑定的内容


async def test_failed_verification_blocks_when_unverified_drafts_are_disallowed(
        rig, monkeypatch) -> None:
    service, task, git, _ = await _run_task(rig, monkeypatch, passed=False, allow_unverified=False)
    assert service.task(task.task_id).status == TASK_BLOCKED
    attempt = service.repo.attempts_for_task(task.task_id)[0]
    assert attempt.error_code == "verification_failed"
    assert attempt.checkpoint == CK_CODED                              # 没有证据就不推进
    assert CK_VERIFIED not in [r.checkpoint for r in _receipts(service, task)]
    assert not any(command[0] == "push" for command in git.calls)


async def test_content_changed_after_verification_is_not_published(rig, monkeypatch) -> None:
    service, task, git, pr_client = await _run_task(
        rig, monkeypatch, passed=True, trees=["d" * 40, "9" * 40])   # 提交后的指纹与验证时不同
    assert service.task(task.task_id).status == TASK_BLOCKED
    attempt = service.repo.attempts_for_task(task.task_id)[0]
    assert attempt.error_code == "content_changed_after_verification"
    assert "push_intent" not in [r.checkpoint for r in _receipts(service, task)]
    assert not any(command[0] == "push" for command in git.calls)     # 没有推送
    assert pr_client.created == []                                    # 也没有建 PR


@pytest.mark.skipif(shutil.which("git") is None, reason="需要 git")
async def test_working_tree_id_equals_committed_tree_and_detects_drift(tmp_path) -> None:
    async def git(cwd, *args):
        code, out, err = await _run_git(cwd, 60.0, (), {}, *args)
        assert code == 0, err
        return out.strip()

    async def runner(cwd, git_args, env_extra, timeout, *args):       # 默认 runner 的注入式适配
        return await _run_git(cwd, timeout, git_args, env_extra, *args)

    repo = tmp_path / "repo"
    repo.mkdir()
    await git(repo, "init", "-q", "-b", "main")
    await git(repo, "config", "user.name", "t")
    await git(repo, "config", "user.email", "t@t.local")
    (repo / "tracked.txt").write_text("one\n", encoding="utf-8")
    await git(repo, "add", "tracked.txt")
    await git(repo, "commit", "-q", "-m", "base")
    # 代理的工作：改已跟踪文件、加未跟踪文件、加被忽略的文件
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    (repo / "tracked.txt").write_text("one\ntwo\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "new.py").write_text("print('x')\n", encoding="utf-8")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "c.pyc").write_bytes(b"\x00")

    status_before = await git(repo, "status", "--porcelain")
    fingerprint = await working_tree_id(runner, workspace=repo)
    assert await git(repo, "status", "--porcelain") == status_before   # 真实索引未被触碰
    assert await git(repo, "diff", "--cached", "--name-only") == ""

    await git(repo, "add", "-A")                                       # 控制端提交
    await git(repo, "commit", "-q", "-m", "agent work")
    assert await git(repo, "rev-parse", "HEAD^{tree}") == fingerprint  # 发布的内容 == 指纹

    (repo / "src" / "new.py").write_text("print('changed')\n", encoding="utf-8")
    assert await working_tree_id(runner, workspace=repo) != fingerprint  # 验证之后再改 → 不等


@pytest.mark.skipif(shutil.which("git") is None, reason="需要 git")
async def test_real_git_runner_delivers_environment_to_the_subprocess(tmp_path) -> None:
    """_run_git 必须把 env_extra 传给子进程：凭据 helper 与 GIT_INDEX_FILE 都依赖它。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    code, _, err = await _run_git(repo, 60.0, (), {}, "init", "-q", "-b", "main")
    assert code == 0, err
    code, out, err = await _run_git(repo, 60.0, (), {
        "GIT_COMMITTER_NAME": "Probe", "GIT_COMMITTER_EMAIL": "probe@example.com",
    }, "var", "GIT_COMMITTER_IDENT")
    assert code == 0, err
    assert "Probe <probe@example.com>" in out                 # 没传 env 时这里会是全局配置里的身份
```

两条真实 git 测试各防一个坑：指纹那条失败，先核对是不是把 runner 的参数顺序写反了；`test_real_git_runner_…` 失败，说明 ⓪ 没做。

#### 完成判据

```bash
python -m pytest tests/superagent -q -p no:cacheprovider        # 既有全部通过 + 新增 6 条（无 git 的环境 2 条 skipped）
python -m ruff check backend/modules/superagent tests/superagent tests/contracts/test_superagent_api.py --ignore E501
```

此时 `tests/storage/test_migration_0014.py:93` 仍是预期的红（T8 修）。

---

## 6. T8 · 收口：禁止绕过，同步既有测试

到这里，worker 的全部 8 处检查点都已走 `advance_checkpoint`。现在把旧写法关掉，让「无证据不推进」成为**机器强制**的规则，而不只是约定。

### 6.1 禁止直接写 `checkpoint`

**文件**：`backend/modules/superagent/repository.py`。

`_ATTEMPT_FIELD_WHITELIST`（`repository.py:144-148`）去掉 `"checkpoint"`：

```python
_ATTEMPT_FIELD_WHITELIST = frozenset({
    "state", "head_sha", "remote_head_sha", "pr_number",
    "pr_url", "run_id", "session_id", "workspace_key", "heartbeat_at",
    "finished_at", "error_code", "error_summary",
})
```

`update_attempt`（`repository.py:523-535`）。

现状：

```python
    def update_attempt(self, attempt_id: str, **fields: Any) -> bool:
        unknown = set(fields) - _ATTEMPT_FIELD_WHITELIST
        if unknown:
            raise ValueError(f"不允许更新字段: {sorted(unknown)}")
        if "checkpoint" in fields:
            new_ck = fields["checkpoint"]
            current = self.get_attempt(attempt_id)
            if current is not None and new_ck != current.checkpoint:
                order = CHECKPOINT_ORDER
                if new_ck not in order:
                    raise ValueError(f"未知检查点: {new_ck}")
                if current.checkpoint in order and order.index(new_ck) < order.index(current.checkpoint):
                    raise ValueError("检查点只能向前推进")
        assignments = [f"{name}=?" for name in fields]
```

目标：

```python
    def update_attempt(self, attempt_id: str, **fields: Any) -> bool:
        if "checkpoint" in fields:
            # 检查点是「走到了哪一步」的断言，只能带着证据经 advance_checkpoint 推进
            raise ValueError("检查点只能经 advance_checkpoint 推进（必须携带证据回执）")
        unknown = set(fields) - _ATTEMPT_FIELD_WHITELIST
        if unknown:
            raise ValueError(f"不允许更新字段: {sorted(unknown)}")
        assignments = [f"{name}=?" for name in fields]
```

`checkpoint` 的检查放在白名单检查**之前**：否则调用方看到的是「不允许更新字段: ['checkpoint']」，而不是该怎么做。类 docstring 里的约定也补一句（`repository.py:3-8`）：「attempt 写操作走 `update_attempt`（按 attempt_id 与运行态条件）；检查点只能走 `advance_checkpoint`」。

在 `tests/superagent/test_receipts.py` 末尾追加一条，锁定这条规则：

```python
async def test_update_attempt_refuses_to_move_the_checkpoint_directly(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    with pytest.raises(ValueError, match="advance_checkpoint"):
        service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PREPARED)
    assert service.repo.get_attempt(attempt.attempt_id).checkpoint == ""
    assert service.repo.receipts_for_attempt(attempt.attempt_id) == []
```

### 6.2 迁移列表测试

**文件**：`tests/storage/test_migration_0014.py:93`。这一行把「从 0014 升级后会应用哪些迁移」写死了，新迁移自然要加进去。在列表末尾追加 `"0044"`：

```python
    assert applied == ["0014", "0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", "0026", "0039", "0040", "0041", "0042", "0043", "0044"]
```

顺手在 `tests/storage/test_migrations.py::test_all_core_tables_present` 的 `expected` 集合里加 `"superagent_receipts"`（`test_migrations.py:47-50`）。

### 6.3 既有测试的合法改动清单

这是全文**唯一**允许改动既有断言的地方（§0.3 红线 3）。每一条都是契约变化导致的，改动保持原断言意图。

| 文件:行 | 所在测试 | 现状 | 改为 | 原断言意图（保持不变） |
|---|---|---|---|---|
| `tests/superagent/test_webhooks.py:218` | `test_check_run_failure_on_known_head_reports` | `service.repo.update_attempt(attempt.attempt_id, head_sha="e" * 40, checkpoint=CK_PUSHED)` | `service.repo.advance_checkpoint(attempt.attempt_id, CK_PUSHED, head_sha="e" * 40, evidence={"head_sha": "e" * 40, "remote_head_sha": "e" * 40})` | 把 attempt 置为「已推送」且 head 已知，然后喂 CI 失败事件 |
| `tests/superagent/test_webhooks.py:294` | （同文件，`"f" * 40`） | 同上，`"f" * 40` | 同上，`"f" * 40` | 同上 |
| `tests/superagent/test_webhooks.py:333` | （`"g" * 40`） | 同上，`"g" * 40` | 同上，`"g" * 40` | 同上 |
| `tests/superagent/test_webhooks.py:362` | （`"h" * 40`） | 同上，`"h" * 40` | 同上，`"h" * 40` | 同上 |
| `tests/storage/test_migration_0014.py:93` | `test_0013_database_upgrades_without_rewriting_old_checksums` | 列表以 `"0043"` 结尾 | 追加 `"0044"`（§6.2） | 旧库升级会补齐后续迁移，且不改写旧 checksum |
| `tests/storage/test_migrations.py:47-50` | `test_all_core_tables_present` | 表集合不含回执表 | 加 `"superagent_receipts"`（可选） | 核心表在迁移后存在 |

`test_webhooks.py:250` 那行 `update_attempt(attempt.attempt_id, head_sha=head, remote_head_sha=head)` **不改**——它没有写 `checkpoint`，仍然合法。

除此之外若还有测试因为 `checkpoint=` 而失败，说明仓库里有本文没看到的调用点：**不要改那个测试**，把调用点改走 `advance_checkpoint`，并在报告的「偏差」里记录。

### 6.4 完成判据

```bash
# worker 里不再有直接写 checkpoint 的调用；剩下的只有 workspace_key / run_id / head_sha / heartbeat_at
grep -n "update_attempt(" backend/modules/superagent/worker.py

python -m pytest tests/superagent tests/storage -q -p no:cacheprovider
python -m ruff check backend/modules/superagent tests/superagent --ignore E501
```

预期 `grep` 输出恰好 4 处：`_execute` 的 `workspace_key=`、`_run_phases` 的 `run_id=`、`_publish` 的 `head_sha=`、`_enter_phase` 的 `heartbeat_at=`。`finish_attempt` 末尾的转调在 `repository.py` 里，不在这个 grep 的范围内。

---

## 7. T9 · 文档收尾

代码改完之后，把「教训」写进仓库自己会读的地方：错误案例集、仓库须知、运维手册、部署样例。四组文件，互不依赖。

### 7.1 `docs/错误案例集.md`

按日期倒序，新条目插在导语之后、`## 2026-11-20 · …` 之前。沿用该文件的标签格式（`**现象**` 后跟全角空格）。

```markdown
## 2026-12-05 · git 子进程从未收到环境变量，凭据 helper 拿不到 token

- **现象**　superagent 的真实 git 路径里，`_run_git` 把 `os.environ` 与 `env_extra` 合并成了 `env`，却没有传给子进程。`git_auth_env(token)` 给出的 `CRED_ENV` 因此到不了 git，也到不了 git 拉起的凭据 helper（helper 从 `os.environ[CRED_ENV]` 读 token）。私有仓库的 push/fetch 能否成功，取决于宿主机上有没有别的凭据来源，而不取决于系统里保存的 token。
- **根因**　`asyncio.create_subprocess_exec` 的调用漏了 `env=env`。注入式 git 替身（`FakeGit`）会记录 `env_extra`，既有测试据此断言「token 只进子进程环境」——但被测的不是真实的子进程。
- **发现方式**　为「验证内容与发布内容绑定」增加工作内容指纹时，在仓库的沙箱副本里实跑真实 git 测试，发现算完指纹后真实索引被暂存了。指纹依赖 `GIT_INDEX_FILE` 环境变量，而环境变量从未到达 git。
- **修复**　`_run_git` 把 `env` 传给子进程。
- **回归**　用真实 git 断言经 `_run_git` 传入的环境变量能被 git 看到，且算完指纹后 `git status --porcelain` 不变。见 [发布证据测试](../tests/superagent/test_publish_evidence.py)。

## 2026-12-05 · 验证失败的任务，账本里记着「已验证」

- **现象**　superagent 任务配置了验证命令、验证命令失败，任务按 `allow_unverified_draft` 策略照常发布 Draft PR；attempt 的检查点却写着 `verified`。从账本看，这次发布经过了验证。
- **根因**　检查点 `verified` 的写入条件是「配置了验证命令」，而不是「验证通过」。检查点推进只是一个字段赋值，没有任何东西要求它对应真实发生的事。验证又在控制端提交之前执行，验证过的内容与最终推送的提交之间没有绑定。
- **修复**　检查点只能经 `SuperagentRepository.advance_checkpoint` 推进，必须携带证据；证据规范化后连同 SHA-256 与检查点同事务落库，`update_attempt` 拒绝直接写 `checkpoint`。`verified` 只在验证通过时记录，并绑定验证时的工作内容指纹；控制端提交后重算指纹，不一致则受阻、不推送。验证未通过的草稿在回执和 PR 正文里明示。
- **回归**　用注入的验证结果覆盖通过、失败且允许草稿、失败且禁止草稿三种情形，断言只有第一种出现 `verified` 回执；用替身 git 模拟验证后内容变化，断言任务受阻且没有推送；用真实 git 仓库验证内容指纹等于提交后的 tree、真实索引不被触碰。见 [发布证据测试](../tests/superagent/test_publish_evidence.py) 与 [回执测试](../tests/superagent/test_receipts.py)，实现在 [worker](../backend/modules/superagent/worker.py) 与 [repository](../backend/modules/superagent/repository.py)。

## 2026-12-05 · 「本会话允许」的批准会跨用户生效

- **现象**　读代码时发现的潜在缺陷，未在运行中复现：Hermes 的会话级命令批准按 session key 缓存，运行时适配器从不设置这个 key，缺省值是进程级的 `default`。任何一条路径一旦返回「本会话允许」，这个批准对所有用户的 run 都生效。
- **根因**　内核的「会话」是它自己的网关会话概念；服务端的 run 没有把「我是哪个会话」告诉内核。缺省值不是「无会话」，而是一个所有 run 共用的键。
- **修复**　每个 run 在装配审批时设置自己的 session key（`easychat:<run_id>`），结束时清掉该键下的批准。同时接入有人值守的命令审批闸门与终端工作区边界守卫：无人值守的 run 仍一律拒绝；Web run 在启用 `EASYCHAT_EXEC_APPROVAL_ENABLED` 后由本人决议。
- **回归**　在 run 内读取内核的当前 session key，断言等于本 run 的键；无人值守来源即使配了审批闸门也不产生待办。见 [运行时契约测试](../tests/contracts/test_runtime.py)、[审批闸门测试](../tests/contracts/test_approvals.py) 与 [边界守卫测试](../tests/contracts/test_terminal_boundary.py)。
```

### 7.2 `CLAUDE.md` 与 `AGENTS.md`

这两个文件是给编码代理看的仓库须知。只改与本次相关的几句话，**保持各文件现有的标点风格**（`AGENTS.md` 用半角，`CLAUDE.md` 用全角）。

`CLAUDE.md`：三处。

「布局」小节，在 `backend/runtime/contracts.py` 那条之后新增一行：

```text
- `backend/runtime/approvals.py`、`backend/runtime/boundary.py`：命令审批闸门与工作区边界分类；接到 Hermes 的位置只有 `backend/runtime/hermes/boundary.py` 与 `adapter.py`。
```

「硬约束」第 4 条整行替换为：

```text
4. 服务端 run 无人值守：审批 fail-closed（良性命令执行；需确认的命令——内核标记的、越出会话工作区的、要求提权的——无人可问即拒绝，仅 Web run 在启用 `EASYCHAT_EXEC_APPROVAL_ENABLED` 后可由本人决议）。
```

「超级代理（superagent）」小节末尾追加一句：

```text
检查点只能经 `repo.advance_checkpoint` 推进且必须携带证据；`verified` 只在验证通过时记录，验证与发布的内容由工作内容指纹绑定。
```

`AGENTS.md`：两处。

「仓库速览」里，在 `backend/shared/tool_context.py` 那条之后新增一行：

```text
- superagent 检查点:`repo.advance_checkpoint(attempt_id, checkpoint, evidence=…)` 是唯一推进入口;`update_attempt` 拒绝直接写 `checkpoint`。
```

「硬约束」第 5 条在句末追加（半角标点，跟随该文件风格）：

```text
需确认的命令包括内核标记的、越出会话工作区的、要求提权的;无人可问即拒绝,仅 Web run 在启用 `EASYCHAT_EXEC_APPROVAL_ENABLED` 后可由本人决议。
```

### 7.3 部署样例与运维手册

`docker/**` 属于高风险区（部署与供应链）。这里的改动只是环境变量的透传与注释，不引入依赖；做之前确认所有者接受（§0.5）。

`docker/.env.example`，在 `EASYCHAT_CONTEXT_POLICY=off` 之后：

```dotenv
# Web 聊天的命令审批：需确认的命令由本人在页面上批准；默认关闭（关闭时一律拒绝）
EASYCHAT_EXEC_APPROVAL_ENABLED=false
# 等待审批的秒数（10–900）；非法值终止启动
EASYCHAT_EXEC_APPROVAL_TIMEOUT=120
# 终端工作区边界守卫：设为 off 后，越出会话工作区或要求提权的命令不再被拦截
EASYCHAT_TERMINAL_BOUNDARY=enforce
# 额外允许被绝对路径引用的目录，Windows 用分号、Linux 用冒号分隔
EASYCHAT_TERMINAL_TRUSTED_ROOTS=
```

`docker/docker-compose.yml`，在 `EASYCHAT_CONTEXT_POLICY: …` 那行之后：

```yaml
      EASYCHAT_EXEC_APPROVAL_ENABLED: ${EASYCHAT_EXEC_APPROVAL_ENABLED:-false}
      EASYCHAT_EXEC_APPROVAL_TIMEOUT: ${EASYCHAT_EXEC_APPROVAL_TIMEOUT:-120}
      EASYCHAT_TERMINAL_BOUNDARY: ${EASYCHAT_TERMINAL_BOUNDARY:-enforce}
      EASYCHAT_TERMINAL_TRUSTED_ROOTS: ${EASYCHAT_TERMINAL_TRUSTED_ROOTS:-}
```

`RUNBOOK.md`，在 `## 其他能力` 之前新增一节：

```markdown
## 命令审批与工作区边界（2026-12-05）

服务端的 run 默认没有人可以回答「是否允许」。需确认的命令分三类：内核的危险命令检测标记的、引用了会话工作区之外位置的（用户目录、父目录、工作区外的绝对路径）、要求提权的。无人值守的 run（微信、定时、记忆、演化、超级代理）遇到这三类命令一律拒绝，模型会收到说明并被告知不要换写法绕过。

Web 聊天默认同样拒绝。把服务环境中的 `EASYCHAT_EXEC_APPROVAL_ENABLED` 设为 `true` 并重启后，Web run 遇到需确认的命令会在页面弹出审批卡片，由本人选择允许本次或拒绝；超过 `EASYCHAT_EXEC_APPROVAL_TIMEOUT` 秒（默认 120，可设 10–900）没有答复即拒绝。决议只对发起请求的本人、本人的该会话有效，「允许会话」只在本轮运行内有效。

边界守卫默认开启。部署依赖工作区之外的绝对路径（例如固定的工具链目录）时，用 `EASYCHAT_TERMINAL_TRUSTED_ROOTS` 声明这些目录。确需恢复旧行为时设 `EASYCHAT_TERMINAL_BOUNDARY=off` 并重启，启动日志会以 WARNING 记录这次关闭。

边界守卫分两层：终端守卫只检查命令文本里的路径线索；file 工具守卫对结构化 path 参数做确定性判定（写仅限工作区，读可加可信根）。两者都不是沙箱：经变量间接引用的路径与由解释器发起的文件访问（python -c / 脚本内 IO）不在覆盖范围内。
```

### 7.4 完成判据

没有自动化检查。逐项确认：错误案例集里的相对链接都能打开；`grep -n "EXEC_APPROVAL" CLAUDE.md AGENTS.md RUNBOOK.md docker/.env.example docker/docker-compose.yml` 在每个文件里都有命中。

---

## 8. 全量验收

全部任务做完后，按顺序跑一遍，每条都记录**实际输出与退出码**。命令在仓库根目录执行。

```bash
cd /e/PythonCode/EasyChat

# 1) 架构规则（最快，先跑）
python -m pytest tests/architecture -q -p no:cacheprovider

# 2) lint：严格命令必须全过
python -m ruff check backend/modules/superagent backend/tools/business/superagent_tools.py tests/superagent tests/contracts/test_superagent_api.py --ignore E501

# 3) lint：本规格新增与改动的文件，必须全过
python -m ruff check --ignore E501,F401,F403,F405 \
  backend/runtime/boundary.py backend/runtime/approvals.py backend/runtime/hermes/boundary.py backend/runtime/hermes/adapter.py \
  backend/platform/settings.py backend/bootstrap.py \
  backend/modules/assistant backend/modules/superagent \
  tests/contracts/test_boundary.py tests/contracts/test_terminal_boundary.py tests/contracts/test_exec_approval.py \
  tests/contracts/test_execution_settings.py tests/contracts/test_runtime.py tests/contracts/test_approvals.py \
  tests/superagent tests/storage

# 4) 全量维护套件（约 11 分钟；超时设 20 分钟以上，或放后台跑）
python -m pytest tests -q -m "not integration and not resources" -p no:cacheprovider
```

通过的判据：

| 检查 | 判据 |
|---|---|
| 架构 | 全过 |
| ruff · 严格命令 | `All checks passed!` |
| ruff · 改动文件 | `All checks passed!` |
| ruff · 全库命令 | **不要求全过**（基线有 514 条存量问题，§2.4）。只确认没有新增：`python -m ruff check backend/ tests/ --ignore E501,F401,F403,F405 \| tail -2` 报出的数字不高于动手前 |
| 全量 | `failed=0`、`errors=0`；`passed ≥ 1637 + 实际新增的用例数` |

新增用例按本规格合计 **156 个**：T0 20、T1 88、T2 11、T3 7、T4 5、T5 14、T6 4、T7 6、T8 1。所以预期是 **`1793 passed, 2 skipped`**（= 基线 1637 + 156；这也是沙箱实跑的实测结果）。没有 git 的环境里 T7 的两条真实 git 测试会变成 skipped：`1791 passed, 4 skipped`。核对收集数时注意：`pytest --collect-only` 的汇总行不含那 2 个 skipped，比实跑的 passed 加 skipped 少 2 是正常的。数字对不上时，先数清楚是多了还是少了、为什么，再下结论。

前端没有改动，`npm run type-check && npm run build` 不需要跑；报告里写明「前端未改动」即可。

### 人工冒烟（能做就做，做不了如实写「未验证」）

需要本机能以 `EASYCHAT_HERMES_ENABLED=true EASYCHAT_EXEC_APPROVAL_ENABLED=true` 启动服务，并有可用的模型。

| # | 步骤 | 预期 |
|---|---|---|
| 1 | 启动服务 | 日志出现「命令执行审批已启用：Web run 中需确认的命令将等待本人决议」 |
| 2 | 用超级管理员在 Web 对话里让模型执行一条越界命令（如「列出上一级目录」） | 页面出现审批卡片，显示命令与「命令可能离开会话工作区或要求提权：父目录引用（..）」 |
| 3 | 点「✓ 允许本次」 | 卡片消失，对话继续，命令执行 |
| 4 | 再触发一次，点「✗ 拒绝」 | 模型回复它不能执行，且不换写法重试 |
| 5 | 再触发一次，不操作 | 超时后模型收到拒绝，日志有 `[exec-approval] decision=deny reason=timeout` |
| 6 | 触发后刷新页面再切回该会话 | 审批卡片恢复（`/chat/exec-approval/pending`） |
| 7 | 把 `EASYCHAT_TERMINAL_BOUNDARY` 设为 `off` 重启 | 启动日志有「终端工作区边界守卫已关闭」，越界命令直接执行 |

---

## 9. 设计决策、风险与回退

### 9.1 交付报告的格式

实现完成后，用下面的结构写报告。原则：**每条检查都写实际跑过的命令与结果摘要**；没跑的写「未运行」，并说明原因。

```markdown
## 实施报告：EasyChat 治理加固（规格 v2）

### 完成情况
| 任务 | 状态 | 一句话说明 |
| --- | --- | --- |
| T1 | 完成 | … |
| T2 | 完成 | … |
| …  |  |  |

### 改动清单
- 新增文件：…
- 修改文件：…（每个文件一句「改了什么」）
- 本文未列出但改了的文件及原因：…

### 实际运行的检查
| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| python -m pytest tests/architecture -q | N passed | 0 |
| ruff … | All checks passed! | 0 |
| pytest tests -q -m "…" | N passed, M skipped | 0 |

### 偏差（与规格不一致之处）
- 位置：规格 §x.y；磁盘上的实际情况；我是怎么处理的。

### 未验证的范围
- 例：bootstrap 接线无自动化测试，冒烟未做，原因…

### 遗留问题与建议
- …

### 人工冒烟
- 逐条写结果，或写「未做」。
```

三个不要：不要写「应该通过」「理论上没问题」；不要把本机通过写成 CI 通过；不要略过 skipped 的用例（列出名字与原因）。

### 9.2 关键设计决策

| # | 决策 | 理由 | 放弃的做法 |
|---|---|---|---|
| 1 | **审批默认关，边界守卫默认开** | 审批是新能力：它引入等待、新的 HTTP 行为与前端交互，按「能力开关默认关闭」处理。守卫不同：改动前，无人值守的 run 里越界命令是**直接执行**的，这与「无人值守 fail-closed」的硬约束不符，守卫是把这个本应存在的拒绝分支补上。影响面有限——默认只有 `super_admin` 持有 `terminal` 工具集 | 守卫也默认关（等于留着与硬约束不符的现状） |
| 2 | 守卫挂在内核守卫**之后** | 不重复内核已有的 hardline / 危险模式判定；内核已拦截的命令返回值原样透传 | 自己再实现一套危险命令检测 |
| 3 | 只返回 `once` / `session` / `deny` | `always` 会写进进程级永久白名单，Web 端的某次点击会影响所有用户的全部后续 run | 提供「永久允许」 |
| 4 | 审批作用域按 **run**，不按会话 | run 是执行、计费、取消的最小单位，有明确的起止；内核的会话级缓存需要一个可清理的键，run id 天然满足 | 用会话 id（同一会话的多个 run 共享批准，且难以清理） |
| 5 | `verified` 的判据是 `passed` | 字面语义就是「验证通过」 | 保留 `configured` 并另加字段说明 |
| 6 | 内容指纹用临时索引的 `write-tree` | tree id 是 git 自己的内容身份，提交后可直接比较；对未跟踪文件、删除、忽略规则的处理与 `git add -A` 完全一致 | 对 `git status` / `git diff` 求哈希（不是内容身份，漏未跟踪文件） |
| 7 | 在现有顺序上加一道等值检查，**不挪动验证阶段** | 把验证挪到提交之后会改变验证命令看到的工作区（验证产物会被提交进去），牵动面大 | 重排 verifying / publishing |
| 8 | 超时配置非法即终止启动 | 静默夹值会让运维以为设了 5 秒、实际是 10 秒 | 夹到 [10, 900] |
| 9 | 决议的身份只来自认证后的 `Principal` | 与「工具身份唯一来源」一致；请求体里的任何身份字段都不采信 | 兼容旧前端在请求体里带 user id |
| 10 | 前端不改 | 现有卡片、帧类型、决议接口都已经齐备，缺的只是后端 | 顺手改界面（需要 Before/After 证据，另开任务） |

### 9.3 风险与回退

| 风险 | 表现 | 处置 |
|---|---|---|
| 边界守卫误拦合法命令 | 无人值守的编码会话想按绝对路径调用工作区外的工具（如 `C:\Python311\python.exe`）被拒 | 模型会收到说明，可改用 PATH 上的命令；部署可用 `EASYCHAT_TERMINAL_TRUSTED_ROOTS` 声明目录；紧急时 `EASYCHAT_TERMINAL_BOUNDARY=off` |
| 分类器的已知误报 | `expr 4 / 2`、`git sudo --help` | 偏保守；有人值守时由本人批准 |
| 分类器不是沙箱 | `python -c "open('/etc/passwd')"`、经变量间接引用的路径不受控 | 文档明示；需要真正隔离时用容器后端（此时守卫按设计不介入） |
| ~~文件工具未覆盖~~ **已于 2026-12-05 二轮补齐** | file 工具守卫已挂 registry handler（read_file/search_files 读通道；write_file/patch 写通道；V4A patch 头路径同口径提取），复用同一 BoundaryPolicy/审批通道 | 与终端守卫同一开关（`EASYCHAT_TERMINAL_BOUNDARY`），同一回退路径 |
| 等待审批占用唯一前台槽 | dispatcher 只有一个前台 worker；Web run 等待审批期间其他 run 排队，最长等于超时 | 超时上限 900 秒；用户点「拒绝」或取消对话立即释放 |
| 审批请求只在内存里 | 进程重启后待办消失 | 切换会话可经 `/chat/exec-approval/pending` 恢复；重启则等待方按超时或 `broker_closed` 拒绝，不留悬挂 |
| 子 Agent 阻塞等待 | 子 Agent 的越界命令继承父 run 的策略，会等同一个人 | 有意为之：同一个人、同一条决议通道 |
| 取消后同一 run 再次请求审批 | 会等到超时才被拒 | 协作式中断在工具返回后的下一轮生效，实际不会发生；未做粘性标记，如实记录 |
| 月报纠错流程受影响 | 新增一次指纹计算与回执写入 | 回放证据只存摘要（通过与否、用例 id），远小于上限；该路径有既有测试 `tests/superagent/test_ledger_correction.py` 保护 |

回退路径：

- **WP-A**：`EASYCHAT_TERMINAL_BOUNDARY=off`，并保持 `EASYCHAT_EXEC_APPROVAL_ENABLED=false`。运行时行为回到改动前，代码不需要动。
- **WP-B**：没有运行时开关。回退即反向应用这组改动。迁移文件 `0044` **保留不删**——已经应用过它的库在 checksum 登记里有这一条，删文件会让启动时的迁移校验失败；留着一张空表没有影响。

**本文没有验证过的范围**（如实列出，不要当成已验证）：

- **带界面的端到端**：在 Web 页面上触发审批卡片、点「允许本次」或「拒绝」。沙箱验证到 HTTP 契约与 SSE 帧为止；前端没有改动，但也没有在浏览器里走一遍。§8 的人工冒烟就是为此准备的。
- **Linux / CI 环境**：沙箱实跑是在 Windows 上做的。新增用例都按跨平台设计（边界用例显式传 `platform`；越界命令选的是两端都命中的写法），但 CI 上第一次跑仍要留意。
- **真实 GitHub 推送下 ⓪ 的影响**：`_run_git` 传 env 之后，配置的 token 会真正到达凭据 helper。这里只有单元层面的证据（环境变量能到达 git 子进程），没有对真实远端验证过。
- **T9 的文档改动**：没有自动化检查。

### 9.4 评估后不移植与范围外

| 项 | 结论 | 依据 |
|---|---|---|
| Plan / Planned Run 双层治理（先批计划、再按计划执行） | 不移植 | 产品级新流程，需要新的数据模型与前端。其中「动作需确认、完成需证据」的内核已由本轮的审批闸门与证据回执覆盖 |
| ArcheScientist 的 29 项工具策略表 | 不移植 | `backend/modules/access/contracts.py` 的 `TOOLSET_DEFS` 已有带风险等级的工具集定义，`policy.effective_toolsets` 已过滤未知与废弃项 |
| `activityDescription`（工具调用的人类可读说明） | 不移植 | 需要改内嵌内核的工具 schema；审批卡片已使用内核给的 description |
| 工具输出 512KB 截断 | 不移植 | 内核已对 terminal（5 万字符）与 `read_file`（2000 行）截断；业务工具自带 `limit` 与 `truncated` |
| 附件逐读 sha256 | 不移植 | files 模块保存时已计算 sha256 并有对账 |
| `curl` / `wget` 越界规则 | 不移植 | 可被 `python`、`Invoke-WebRequest` 平凡绕过；边界守卫看的是路径线索，不看工具名 |
| 审批卡片上的「允许会话」按钮 | 不做 | 后端契约已支持；前端改动需要 Before/After 证据，另开任务 |
| ~~文件工具的边界守卫~~ **已实施（2026-12-05 二轮）** | 完成 | `backend/runtime/boundary.py` 新增 `classify_path`（确定性路径判定：写仅工作区，读工作区+可信根+POSIX 系统前缀）；`backend/runtime/hermes/boundary.py` 新增 `install_file_guard`（替换 registry 的 4 个 handler，路径解析复用内核 `_resolve_path_for_task`，V4A patch 头同口径提取）；adapter 启动时随终端守卫一并安装 | `read_file_tool` / `write_file_tool` / `patch_tool` / `search_tool`（`backend/hermes/tools/file_tools.py:1109`、`:1569`、`:1652`、`:1846`）没有越界检查，只有用于「漂移检测」的 `_authoritative_workspace_root`。挂载方式与本轮的终端守卫相同：按 `task_id` 解析工作区，复用同一个策略对象与分类器（对路径而不是对命令文本分类） |

---

## 附录 A · ArcheScientist 的 `\b-Verb` 正则缺陷

ArcheScientist 判定「PowerShell 提权」的规则（内部标识 `O9`）用的是：

```python
re.compile(r"\b-Verb\s+RunAs\b")
```

`\b` 要求两侧一为单词字符、一为非单词字符。在 `Start-Process cmd -Verb RunAs` 里，`-` 的前一个字符是空格——空格和 `-` 都是非单词字符，那个位置**没有**单词边界。于是这条规则对最典型的写法永远不命中；只有当 `-Verb` 紧贴在前一个单词字符后面（如 `x-Verb RunAs`）才会匹配。

实测（Python 3）：

```text
re.search(r"\b-Verb\s+RunAs\b", "Start-Process cmd -Verb RunAs")   → None
re.search(r"\b-Verb\s+RunAs\b", "x-Verb RunAs")                    → 匹配 '-Verb RunAs'
re.search(r"-Verb\s+RunAs\b",    "Start-Process cmd -Verb RunAs")  → 匹配 '-Verb RunAs'
```

EasyChat 的实现（T1）去掉了 `\b`，用例表第 3、4 条锁定 `Start-Process cmd -Verb RunAs` 与大小写变体都被判为提权。

这是读代码 + 实测正则得出的结论；我没有运行 ArcheScientist 去确认它在产品里的实际表现（它可能有别的规则兜住这类命令）。

## 附录 B · 实现者自检清单

全部做完后逐条打勾；任何一条不成立都要在报告里写明。2026-12-05 落地后逐条实测，结果如下（勾选依据见文首「落地记录」）：

- [x] 没有执行过 `git commit` / `push` / `reset` / `checkout -- .` / `stash` / `clean`（只执行过 `git stash create` 取还原点，不动工作区、索引与 stash 列表；`git stash list` 为空，HEAD 仍是 `03b41ee`）
- [x] `git status --short` 里新增的文件与本文列出的新增文件一一对应（未跟踪 102 → 114，多出的 12 个都在清单里）；修改的文件都在本文列出的范围内（已修改 162 → 166，另有 16 个本来就在途的文件被本工作再次修改）
- [x] `backend/runtime/boundary.py`、`backend/runtime/approvals.py` 里没有 `backend.hermes` 或 `tools.` 的 import（grep 命中 0）
- [x] `backend/platform/settings.py` 没有 import `backend.runtime`（grep 命中 0）
- [x] `backend/hermes/**` 下没有任何文件被修改（相对还原点 diff 为空）
- [x] 迁移是追加的新文件，`0043` 及之前的文件内容未变（`git diff --name-only 8271fdc -- backend/platform/migrations` 输出为空；未跟踪的新文件不会出现在 diff 里）
- [x] `grep -n "update_attempt(" backend/modules/superagent/worker.py` 恰好 4 处（§6.4）
- [x] 本规格新增与改动的文件单独跑 ruff 全过；全库问题数没有比动手前多（§8 第 3 步与判据表）
- [x] 在真实仓库上重跑过 §4 T5 的启动冒烟，输出贴进了报告
- [x] 没有删除、跳过（`@pytest.mark.skip` 除外）、`xfail` 或放宽任何既有断言；既有测试的改动只发生在 §6.3 列出的位置
- [x] 全量测试的 skipped 用例都能说明原因
- [x] 报告里的每一条「通过」都对应一次实际运行，并有输出摘要

