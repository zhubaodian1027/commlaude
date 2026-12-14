<div align="center">

# commlaude

**Communication-First 多模型编排 Skill——提供「多模型双 Harness MCP 版（[`commlaude`](./skills/commlaude/SKILL.md)）」与「零依赖纯 Antigravity 原生子代理版（[`commlaude-agy`](./skills/commlaude-agy/SKILL.md)）」两种开箱模式，一套方法论覆盖 Antigravity、Cursor、Codex、Claude Code 或任意 Agent 宿主，同时保留独立命令行渠道。**

让你最顺手的 Agent 稳坐 L1 沟通中枢，把只读架构规划、独立代码审查、快速编码、并行深度研究与批判性研究复核交给 L2–L4 专家角色：既可通过本地 stdio MCP（`bin/commlaude-mcp`）调度隔离的 **Codex CLI + Claude Code** 子代理与 7 个 Magpie `group/role-*` 语义路由组（零侵入 `~/.claude/` 与 `~/.codex/`），也可以在 Antigravity 中直接启用 **`commlaude-agy`**，**无需 Magpie、无需 MCP、无需外挂 CLI**，全部由 Antigravity 原生 Gemini 子代理跑完完整 7 档工作流。

[![GitHub Stars](https://img.shields.io/github/stars/zhubaodian1027/commlaude?style=flat)](https://github.com/zhubaodian1027/commlaude/stargazers)
![Agent Skill + MCP](https://img.shields.io/badge/Agent%20Skill%20%2B%20MCP-7c3aed?style=flat)
![Codex + Claude Dual Harness](https://img.shields.io/badge/MCP%20Harness-Codex%20%2B%20Claude-111827?style=flat)
![Antigravity Native](https://img.shields.io/badge/Zero--MCP%20Mode-commlaude--agy-0ea5e9?style=flat)
![Dependencies](https://img.shields.io/badge/Python-仅标准库-2563eb?style=flat)
![Isolation](https://img.shields.io/badge/配置边界-目录完全隔离-059669?style=flat)

[English](./README.md) · **简体中文**

[10 秒上手（纯 Antigravity `commlaude-agy`）](#10-秒极速上手纯-antigravity-原生版-commlaude-agy零-mcp--零-magpie) · [60 秒上手（多模型 MCP）](#60-秒极速上手多模型-skill--mcp) · [为什么做这个](#为什么选择-commlaude) · [七档位工作流与 MCP 工具](#七档位工作流与-mcp-工具) · [架构与角色组](#架构与语义角色组) · [独立命令行模式（可选）](#独立命令行模式可选) · [验证与审计](#验证与模型归因审计) · [卸载回滚](#撤回--卸载)

</div>

---

```mermaid
flowchart TB
    U["用户<br/>意图对齐与架构审批"] <--> L1["L1 沟通中枢（Skill + MCP）<br/>Antigravity · Cursor · Codex · 任意 Agent 宿主<br/>（或通过 bin/claude-orchestra 命令行启动）"]

    L1 -- "模式 1 · commlaude → bin/commlaude-mcp" --> MCP["本地 Stdio MCP Server<br/>Codex CLI + Claude Code 双隔离底座 + Magpie 语义路由"]
    L1 -. "模式 2 · commlaude-agy（零 MCP / 零 Magpie）" .-> AGY["Antigravity 原生子代理<br/>define_subagent / invoke_subagent（Model=inherit）<br/>复用同一套 5 角色真源与 7 档工作流"]

    MCP --> L2["L2 架构师 · ask_astra / astra-architect (严格只读 + 联网)<br/>group/role-architect<br/>第一性原理 vs 务实双方案蓝图"]
    MCP --> L3["L3 拆解与审查 · run_reviewer / reviewer (只读 + 测试)<br/>group/role-reviewer<br/>原子任务图 · 独立运行测试与代码审查"]
    MCP --> L4a["L4a 快速 Worker · run_worker / worker (读写/侦察)<br/>group/role-worker-code<br/>限定范围编码 · 测试 · 文档 · 侦察"]
    MCP --> L4b["L4b 深度 Smart Worker · run_smart_worker / smart-worker (读写/联网)<br/>group/role-smart-worker<br/>批量论文精读 · 文献综述 · 创造性写作"]
    MCP --> L4c["L4c 研究批评家 Critic · run_critic / critic (只读/联网/Bash)<br/>group/role-critic<br/>前置扩词线索 · 假设证伪 · 数值反例"]
    AGY -.-> L2
    AGY -.-> L3
    AGY -.-> L4a
    AGY -.-> L4b
    AGY -.-> L4c

    AM["Auto Mode 与轻量辅助请求"] -. "独立旁路锁定 (stays=off)" .-> L5["group/role-auto-mode<br/>低延迟无状态权限与杂活判定"]
```

```text
$ ./bin/orchestra-audit --since '2026-11-23T00:00:00Z'
| Requested                | Served         | Calls | Avg ms | Errors |
| ------------------------ | -------------- | ----- | ------ | ------ |
| group/role-communicator  | <hub-model>    |    12 |   6420 |      0 |
| group/role-architect     | <arch-model>   |     2 |  18900 |      0 |
| group/role-reviewer    | <review-model> |     4 |  14300 |      0 |
| group/role-worker-code   | <code-model>   |     8 |   4150 |      0 |
| group/role-smart-worker  | <smart-model>  |     5 |  22100 |      0 |
| group/role-critic        | <critic-model> |     2 |  16400 |      0 |
| group/role-auto-mode     | <fast-model>   |    19 |    910 |      0 |
```

> [!NOTE]
> `commlaude` 在同一仓库内提供两种并列模式（共享同一份 `.claude/agents/*.md` 角色真源与 7 档工作流，零维护漂移）：
> - **多模型 MCP 版（[`skills/commlaude/SKILL.md`](./skills/commlaude/SKILL.md) + [`bin/commlaude-mcp`](./bin/commlaude-mcp)）**：通过隔离的 `.codex/`（`CODEX_HOME`）与 `.claude/`（`CLAUDE_CONFIG_DIR`）调度 **Codex CLI + Claude Code** 子代理与 Magpie `group/role-*` 路由，**绝不修改全局 `~/.claude/`、`~/.codex/` 或你原有的 Magpie 绑定**。
> - **纯 Antigravity 原生版（[`skills/commlaude-agy/SKILL.md`](./skills/commlaude-agy/SKILL.md)）**：**零 MCP、零 Magpie、零外挂 CLI 依赖**，全部通过 Antigravity 原生 `define_subagent` / `invoke_subagent`（默认 `Model="inherit"`）与原生事件唤醒运行。
> - **Antigravity 按角色混搭版（[`skills/commlaude/SKILL.md`](./skills/commlaude/SKILL.md) `antigravity-hybrid`）**：在同一会话内按角色自由混搭原生子代理与 MCP（默认 `smart-worker` 走 AGY 原生 `Model="inherit"` 同主对话模型，`critic` / `astra` / `reviewer` 走 MCP Codex + Magpie `group/role-*` 实现内核只读沙箱与跨家族对抗，共享 `work_cache/` 并无缝衔接 1 轮 `Verify-or-Rebut`）。

---

## 为什么选择 `commlaude`？

### 开发初衷：重写“聪明模型驾驭效率模型”的旧范式

大多数多代理方案都默认同一种分工：**让最聪明的推理模型坐在主会话，去指挥便宜的效率子代理干活。**

但在真实高强度使用中，这套模式越来越别扭。我经常用 **GPT-6 Astra / GPT-6.2 Astra** 这类最高智能模型做技术参考和关键决策，但直接和它对话非常消耗精力——它太不讲人话，而且夹杂着大量防御性表达，真正有用的判断总要反复剥离。反观 **Gemini 4 Neon**，实际用下来非常顺手：有不俗的智慧、扎实的办事能力与效率，最难得的是**非常讲人话**（上一个让我如此满意的模型是 **Kimi K3**，可惜 **K3.1 Pro** 又被后训练成了不讲人话的风格）。

这让我意识到一个此前被忽略的核心问题：**在人机协作中，“能不能说人话”才是最影响使用体验和任务进度的关键。** 以往“聪明模型直面用户、再去驾驭效率模型”的子代理模式，或许需要更新了。

于是我把 `commlaude` 做成了一套 **Communication-First** 的跨宿主编排 Skill：让你日常最顺手的 Agent（**Antigravity**、**Cursor**、**Codex**、**Claude Code** 或任何支持 Agent Skills + MCP 的宿主）坐在 L1 直接面向你沟通，把顶级推理与专家角色收进清晰的本地 MCP 工具边界，同时用 `group/role-*` 将角色与具体模型彻底解耦——哪怕某代模型后训练变味，也只需在网关层换人，工作流本身零改动。

整套体系由 **1 份跨宿主编排 Skill**、**5 个本地 MCP 工具**、**7 档位工作流**与 **7 个语义路由组**构成：

- **跨宿主编排 Skill（`skills/commlaude/SKILL.md` + `bin/commlaude-mcp`）**：核心编排协议沉淀为标准可移植 `SKILL.md`，通过零依赖本地 stdio MCP 统一调度 5 个隔离 Claude Code 子代理；平时直接在你常用的 Agent 宿主中自然对话调用，需要纯终端环境时也可以通过命令行（`bin/claude-orchestra`）直接启动。
- **声音隔离（"Thinker Thinks, Communicator Speaks"）**：L2 架构师（`ask_astra`）严格只读，只产出**激进第一性原理 vs 稳健务实**双方案蓝图；L1 负责转译成直指本质的人话并补充独立批判，**经人明确批准后才允许改代码**。
- **工程线与科研线对称闭环**：代码线由 `run_worker`（限定 `allowed_files`）与 `run_reviewer`（无写文件权限、独立跑测、最多 2 轮修订）构成；科研线由 `run_smart_worker`（并行精读与综述落盘）与 `run_critic`（只读 + 联网 + 临时 `Bash` 的异构批评家伴侣，与 `ask_astra` 严格隔离）构成。
- **角色与模型彻底解耦**：所有子代理、技能与命令只绑定语义角色组（`group/role-*`），不写死任何具体厂商或模型名。换模型、改回退链、配时段规则全在网关层完成，编排层零改动。

### 对比一览

| 维度 | 单模型 Agent | 手写零散子代理 | `commlaude` |
| --- | :---: | :---: | :---: |
| 跨宿主通用（Antigravity / Cursor / Codex / Claude Code） | 无 | 无 | **标准 Skill（`skills/commlaude/`）+ `bin/commlaude-mcp`** |
| 沟通 / 架构 / 审查 / 快速编码 / 深度批量 / 批评家分工 | 无 | 手动切换 | **7 个语义 `group/role-*` 路由组** |
| 架构师只读 + 写代码前人工审批闸门 | 无 | 靠提示词自觉 | **工具权限 + 流程双约束（`ask_astra`）** |
| 独立代码测试审查且禁止直接改代码 | 无 | 少见 | **强制隔离（`run_reviewer`：`Read/Grep/Glob/Bash`）** |
| 原生并行批量研究/精读 + 异构批评家伴侣 | 手动 | 自行写脚本 | **`run_smart_worker` ↔ `run_critic`（与 `astra` 隔离）** |
| 可选纯终端独立 CLI 与同名 Slash 命令 | 不适用 | 手动 | **`bin/claude-orchestra` + 7 个 Slash 命令** |
| Auto Mode 分类器独立锁定，不跟随主模型漂移 | 无 | 无 | **`CLAUDE_CODE_AUTO_MODE_SERVER=0`** |
| 零侵入 `~/.claude/` 且支持一键卸载 | 不适用 | 改写全局目录 | **目录隔离 + `./uninstall.sh`** |
| 事后核对 `Requested` 与 `Served` 真实模型归因 | 无 | 无 | **`./bin/orchestra-audit`** |

---

## 10 秒极速上手：纯 Antigravity 原生版 `commlaude-agy`（零 MCP / 零 Magpie）

如果你使用 **Antigravity**，只想直接用上这套 L1–L4 角色分工与 7 档工作流，**不想装 Magpie、不想配 MCP、也不想装 Codex / Claude CLI**，直接克隆并软链两个 Skill 目录即可：

```bash
git clone https://github.com/zhubaodian1027/commlaude.git && cd commlaude
ln -sfn "$(pwd)/skills/commlaude" ~/.gemini/config/skills/commlaude
ln -sfn "$(pwd)/skills/commlaude-agy" ~/.gemini/config/skills/commlaude-agy
```

新开 Antigravity 会话后直接喊 **`commlaude-agy`** 即可（例如*“用 commlaude-agy 的 astra 对比两套架构方案”*、*“用 commlaude-agy 的 smarter+critic 精读这 3 篇论文”*）：
- **零 MCP 调用**：强制禁调 `ask_astra` / `run_*` / `check_job` / `commlaude-wait`，所有子代理默认 `Model="inherit"` 跟随主对话 Gemini 模型，并强制 `EnableMCPTools: false`、`EnableSubagentTools: false`；
- **零轮询唤醒**：并发波次走原生 `invoke_subagent` + 事件自动唤醒，同话题追问 / `Verify-or-Rebut` 1 轮修订用 `send_message` 续聊原 `conversationId`；
- **完整规则手册**：见 [`skills/commlaude-agy/SKILL.md`](./skills/commlaude-agy/SKILL.md) 与 [`skills/commlaude/references/antigravity-native.md`](./skills/commlaude/references/antigravity-native.md)。

---

## 60 秒极速上手（多模型 Skill + MCP）

如果你希望不同角色路由到不同厂商的顶尖模型（例如 GPT 跑架构/审查/深研/批评家 + Grok/DeepSeek 跑快工），按下面 4 步启用多模型双 Harness MCP 模式：

**前置条件**：macOS / 类 Unix、Codex CLI（`/opt/homebrew/bin/codex` 或 `CODEX_BIN`，GPT 角色默认 Harness）和/或 Claude Code CLI（`/opt/homebrew/bin/claude` 或 `CLAUDE_BIN`，`run_worker` 默认 Harness）、本机运行中的 Magpie 网关（默认 `http://127.0.0.1:3425`）、Python 3（仅标准库，0 第三方依赖）。

### 1. 克隆仓库、初始化路由组并静态校验

```bash
git clone https://github.com/zhubaodian1027/commlaude.git && cd commlaude
./setup-magpie.sh          # 创建 7 个 group/role-* 路由组（首次运行自动保存 Magpie 回滚快照）
./bin/orchestra-verify     # 校验跨宿主 Skill、commlaude-agy、子代理路由、权限边界与脚本语法
```

正常校验输出：

```text
OK: 34 required files, portable skill, agent routing, tool restrictions, and script syntax verified.
Portable skill: <repo>/skills/commlaude/SKILL.md
MCP server: <repo>/bin/commlaude-mcp
Isolated config: <repo>/.claude
Live Magpie routing is checked separately by scripts/routing_smoke_test.sh.
```

### 2. 注册本地 stdio MCP Server

将 `bin/commlaude-mcp` 加入宿主 Agent 的 MCP 配置（例如 Antigravity `~/.gemini/config/mcp_config.json`，或 Cursor / Codex / Claude Code 的 MCP 配置）：

```json
{
  "mcpServers": {
    "commlaude": {
      "command": "/path/to/commlaude/bin/commlaude-mcp"
    }
  }
}
```

### 3. 软链跨宿主编排 Skill（`skills/commlaude`）

将 [`skills/commlaude`](./skills/commlaude/SKILL.md) 软链进对应 Agent 的 skills 目录：

```bash
# Antigravity（标准 MCP 编排 + 可选纯原生 Gemini 子代理版 commlaude-agy）
ln -sfn /path/to/commlaude/skills/commlaude ~/.gemini/config/skills/commlaude
ln -sfn /path/to/commlaude/skills/commlaude-agy ~/.gemini/config/skills/commlaude-agy

# 或 Claude Code / Cursor / 其他支持 Agent Skills 的宿主
ln -sfn /path/to/commlaude/skills/commlaude ~/.claude/skills/commlaude
```

*（此前指向 `integrations/antigravity/skills/commlaude` 的软链已通过相对软链无缝兼容，无需重绑。）*

### 4. 直接在宿主对话中使用

现在就可以在你的 L1 对话里直接点名调用——例如*“用 commlaude 的 astra 对比两套架构方案”*、*“用 commlaude 的 smarter 并行精读这 4 篇论文，再用 critic 做一轮 post-audit”*，或*“走完整 commlaude 流程重构这个模块”*。

> [!TIP]
> **纯原生（`commlaude-agy`）与按角色混搭（`hybrid`）**：在 Antigravity 里点名 **`commlaude-agy`** 可全量走原生子代理（零 MCP）；点名 **`commlaude hybrid` / 混搭**（例如*“用 hybrid 跑 smarter+critic”*）则默认让 `smart-worker` 走 AGY 原生子代理（`Model="inherit"`，同主对话模型），而 `critic` / `astra` / `reviewer` 走 MCP Codex + Magpie（也支持逐角色自由覆写）。详见 [`skills/commlaude/references/antigravity-native.md`](./skills/commlaude/references/antigravity-native.md)。

<details>
<summary><strong>可选：通过环境变量自定义每个角色组的模型链</strong></summary>

`setup-magpie.sh` 内置了一组参考映射；你无需改动脚本，直接传入逗号分隔的模型优先级列表即可覆盖：

```bash
ROLE_COMMUNICATOR_MODELS="<primary>,<fallback>" \
ROLE_ARCHITECT_MODELS="<primary>,<fallback>" \
ROLE_REVIEWER_MODELS="<primary>,<fallback>" \
ROLE_WORKER_CODE_MODELS="<primary>,<fallback>" \
ROLE_SMART_WORKER_MODELS="<primary>,<fallback>" \
ROLE_CRITIC_MODELS="<primary>,<fallback>" \
ROLE_AUTO_MODE_MODELS="<primary>,<fallback>" \
./setup-magpie.sh
```

`setup-magpie.sh` 内置三条安全保护：
1. 首次运行自动保存带时间戳的 Magpie 回滚快照，快照名仅记录在被 git 忽略的 `.magpie-setup-state`。
2. 如发现同名 `group/role-*` 组已存在且非本安装创建，拒绝覆盖并退出。
3. 不修改现有 Magpie 主模型、四个 tier 或全局 subagent 绑定。

</details>

---

## 七档位工作流与 MCP 工具

### 暴露的本地 MCP 工具（`bin/commlaude-mcp`）

全部 5 个专家工具均支持多线程真并发波次、指定项目目录 `cwd`、通过 `session_id` 无缝 `--resume` 续传与 `background: true` 异步派发，自动将运行状态与日志持久化到 `logs/jobs/`，并在 CLI 层强制锁定权限边界：

| MCP 工具 | 底层子代理、默认 Harness 与路由组 | 权限边界与用途 |
| --- | --- | --- |
| `ask_astra` | `astra-architect`（**Codex CLI** 默认，`group/role-architect`，默认 `effort=xhigh`） | OS 内核只读沙箱 + 联网（`--sandbox read-only`；切 Claude 时禁用 `Edit/Write/MultiEdit/NotebookEdit/Bash`）；支持 `mode="architecture" \| "diagnosis" \| "critique"`、`effort="low" \| "medium" \| "high" \| "xhigh" \| "max" \| "ultra"`、`harness` 切换与 `background: true` |
| `run_reviewer` | `reviewer`（**Codex CLI** 默认，`group/role-reviewer`，默认 `effort=high`） | OS 内核只读沙箱 + 安全验证；默认 `mode="REVIEW"`，支持 `mode="DECOMPOSE"`、`effort="low".."ultra"`、`harness` 切换与 `background: true` |
| `run_worker` | `worker`（**Claude Code** 默认，`group/role-worker-code`） | 支持 `mode="execution"` 或严格只读 `mode="scout"`，可选 `harness="codex"`、`worktree: true`、`background: true` |
| `run_smart_worker` | `smart-worker`（**Codex CLI** 默认，`group/role-smart-worker`，默认 `effort=medium`） | 批量论文精读、文献综述与深度写作（`--sandbox workspace-write`；如需中途动态读本地 PNG 可传 `harness="claude"`），可选 `effort="low".."ultra"`、`worktree: true`、`background: true` |
| `run_critic` | `critic`（**Codex CLI** 默认，`group/role-critic`，默认 `effort=high`） | OS 内核只读沙箱 + 联网 + 内存内联 `Bash` 反例验证；支持 `mode="post_audit" \| "pre_scout"`、`effort="low" \| "medium" \| "high" \| "xhigh" \| "max" \| "ultra"`、`harness` 切换与 `background: true` |
| `check_job` / `cancel_job` / `bin/commlaude-wait` | 本地任务注册表（`logs/jobs/`） | `bin/commlaude-wait` 将 1 个或多个后台 `job_id`（`--all`/`--any`）桥接为宿主后台命令，跑完自动唤醒主对话（零轮询、零额外 LLM 消耗）；`check_job` 随时查询状态/日志尾行与结果（支持 `wait_seconds` `0..120`）；`cancel_job` 终止整组运行中进程 |

可选 MCP 环境变量：`COMMLAUDE_HARNESS`（全局强制 `codex` / `claude` 回退开关）、`COMMLAUDE_HARNESS_<TOOL>`（按工具覆写，如 `COMMLAUDE_HARNESS_RUN_WORKER=codex`）、`COMMLAUDE_MCP_TIMEOUT`（默认 `900` 秒）、`COMMLAUDE_MCP_PERMISSION_MODE`（默认 `auto`，仅用于可写 Worker）、`COMMLAUDE_LOG_DIR`（默认 `<repo>/logs/jobs`）。Codex 隔离配置位于仓库内 `.codex/`（通过 `CODEX_HOME` 隔离，零侵入 `~/.codex/`）。可定期运行 `./bin/orchestra-gc --dry-run` 清理过期任务日志与隔离 `.claude/projects/` 会话历史（默认 `--days 7 --keep-jobs 30`，自动保留运行中任务与 `memory/`）。

### 七档位按需编排协议

由 [`skills/commlaude/SKILL.md`](./skills/commlaude/SKILL.md) 统一定义（可选 CLI 模式下对应 7 个同名 Slash 命令）：

| 档位 | 主入口 MCP 工具 | 可选 CLI 命令 | 适用场景 | 关键约束 |
| --- | --- | --- | --- | --- |
| **Astra 架构问诊** | `ask_astra` | `/astra` | 架构讨论、难题诊断、第一性原理权衡 | 严格只读；防锚定 `<400` 词简报；不改代码 |
| **独立只读审查** | `run_reviewer(mode="REVIEW")` | `/reviewer` | 对代码、diff、commit/PR、测试或文档做独立审查 | 全新会话；只读 + 安全 `Bash`；阻塞门槛 `likelihood * severity >= 12` |
| **直接 Worker** | `run_worker` | `/worker` | 边界清晰的改代码/修 Bug、补测试、改文档或只读侦察 | `mode="execution"` 或只读 `mode="scout"`；无独立审查 |
| **并行 Smart Worker** | `run_smart_worker`（并发波次） | `/smarter` | 批量论文精读、文献综述、深度调研写作、复杂分析 | 互不重叠的 `allowed_files`；可选搭配 `run_critic` 伴侣（与 `ask_astra` 隔离） |
| **研究批评家 Critic** | `run_critic` | `/critic` | 批判性质询、跨学科前置扩词排雷、或对 `smart-worker` 产物做反例复核 | 原文件直传不喂摘要；只读 + 联网 + 临时 `Bash`；严格区分 `VERIFIED_DEFECT` 与 `UNVERIFIED_LEAD` |
| **快速监督委派** | `run_reviewer` + `run_worker` / `run_smart_worker` | `/fast-delegate` | 设计已清楚的功能实现、缺陷修复、范围重构 | 跳过架构审批，保留独立测试与审查（单任务最多 2 轮修订） |
| **完整四层编排** | `ask_astra` → `run_reviewer` ↔ `run_worker` / `run_smart_worker` | `/commlaude` | 复杂特性、大型重构、方案不确定的研发任务 | **架构经人明确批准后才写代码**，单任务最多 2 轮修订 |

#### 科研伴侣闭环（`smarter ↔ critic`，与 `astra` 严格隔离）

常规 `smarter` 任务保持单跳直出（**Tier 0**）；高价值科研件按需外挂 `critic`（**Tier 1** 干后闭环；**Tier 2** 高赌注开题/查重加干前 `pre_scout`；3–5 篇并发精读波次仅在**汇总综合稿**处挂载 **1 个** `post_audit` 做 Fan-in 复核）：

```text
[干前 · Tier 2 专属：仅高赌注开题 / 查重]
  L1 ──→ critic(pre_scout, 新会话) ──→ 提炼跨学科词表 + 中性 UNVERIFIED_LEAD 问题 ──→ 喂给 smarter 定向精读

[干后 · 核心闭环（1 轮封顶）]
  L1 ──→ smarter 写完初稿（保留 session_id 与工作区内提取的原文 .txt）
     ──→ L1 仅发「裸路径：原 PDF/文本 + 初稿 + 客观规范」给独立新会话 critic(post_audit)
     ──→ L1 四路证据分流：
           • HOLD / 仅 NON_BLOCKING     → 直接放行交付并清理暂存 .txt（0 轮返工）
           • VERIFIED_DEFECT (fixable)  → 用原 session_id 唤醒 smarter（免重读全文）
                                          带「核实-反驳权协议」回原文逐条核实：ACCEPT 定点修补或 REBUT 贴证据，最多 1 轮
           • UNVERIFIED_LEAD            → 严禁盲改当前稿，转存「待读/排雷清单」供后续精读实锤
           • VERIFIED_DEFECT (fatal) /
             KILL_CANDIDATE             → 立即熔断停修，直报用户拍板（或经批准后新会话升级 ask_astra）
```

多步工程编排（`fast-delegate` / `commlaude`）会在目标项目的 `.orchestra/` 目录沉淀完整可追踪产物：

```text
<project>/.orchestra/<YYYYMMDD-HHMMSS>-<slug>/
├── 00-brief.md          # L1 提炼的问题定义、约束与验收标准
├── 01-blueprint.md      # L2 原始技术蓝图 + 人类审批结论
├── 02-tasks.json        # L3 拆解的原子任务图（含依赖、allowed_files 与 verification_cmd）
├── 03-reports/          # L4 各任务执行与验证证据
└── 04-review.md         # L3 独立测试与逐轮审查结论
```

---

## 架构与语义角色组

编排层只识别以下 **7 个语义路由组**，你可以按能力画像在 Magpie 中自由填入自己的模型与回退链：

| 角色层 | 语义路由组 | 权限边界 | 推荐能力画像（Model-Agnostic） | 默认路由策略 |
| --- | --- | --- | --- | --- |
| **L1 沟通中枢** | `group/role-communicator` | 宿主 Agent（Skill + MCP）或 CLI 主会话 | 沟通自然、上下文理解强、擅长总结转译与多步协作 | `routing=order` `stays=session` |
| **L2 架构师** | `group/role-architect` | 只读 + 联网检索 | 高深度推理、第一性原理建模、复杂架构与难题诊断 | `routing=order` `stays=session` |
| **L3 拆解与审查** | `group/role-reviewer` | 只读 + `Bash` 测试 | 任务分解严谨、边界条件敏感、擅长严格代码审查 | `routing=order` `stays=session` |
| **L4a 快速 Worker** | `group/role-worker-code` | 读写 + 测试 + 只读侦察 | 高性价比、响应快、代码实现准确且兼顾侦察与文档 | `routing=order` `stays=auto` |
| **L4b 深度 Smart Worker** | `group/role-smart-worker` | 读写 + 测试 + 联网检索 | 强推理、长文档忠实度与创造性综合能力强，适合并行精读论文与深度写作 | `routing=order` `stays=session` |
| **L4c 研究批评家 Critic** | `group/role-critic` | 只读 + `Bash` + 联网检索 | 异构批判性推理、可执行反例构造与跨学科扩词线索发现 | `routing=order` `stays=session` |
| **Auto Mode 与辅助杂活** | `group/role-auto-mode` | 权限分类与标题/摘要等辅助请求 | 极低延迟、低成本、适合高频无状态权限判定与轻量摘要 | `routing=order` `stays=off` |

> [!TIP]
> 运行时想调整任意角色的优先级或回退链，直接修改 Magpie 分组即可，无需重启会话或改提示词：
> ```bash
> magpie group set role-critic models=<model-a>,<model-b>
> ```

---

## 独立命令行模式（可选）

如果你需要纯终端环境、不想依赖外部 Skill/MCP 宿主，也可以直接启动同一套隔离 Claude Code CLI——以 `group/role-communicator` 作为 L1，直接使用内置的 7 个内联 Slash 命令（`/astra`、`/reviewer`、`/worker`、`/smarter`、`/critic`、`/fast-delegate`、`/commlaude`）：

```bash
./bin/claude-orchestra
```

<details>
<summary><strong>可选：配置短命令 alias（<code>commlaude</code>）</strong></summary>

在 `~/.zshrc` 中加入带标记的区块（卸载脚本会自动识别并仅删除该区块）：

```zsh
# >>> commlaude isolated launcher >>>
alias commlaude='/path/to/commlaude/bin/claude-orchestra'
# <<< commlaude isolated launcher <<<
```

执行 `source ~/.zshrc` 后，即可在任意项目目录直接运行：

```bash
commlaude
commlaude --resume
commlaude --version
```

</details>

---

## 验证与模型归因审计

### 静态检查与单元测试（不发起模型调用）

```bash
./bin/orchestra-verify
python3 -I -m unittest discover -s ./tests -p 'test_*.py'
```

### 真实路由冒烟测试与归因审计

```bash
# 向全部 5 个子代理角色组发起一次最小探测并核对网关日志
./scripts/routing_smoke_test.sh

# 仅读取本地 Magpie usage.jsonl 元数据（不读取提示词或密钥）
./bin/orchestra-audit
./bin/orchestra-audit --since '2026-11-20T00:00:00Z'
```

审计表会同时列出 `Requested`（请求的语义角色组）与 `Served`（实际提供服务的上游模型），发生自动回退时一目了然。

---

## 进阶配置与参考

<details>
<summary><strong>启动器环境变量与隔离机制</strong></summary>

`bin/claude-orchestra`（既被 `bin/commlaude-mcp` 在后台调用，也可作为可选独立 CLI 直接运行）会自动完成：
- 将 `CLAUDE_CONFIG_DIR` 固定指向本仓库的 `.claude/`，并导出 `ORCHESTRA_ROOT=<仓库目录>`；
- 直连本机网关 `http://127.0.0.1:3425`（使用非机密本地占位令牌 `magpie-local`）；
- 清除继承的 `CLAUDE_CODE_SUBAGENT_MODEL`、`ANTHROPIC_MODEL` 等全局路由覆盖，防止干扰子代理路由；
- 将 Auto Mode 分类器（`CLAUDE_CODE_AUTO_MODE_MODEL`、`CLAUDE_CODE_AUTO_MODE_SERVER=0`）与会话标题、工具折叠摘要、子代理命名等轻量辅助请求（`ANTHROPIC_SMALL_FAST_MODEL`、`ANTHROPIC_DEFAULT_HAIKU_MODEL`）统一锁定到 `group/role-auto-mode`；
- 默认关闭子代理每 30 秒一次的全量上下文后台进度摘要（`CLAUDE_CODE_DISABLE_AGENT_PROGRESS_SUMMARIES=1`），避免高推理子代理为生成 3–5 个词的状态标签反复消耗推理配额；
- 以软链接方式自动桥接全局 `~/.claude/skills/` 中的个人 Skill（不覆盖内置 7 个编排 Skill，失效软链接自动清理，且被 `.gitignore` 排除）。

可选启动环境变量：
- `ORCHESTRA_MAIN_MODEL`：默认 `group/role-communicator`
- `ORCHESTRA_EFFORT`：默认 `high`
- `ORCHESTRA_AUTO_MODE_MODEL`：默认 `group/role-auto-mode`
- `ORCHESTRA_AGENT_SUMMARIES`：默认 `0`（设为 `1` 可重新开启子代理 30 秒后台进度摘要）
- `ORCHESTRA_INHERIT_SKILLS`：默认 `1`（设为 `0` 可禁用全局 Skill 桥接并清理已桥接软链接）
- `ORCHESTRA_GLOBAL_SKILLS_DIR`：默认 `~/.claude/skills`
- `MAGPIE_BASE_URL`：默认 `http://127.0.0.1:3425`
- `CLAUDE_BIN`：默认 `/opt/homebrew/bin/claude`

</details>

<details>
<summary><strong>目录隔离边界与隐私审计</strong></summary>

本环境只在以下被 `.gitignore` 排除的位置写入运行数据：
- `skills/commlaude/SKILL.md` 为跨宿主编排 Skill 唯一源文件（`integrations/antigravity/skills/commlaude` 保留为兼容软链）；
- `.claude/` 采用白名单机制：仅追踪 `CLAUDE.md`、`agents/`、`commands/` 与内置 `skills/`，排除会话、设置、缓存与历史记录；
- 目标项目的 `.orchestra/`：多步编排工作流产物；
- 本目录的 `.smoke/`、`logs/`、`backups/`、`.magpie-setup-state`。

详见 [docs/PRIVACY_AUDIT.md](./docs/PRIVACY_AUDIT.md) 与 [docs/VERIFICATION.md](./docs/VERIFICATION.md)。

</details>

<details>
<summary><strong>常见问题</strong></summary>

- **启动时报网关连接失败**：确认本地 Magpie 正在运行，可执行 `magpie healthcheck`。
- **提示 `Model "group/role-..." isn't recognized · context assumed to be 200k tokens`**：这是 Claude Code 对自定义/分组模型 ID 的本地提示，不影响正常路由和调用。
- **某个角色实际走了回退模型**：用 `magpie group role-<角色>` 检查组内成员状态，再用 `./bin/orchestra-audit` 核对 `Requested` 与 `Served`。
- **如何无痛切回原生环境**：直接运行普通的 `claude` 命令即可，全局 `~/.claude/` 从未被改动。

</details>

---

## 撤回 / 卸载

先预览会被删除的范围（不修改任何内容）：

```bash
./uninstall.sh --dry-run --magpie
```

卸载本目录内的隔离运行时、运行产物以及 `~/.zshrc` 中带标记的 `commlaude` alias（保留 Magpie 路由组与 `skills/`）：

```bash
./uninstall.sh --yes
```

同时删除 7 个由本安装创建的 `group/role-*` 路由组：

```bash
./uninstall.sh --yes --magpie
```

> [!IMPORTANT]
> 卸载默认不会自动恢复整个 Magpie 快照，以免覆盖你之后做的无关调整。若希望完全回到安装前的 Magpie 状态，可查看本地 `.magpie-setup-state` 中的快照名并手动执行 `magpie use '<snapshot-name>'`。

---

## Roadmap

- [ ] GitHub Actions 自动化工作流（每次 Push/PR 自动运行 `bin/orchestra-verify` 与 `tests/`）
- [ ] 可选 `SubagentStop` Hook：在接收 `Status: DONE` 前校验存在非空验证输出
- [ ] 非 Magpie 网关（LiteLLM / OpenRouter 兼容代理）接入示例
- [ ] 录制 Skill + MCP 并行 `smarter ↔ critic` 波次演示

---

## Star History

<a href="https://www.star-history.com/#zhubaodian1027/commlaude&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=zhubaodian1027/commlaude&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=zhubaodian1027/commlaude&type=Date&theme=light" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=zhubaodian1027/commlaude&type=Date" />
 </picture>
</a>
