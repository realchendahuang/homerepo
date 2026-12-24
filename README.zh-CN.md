# HomeRepo

**面向 AI Coding Agent 的零依赖开源元工作区（Meta Workspace）。**

[English](README.md) | 简体中文

> 受 [The Home Repo Pattern](https://www.aihero.dev/the-home-repo-pattern) 启发，进一步工程化为零第三方依赖、零 LLM 消耗、跨 Agent 通用的**全机元工作区控制平面**——从 5 个仓平滑扩展到 50+ 代码仓、外部项目、远程 SSH 主机与整机运维。

---

## 为什么做 HomeRepo？

当你的工作横跨几十个独立仓库（公私混杂、多技术栈、客户端/小程序、服务器部署脚本），在单个仓库里启动 AI Agent 会让它失去全局视野；而手工在 `AGENTS.md` 里维护几十个仓库指针很快就会腐烂并撑爆上下文。

**HomeRepo** 用纯 Python 3 标准库（零 `pip` 依赖）把 Home Repo Pattern 升级成完整的 **Meta Workspace（元工作区）**：

| 能力维度 | 手工维护 Home Repo | **HomeRepo（Meta Workspace）** |
|---|---|---|
| **仓库发现与防腐烂** | 手写 Markdown 指针表 | 零 LLM 并发 `homerepo refresh` 自动生成活/冷分层索引（`local/projects.md`） |
| **超过 20 仓的上下文预算** | 手工按领域拆文件 | 自动生成 1:1 `/p-<slug>` 零膨胀项目 Skill（`disable-model-invocation: true`）+ 模糊路由 `homerepo route` |
| **换机 / 云端沙箱自动拉仓** | 手工复制 `git clone` 注释 | 脱敏便携清册 `local/manifest.json` + `homerepo ensure <repo>\|--active` 缺失即克隆 |
| **跨会话项目记忆** | 零散笔记 | 全局 `core.excludesfile` 忽略 `.homerepo/`，原地沉淀 `STATE.md` / `ASKS.md` 且零污染业务仓 `git status` |
| **跨仓 Skill 去重与防分叉** | 人工排查 | 四分桶 `homerepo skills audit`（`shared` / `duplicate` / `repo-specific` / `installed`）+ SHA-256 分叉检测 |
| **多 Agent 并发改同仓** | 互相踩脏工作区 | 轻量隔离工作树 `homerepo wt add\|list\|remove`（统一位于 `~/.homerepo-worktrees/`） |
| **纳管范围** | 仅 Git 仓库 | **本地仓 + 外部非标准目录 + 远程 SSH 主机拓扑 + 整机运维文档** |
| **安全与凭据防线** | 仅靠 Prompt 口头约束 | 自动化 `homerepo doctor` 密钥/私钥/路径体检 + `pre-commit` 防泄漏钩子 |

---

## 2 分钟快速上手

1. 在 GitHub 上点击 **Use this template** 创建属于你的**私有**仓库（如 `yourname/homerepo`），克隆到本地：

```bash
git clone <your-private-homerepo-url> ~/homerepo
cd ~/homerepo
```

2. 一键幂等装机（链接 CLI、统一 `~/.agents/skills/homerepo` 与 Claude/Codex/Gemini/Pi 桥接、配置全局 `.homerepo/` 忽略、安装 `pre-commit` 防密钥钩子）：

```bash
python3 bin/homerepo setup --hooks          # 加上 --alias-hr 可同时创建短命令 `hr`
homerepo init
```

3. 编辑 `local/homerepo.json` 配置 `code_roots` 和别名，或直接复制交互式冷启动 Prompt 让 AI 分轮追问自动帮你配好：

```bash
homerepo bootstrap-prompt --lang zh | pbcopy
```

4. 扫描、审计并体检：

```bash
homerepo refresh
homerepo skills audit
homerepo tidy
homerepo doctor
```

5. 用 **Claude Code / Codex / Cursor / Antigravity / Pi** 直接打开 `~/homerepo` 即可开工（根目录同时提供 `AGENTS.md` 与 `@AGENTS.md` 薄指针 `CLAUDE.md`）。

> 提示：在你的**私有**模板克隆仓中，若希望把个人 `local/` 档案与 `/p-<slug>` 纳入私有 Git 版本备份，删掉 `.gitignore` 顶部的 `local/` 和 `.agents/skills/p-*/` 两行即可。

---

## 常用 CLI 速查

全部命令均为纯 Python 3 标准库实现，零 LLM Token 消耗：

| 命令 | 用途 | 示例 |
|---|---|---|
| `homerepo setup [--dry-run] [--hooks] [--alias-hr]` | 幂等装机与自愈（CLI/Skill 软链、全局 `.homerepo/` 忽略、防密钥钩子） | `homerepo setup --hooks --alias-hr` |
| `homerepo init [dir]` | 非破坏性初始化 `local/`（含 `hosts.md` 与 `system/` 骨架） | `homerepo init` |
| `homerepo refresh [dir] [--prune] [--prune-manifest]` | 并发扫描多根目录，生成 `projects.md`、`asks.md`、`manifest.json`、`.index.json` 与 `/p-<slug>` | `homerepo refresh --prune` |
| `homerepo ensure [repo...] [--active\|--all] [--dry-run]` | 查看 `local/manifest.json` 状态或按需自动 `git clone` 缺失仓库 | `homerepo ensure --active --dry-run` |
| `homerepo route <query...> [--kind project\|host\|system]` | 全维度模糊路由（本地仓、别名、标签、远程主机、整机运维文档） | `homerepo route "支付网关" --json` |
| `homerepo show <repo> [--json]` | 单仓快路径接手简报（Git/ahead、关联部署主机与护栏、完整 `STATE.md`、未关闭 `ASKS`） | `homerepo show my-api` |
| `homerepo skills sync\|list\|prune\|audit [--json]` | 管理 `/p-<slug>` 技能或执行跨仓四分桶 Skill 去重审计 | `homerepo skills audit` |
| `homerepo wt add\|list\|remove <repo> [task]` | 为多 Agent 并发修改同一 Git 仓创建、查看与安全清理隔离 `git worktree` | `homerepo wt add my-api fix-auth` |
| `homerepo ask <repo> open\|done\|dropped ...` | 原子 append-only 写入目标仓 `ASKS.md` 并同步汇总到 `local/asks.md` | `homerepo ask my-api open "确认发版窗口" --due 2026-12-31` |
| `homerepo state <repo> [--init] [--check]` | 查看、懒创建 `.homerepo/STATE.md` 或检查是否超出 45 行预算 | `homerepo state my-api --init` |
| `homerepo hosts [--json]` | 结构化列出 `local/hosts.md` 中的远程 SSH 主机、部署项目与操作护栏 | `homerepo hosts --json` |
| `homerepo tidy [dir] [--live] [--system] [--json]` | 全机只读整理雷达（陈旧脏仓、未推送、孤儿仓、超期 `ASKS`、`STATE` 规范、重复 Skill、冷仓） | `homerepo tidy --stale-days 7` |
| `homerepo status [--live] [--json]` | 全机健康驾驶舱（磁盘、macOS LaunchAgents、`~/.ssh` 元数据、HomeRepo 自检、主目录雷达、项目总览） | `homerepo status` |
| `homerepo bootstrap-prompt [--lang en\|zh]` | 输出分轮追问式冷启动引导 Prompt（支持英文/中文） | `homerepo bootstrap-prompt --lang zh` |
| `homerepo doctor [--drift] [--strict] [--secrets-only] [--public-only]` | 全仓零凭据体检、全局忽略检查、漂移审计与公开仓导出安全校验 | `homerepo doctor --strict` |

---

## 自动化测试与公开仓安全审计

```bash
python3 -m unittest discover -s tests -v
python3 bin/homerepo doctor --public-only
```

## 开源协议

[MIT](LICENSE)
