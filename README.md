# antigravity&lt;--&gt;codex

用 Antigravity 里的 Gemini 做产品设计和桌面验收，用本地 Codex Astra 实现和测试。重要决定、工程经验和验收依据留在 `D:\MyAss`。这是 [Antigravity Codex Suite](https://github.com/linyubo0614/antigravity-codex-suite/tree/8f7e23d9d35a3441259534004715add58deff002) 的个人定制版，保留上游历史与 [MIT 许可证](LICENSE)。

## 日常使用

在 Antigravity 中打开**要改的业务项目**，新建本地对话，选择 Neon 或 Carbon。选中的 Gemini 负责这次对话，插件不会自动在 Neon 和 Carbon 之间切换。无需在套件源码目录里开发，也无需复制配置。第一次试用时，可以把这段话放在具体需求前面。

> 双 Agent 协作。你负责桌面设计，交给单个 Astra 实现，用实际页面验证关键操作，最多返工两轮。通过后把决策和工程经验沉淀到 MyAss。

| 你怎么说 | Gemini 该怎么做 |
| --- | --- |
| 不点名，问答、文案、小改 | 直接做，不主动开 Codex |
| 不点名，涉及关键规则、多模块重构或复杂排查 | 先问你要 Gemini 还是单个 Codex。能拆分时还会提供 Swarm |
| “只给我看设计，等我确认” | 只交方案，不改代码、不把候选当决定保存 |
| “这次 Gemini 自己做，不用 Codex” | 不派 Worker。独立使用 Codex 时也无需经过 Gemini |
| “交给单个 Astra”或“双 Agent 协作” | 直接派一名 Astra。泛指“交给 Codex”且任务很大、适合并行时先问单人或团队 |
| “启用 Swarm，两名 Codex 分别做前端和测试” | 在具备 Git 基线且可拆分的项目使用 Worktree 分工。合并前先核对预检 |
| “双模型审查 / 严格审查，只审不改” | 独立复核相对 HEAD 的已跟踪改动，默认不含未跟踪文件。不会自动修复 |
| “只验收桌面实际效果，别派单” | Gemini 核对界面与操作，默认不持久化截图。没有运行证据时标记未验证 |
| “让刚才的 Astra 修 A2，复测后再交付” | 同项目按 session_id 返工。job_id 只用于进度、取消和回滚预检 |
| “取消刚才的任务” | 停对应任务，已写入的改动仍保留。回滚另行预检与确认 |
| “不沉淀”或“查这个项目关于筛选的沉淀” | 前者跳过知识归档，后者只查该项目；运行日志仍保留 |

想在看过设计后再决定开发人，先说「只给桌面方案和验收标准，等我确认，不派单」。满意后在**同一对话**说「按这个方案，交给单个 Astra 实现和自测。你复核实际页面，未通过就原会话返工。通过后归档」。需要每次都询问时，在新对话首条消息加上「本次对话每次准备改代码前，先让我选择执行者」。

执行者选择由 [规则](.agents/plugins/codex-orchestrator/rules/AGENTS.md) 和 Skill 指导，复杂度由 Gemini 判断。想要确定的分工，请直接说出执行者和边界。MCP 权限弹窗是另一个环节，首次调用按所示工具和目录确认。新对话重新选择，不需开放全部权限。直接使用 Codex 不加载 Antigravity 的插件规则。

## 1.5.0 的选档、会话与运行状态

打开 Antigravity 的「Codex 对话」面板。需要自动选档时把 Astra 的思考强度设为「智能分配」。插件不改 `~/.codex/config.toml`，独立使用 Codex 时保留原设置。

| 任务 | Gemini 选择的 task_level | 新任务的目标档位 |
| --- | --- | --- |
| 单点查询、文案和局部小改 | simple | medium |
| 常规功能和测试 | standard | high |
| 复杂约束或跨模块联动 | complex | xhigh |
| 核心架构、重大数据迁移 | architecture | max |
| 高质量动画、高难度算法 | creative | ultra |
| 明确要求长时间自主推进 | long_running | persistent |

- Gemini 按目标判断复杂度，未分类时插件根据任务书推断。自动推断不会选 persistent。每个 Swarm Worker 独立选档。自动分配针对 `gpt-6.3-astra`，实际可用档位以本机模型目录为准。
- 临时调整可以说「这次让 Astra 用 high，别改默认配置」。新任务优先遵从单次指定，其次是插件固定偏好，再由智能分配决定。返工默认继承原会话模型和档位。启用低额度降级时，符合条件且未单次指定的新任务可能降为 medium。实际档位与选择依据随派单返回。
- 查询进度可以说「查本项目最近的 Codex 任务，列出思考档位、子 Agent、状态和 Desktop 链接」。`codex_list_jobs(cwd=当前项目绝对目录)` 默认返回同一目录最近 25 次任务，允许 1 到 100 的 limit。省略 cwd 只列本次 MCP 进程的任务。`codex_status(job_id)` 能定位以前的记录，历史快照仅用于查询。
- 桌面端的默认列表可能不显示 `exec` 会话。生成 session_id 后，点 Gemini 回复、进度记录或「Codex 对话」里的「在 Codex Desktop 打开」。若客户端拦截自定义协议，用「复制链接」，在 Windows 按 Win+R 粘贴打开。只有本机已存在的持久会话可打开。临时只读审查不生成链接。插件不修改 Codex 会话数据库或侧栏分类。
- 同一会话多次返工共用会话链接和下属 Agent 树。面板显示子 Agent 的名称、职责、档位与可验证状态。子 Agent 本轮已结束不代表业务验收通过。本机索引或记录不可用时，层级可能不完整。没有状态证据时保留未知。
- 原记录仍是 running，但进程已退出或 PID 已被复用时显示「运行记录已失效」(`stale`)。只读判断不会修改日志、重复派单或杀死进程。先核对工作区和已有结果，再决定是否继续。

桌面链接使用 [Codex 本地会话协议](https://developers.openai.com/codex/app/commands/)，默认列表的来源过滤见 [Codex App Server](https://developers.openai.com/codex/app-server/)。

## 三个 Skill 和原有编排器

1. [product-discovery-design](.agents/plugins/codex-orchestrator/skills/product-discovery-design/SKILL.md) 明确首屏、状态和可复测的验收项。
2. [codex-orchestrator](.agents/plugins/codex-orchestrator/skills/codex-orchestrator/SKILL.md) 派单、等待、检查报告和 Diff、原会话返工。面板偏好可覆盖插件默认模型 `gpt-6.3-astra`。
3. [product-experience-review](.agents/plugins/codex-orchestrator/skills/product-experience-review/SKILL.md) 只做桌面检查。可使用浏览器，或让 `codex_desktop` 在本地 HTTP 演示页面按可见文本点击、检查和截图。后者要求独立端口 ≥1024、同源只读资源，使用全新浏览器上下文，默认 1440×900，可选 1280×800。不用于敏感数据、外站、登录态或真实写操作。
4. [engineering-knowledge-capture](.agents/plugins/codex-orchestrator/skills/engineering-knowledge-capture/SKILL.md) 由 Astra 给出工程依据、Gemini 核实，`codex_capture` 归档，`codex_recall` 回读。历史笔记只作参考。

## 本机目录

| 目录 | 内容 |
| --- | --- |
| `D:\MyAss\tools\antigravity--codex` | 源码。仅这个目录推送 GitHub |
| `D:\MyAss\knowledge\<项目名-路径摘要>` | 中文 Markdown，按主题保留版本。相同内容去重，回查取最新版本。相同 Git common dir 的 worktree 共用知识；项目迁移或重新克隆会产生新键 |
| `D:\MyAss\evidence` | 分项目保存的桌面截图。截图可能含页面数据，仅对脱敏测试页保存 |
| `D:\MyAss\runtime\jobs` | 本机派单任务书、会话标识、事件、Diff、报告和错误日志。多项目共用日志根，非访问隔离机制 |
| `D:\MyAss\lab`、`D:\MyAss\verification` | 本地演练和验证资料，不进入源码仓库 |
| `%USERPROFILE%\.gemini\config\plugins\codex-orchestrator` | 已安装插件副本。工具自身的聊天历史、认证和偏好继续使用各自原生目录 |

本机 MyAss 配置下，Bridge 将派单限制为 `read-only` 或 `workspace-write`。原会话返工要匹配已记录的工作目录和权限，无法确认来源时仅允许只读。请保留要返工的 `runtime\jobs` 记录。只让工具处理当前授权项目。插件按用户级加载，保留原有 CLI 能力，不强制项目白名单。笔记有基础敏感内容检查，日志与截图并非自动全面脱敏，使用前核对数据范围。关闭 MCP 可能终止仍在运行的子任务，先等待完成。知识归档不会替你提交、推送或部署项目。

## 安装、更新、检查与停用

需要 Windows、Python 3.12+、Git、Node.js、已登录的 Antigravity 和兼容的 Codex CLI。桌面辅助工具使用 Playwright 及其 Chromium。若缺失可按需运行 `python -m pip install playwright` 和 `python -m playwright install chromium`。在源码根目录用 PowerShell 运行：

~~~powershell
$codexPath = (Get-Command codex.exe -ErrorAction Stop).Source
& $codexPath --version
python scripts/install.py --only codex-orchestrator --codex-exe $codexPath --dry-run
python scripts/install.py --only codex-orchestrator --codex-exe $codexPath
agy plugin validate "$HOME/.gemini/config/plugins/codex-orchestrator" --strict --json
agy plugin list --json
~~~

若 Codex Desktop 更新后改变了可执行文件位置，确认实际路径后重新执行上面命令。若命令行找不到 agy 可使用 `& "$env:LOCALAPPDATA\agy\bin\agy.exe" plugin list --json`。启动新对话；桌面端尚未刷新时，等活跃任务完成后重启 Antigravity。命令 `agy mcp list` 可能只列独立配置，插件以 `agy plugin list --json` 和真正的工具调用为准。更新前避免覆盖自己在插件副本里的手工修改，维护源码后重新安装。

临时停用 `agy plugin disable codex-orchestrator`，恢复用 `agy plugin enable codex-orchestrator`。若要卸载，先看 `python scripts/install.py --uninstall codex-orchestrator --dry-run`，确认后去掉 `--dry-run`。知识目录不在插件安装清单中。此版本不要求安装独立额度监控插件。

## 复测

~~~powershell
python -I -m unittest discover -s .agents/plugins/codex-orchestrator/tests -v
python -I -m unittest discover -s scripts/tests -v
python -I -m unittest discover -s .agents/tests -v
node codex-history-ui/sidecars/codex_history/tests/test_codex_history.mjs
node plugins/tri-quota-monitor/sidecars/tri_quota/tests/test_tri_quota.mjs
~~~

以上为离线测试及本机桌面浏览器测试，不代表真实模型调用。联调时在独立样例仓库确认真实 Worker 生成的文件、测试和返回的 session_id，复核返工是否沿用相同会话，并在新对话回查归档。禁止把测试业务素材或任务日志提交到这个仓库。

## 本机联调记录（2026-12-14）

在 Windows 上通过 `agy -p` 使用 Neon 和 Carbon 调用本地插件。没有指定执行者的跨模块改造触发了先询问。真实 Astra 完成 Python 修复和桌面演示页改造。首次从 Codex Desktop 内启动子 CLI 时，父进程的 Windows 沙箱注册标记使命令失败。插件现仅对子进程移除该标记，由 CLI 自行建立沙箱。续接原会话后验证了页面筛选，并由新对话在同一项目取回知识。演示只用脱敏样例，未验证生产、真实多人 Swarm、桌面客户端具体弹窗或人工 UAT。

[上游说明](README.upstream.md) 仅供追溯。上游一键远程安装指令会拉取原始版本，个人定制版请使用本页本地安装方式。
