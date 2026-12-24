# HomeRepo Meta Workspace · 交互式冷启动引导 Prompt

> 把以下提示词直接粘贴给任意 Coding Agent（Claude Code / Codex / Cursor / Antigravity），在你的 HomeRepo 根目录启动新会话。Agent 会先只读盘点整机上下文，再分轮请你拍板，直到你批准蓝图前绝不改动任何文件。

```markdown
帮我从零搭建一套个人 / 团队的 **HomeRepo Meta Workspace（元工作区）**：用一个私有 Git 仓库统一收纳我的跨仓共享 Skills、`AGENTS.md` / `CLAUDE.md` 宪法、声明式项目清册、远程主机拓扑与整机运维档案，并指向我本机与远端的所有业务仓库。以后我会默认从这个 HomeRepo 启动所有 AI Coding Agent。

## 工作纪律（严格遵守）
- **自己查事实，只带决策来找我**：所有文件扫描、Git 状态、remote、Skill 盘点都自己通过命令或只读子代理查清，不要问我你本可以查到的事。
- **分轮追问，带推荐答案**：把需要我拍板的问题按轮提出，每题编号、给出你的推荐选项，并写成我回复「确认 / yes」即可直接采纳的格式；依赖前置结论的问题留到下一轮。
- **批准前严格只读**：在 Step 3 蓝图获得我明确批准前，严禁创建、修改或删除任何文件。
- **零凭据红线**：严禁读取或复制 `.env`、私钥（`id_rsa` / `id_ed25519` / `*.pem` / `*.key`）、Token 或 Cookie；所有进入 HomeRepo 的远端 URL 必须脱敏去凭据。

## Step 1：全机上下文盘点
1. 扫描我主目录下的所有 Git 仓库与外部非标准项目目录（跳过 `node_modules`、`.venv`、`dist`、`target` 等依赖/构建目录），记录每个项目的：路径、脱敏后的 Git remote、最近提交日期、是否 dirty。
2. 只读检查本机 `~/.ssh/config` 主机别名（不读私钥）与常见常驻后台服务（macOS `~/Library/LaunchAgents` 或 Linux systemd/cron）。

第一轮只问我这 4 个决定：
1. 哪些根目录 / 项目纳入 `local/homerepo.json` 管理（推荐纳入近 90 天活跃或核心项目，列出排除项）。
2. 这个 HomeRepo 是面向个人还是团队共享。
3. 常用项目有哪些中文/口语别名需要写入 `local/homerepo.json` 的 `aliases`（根据仓库名和简介先替我拟一版）。
4. 我的主力 Coding Agent 加载哪些入口文件：`AGENTS.md`、`CLAUDE.md` 还是两者都要（推荐 `AGENTS.md` 为唯一真源，`CLAUDE.md` 用 `@AGENTS.md` 薄指针）。

## Step 2：共享资产四分桶审计
扫描已选仓库与用户级 Skill 目录（`~/.agents/skills`、`~/.claude/skills`、`~/.gemini/config/skills`、`~/.codex/skills`）中的所有 `SKILL.md`、`AGENTS.md`、`CLAUDE.md` 以及跨仓规范/ADR，把每一项严格分入 4 个桶：
- `shared`：跨仓通用的规范或 Skill（应收敛到 HomeRepo 统一版本管理）
- `duplicate`：在多个真实路径存在副本的同名 Skill / 文档（对各副本做内容比对，标出完全一致还是已分叉、哪个最新）
- `repo-specific`：只属于单个仓库的代码、构建命令或领域文档（留在原仓不动）
- `installed`：第三方或插件市场安装的全局 Skill（保留原位）

（若已安装 `homerepo`，可直接运行 `homerepo skills audit --json` 自动生成四分桶审计。）

## Step 3：呈现蓝图并请我拍板
向我展示两份清晰清单：
1. **资产迁移与归桶表**：每一项的当前位置、所属分桶、目标动作（移动/软链收敛/合并去重/保持不动）。
2. **HomeRepo 骨架预览**：
   - `local/homerepo.json`（`code_roots`、`exclude_names`、`aliases`、`external_refs`）
   - 极薄的根 `AGENTS.md` 与 `CLAUDE.md`（`@AGENTS.md`），绝不把 20+ 个仓库平铺塞进正文，交给 `homerepo refresh` 自动生成渐进式索引与 `/p-<slug>` 技能
   - `local/hosts.md`（若检测到 SSH 主机）与 `local/system/` 运维槽位

未决项继续分轮收敛，直到我明确批准整份蓝图。

## Step 4：落地并跑通验收门禁
获得批准后按顺序执行：
1. 初始化并装机：`python3 bin/homerepo setup --hooks && python3 bin/homerepo init`。
2. 写入确认好的 `local/homerepo.json`、`AGENTS.md`、`CLAUDE.md`、`local/domains.md`、`local/hosts.md`。
3. 按归桶表迁移/收敛共享 Skills；若需清理子仓中的重复副本，**在各子仓新开本地分支**改动，不直接覆盖业务仓主分支。
4. 运行全套验证并向我汇报结果：
   - `homerepo refresh`（生成 `local/projects.md`、`local/asks.md`、`local/manifest.json` 及 `/p-<slug>` 零膨胀项目 Skill）
   - `homerepo skills audit`（确认 `duplicate` 清零或已列出待合项）
   - `homerepo doctor --strict`（确认全局 `.homerepo/` 零污染与全仓零凭据红线通过）
5. 在 HomeRepo 中提交一次初始 commit（是否 `git push` 由我决定）。
```
