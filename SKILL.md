---
name: wb-chat-recovery
version: 1.2.8
description: 恢复/找回 WorkBuddy 本地聊天记录。扫描磁盘上 .jsonl 文件，与数据库对比，列出**侧边栏没显示的对话**（已删除/账号不匹配/未注册），让你勾选想恢复的，AI 自动执行恢复。触发词：恢复聊天记录、聊天记录丢了、找回对话、找回聊天记录、切账号记录没了、会话不见了。核心原理：让 sessions 表的 sid 注册 + user_id 对齐当前登录账号。本技能自带恢复脚本，AI 用 Bash 或 PowerShell 直接跑即可，无需 MCP、无需 GUI、无需任何安装。
---

# WorkBuddy 聊天记录恢复（纯技能 · 零安装 · 对话内使用）

> 本技能目录自带全部脚本，AI 触发后用 Bash（或 PowerShell，见下方「第 0 步」）直接跑，**不依赖 MCP 连接器、不依赖浏览器 GUI、不依赖任何双击安装**。

## ⚠️ 唯一标准执行流程（强制，不许偏离）

触发关键词后，**只能**按下面 4 步走，任何一步都不得替换、省略或改用其他方式：

| 步骤 | 唯一做法 |
|---|---|
| 1 扫描 | 跑 `scan` / `scan_structured`（只读）—— 用哪个 Shell 见下方「第 0 步」 |
| 2 渲染 | 生成可勾选表格，用 `show_widget` 内联渲染（勾选即回传 + 复制按钮兜底） |
| 3 执行 | 收到 `[恢复选择] <sids>` 后**立即**执行 `recover --apply --sid ...`（一条命令，不二次确认） |
| 4 收尾 | 告知结果 + 备份文件名 + 提示刷新查看 |

**触发关键词后，以下替代方式一律禁止：**
- ❌ 让用户回复编号（如「回复 #3 #7」）
- ❌ 用 AskUserQuestion 弹窗让用户选记录
- ❌ 只输出文本列表、让用户手动复制 sid 发回
- ❌ 让用户手动输入 sid / 文件名
- ❌ 加「提交保留」按钮、或任何"二选一"的分支让 AI 自己选
- ❌ 用户勾选后还要再确认一次才执行

**唯一交互 = 表格勾选 → 勾选即自动回传 `[恢复选择]` → AI 立即执行恢复。** 复制按钮只是 `sendPrompt` 自动回传失效时的兜底，不影响主流程。

## 何时使用
用户说"聊天记录没了/消失了/找不回""切账号后对话不见了""恢复/找回聊天记录""把记录拉回来"
"归档的对话找不到了""取消归档""归档了想找回来"等。

## 原理（实测）
- 对话原文在 `~/.workbuddy/projects/<项目>/<sid>.jsonl`（数据一直在磁盘上，不丢）。
- 侧边栏是否显示只取决于 `workbuddy.db` 的 `sessions` 表：
  ① sid 是否注册 ② `user_id` 是否等于当前登录账号 ③ `deleted_at` 是否为空 ④ `status` 是否为 `'archived'`。
- **四种「看不见」的原因（各不相同，可叠加）**：

| 状态 | 数据层的表现 | 恢复动作 |
| --- | --- | --- |
| 未注册 | `sessions` 表里没有这一行 | 登记到当前账号 |
| 账号不匹配 | `user_id` ≠ 当前账号 | 改写 `user_id` |
| 已删除 | `deleted_at` 不为 NULL | 置 `deleted_at = NULL` |
| **已归档** | **`status == 'archived'`** | **置 `status = 'completed'`** |

> ⚠️ **「归档」和「删除」是两条独立路径**：归档只改 `status`，**不动 `deleted_at`**。
> 一条会话可能同时中多条（例如「已归档 + 账号不匹配」），脚本会把需要的动作
> 收集成列表**逐条执行**，不会只挑一个做。

## 脚本位置（就在本技能目录，与 SKILL.md 同目录）
- `wb_chat_recovery.py` —— 恢复核心：`scan_structured(target)` 扫描、`build_recover_plan(...)` 建计划、`execute_recover_plan(...)` 执行（自动备份）；也有 CLI：`accounts / scan / recover`。
- `wb_chat_selection_widget.py` —— 表格生成器：`generate()` 返回可勾选表格 HTML。
- 本技能目录 = 本 SKILL.md 所在目录（装好后通常是 `~/.workbuddy/skills/wb-chat-recovery/`）。执行时 `cd` 到该目录即可（脚本用相对同目录 import，无绝对路径硬编码，适配任意用户名/安装位置）。

## 执行方式（AI 用 Bash 或 PowerShell + Python，全程不出 WorkBuddy）

### 第 0 步：先探测 Shell（**必做**）

**优先用 Bash。但有些 Windows 环境的 Bash 是坏的** —— `PATH` 里缺 `dirname` / `head`，
连 `cd` 都会失效，表现为 `command not found`。**先探测一句再决定走哪条分支**：

```bash
dirname . 2>/dev/null || echo BASH_BROKEN
```

- 输出 `BASH_BROKEN` 或报 `command not found` → **本机 Bash 不可用，改用 PowerShell**，
  并且**必须先设编码**（见下）。
- 正常输出 `.` → 用 Bash 分支即可。

### ⚠️ PowerShell 分支：必须先设编码，否则中文全是乱码

脚本内部已经做了 `reconfigure(encoding='utf-8')`，但 **PowerShell 读子进程 stdout 时按
系统 ANSI(GBK) 解码**。不设这两行，状态、标题、sid 会全部变成乱码，AI 无法解析：

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
```

⚠️ 另外：**PowerShell 里 `Remove-Item` 必须带 `-Confirm:$false`**，否则非交互模式下会静默失败。

### 关于 Python 与路径

用受管 Python 跑（环境里通常已提供，如 `~/.workbuddy/binaries/python/versions/*/python.exe`；
找不到就退回 `python` 命令）。`<技能目录>` 请用本 SKILL.md 的真实所在目录替换。

### 第 1 步：扫描（只读）

**Bash：**
```bash
cd "<技能目录>" && "<python>" wb_chat_recovery.py scan
```

**PowerShell：**
```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
Push-Location "<技能目录>"; & "<python>" wb_chat_recovery.py scan; Pop-Location
```

拿结构化数据 —— **Bash：**
```bash
cd "<技能目录>" && "<python>" -c "import wb_chat_recovery as c; import json; print(json.dumps(c.scan_structured(c.detect_target_user()), ensure_ascii=False))"
```

**PowerShell：**
```powershell
Push-Location "<技能目录>"; & "<python>" -c "import wb_chat_recovery as c; import json; print(json.dumps(c.scan_structured(c.detect_target_user()), ensure_ascii=False))"; Pop-Location
```

### 第 2 步：在聊天框渲染可勾选表格

**Bash：**
```bash
cd "<技能目录>" && "<python>" -c "import wb_chat_selection_widget as w; print(w.generate())"
```

**PowerShell：**
```powershell
Push-Location "<技能目录>"; & "<python>" -c "import wb_chat_selection_widget as w; print(w.generate())"; Pop-Location
```
把命令打印出的**完整 HTML**（从 `<h2` 开头到 `</script>` 结尾）原样作为 `widget_code` 传给 `show_widget` 渲染，不要截断、不要改写。

⚠️ 两个注意：
- 不要用 Read 工具读任何 .html 文件——会误开右侧预览面板。
- 若渲染后表格空白，多半是 `widget_code` 没完整传过去（被截断），重新完整粘贴即可。表格是**静态 HTML 列表**，不依赖 JS 生成内容，即使脚本不执行也能显示。

### 第 3 步：用户勾选即自动回传，收到后**立即**定向执行（**严格走这一条命令，不要二选一、不要二次确认**）
用户**勾选复选框**时，表格会立即通过 `sendPrompt` 把当前勾选集合回传为 `[恢复选择] <逗号分隔 sids>`（无需再点提交）。每次勾选/取消勾选都会回传**最新的完整 sid 列表**，以最后收到的一条为准。你收到 `[恢复选择]` 后**不要询问、不要二次确认**，解析出所有 sid，**立即只执行一条命令**（多个 sid 一次性传完）：

**Bash：**
```bash
cd "<技能目录>" && "<python>" wb_chat_recovery.py recover --apply --sid <sid1> [--sid <sid2> ...]
```

**PowerShell：**
```powershell
Push-Location "<技能目录>"; & "<python>" wb_chat_recovery.py recover --apply --sid <sid1> --sid <sid2>; Pop-Location
```

⚠️ **PowerShell 里多个 sid 必须逐个平铺成 `--sid a --sid b`，不能写成 `[--sid x ...]`。**

脚本会按每个 sid 的当前情况自动处理：
- **已删除** → 取消 `deleted_at`，侧边栏重新显示
- **账号不匹配** → 改为当前登录账号的 user_id
- **未注册** → 登记到当前账号

写库前脚本会自动备份 `workbuddy.db`，输出备份文件名告诉用户。**不要走"软删除未勾选"路径**——表格里只剩需要恢复的对话，没勾选就是不恢复，无需任何额外操作。

### 第 4 步：收尾
告知结果 + 备份文件名，提示用户重启/刷新 WorkBuddy 查看。

## 聊天框表格（定版要点）
- 用 `show_widget` 渲染 `wb_chat_selection_widget.generate()` 的 HTML。
- 定版结构：按项目(工作区)归组；每项目一条可折叠分组条（▶/▼ + 项目级复选框 + 项目名 + N 段）；子行 = `复选框+标题+消息数`；**默认展开**、按工作区字典序；顶部「全选/清空/全部展开/全部收起/已选 X/Y」。
- 勾选即回传：每次勾选/取消勾选都 `sendPrompt('[恢复选择] '+sids)` 把当前勾选集合发给 AI（**无提交按钮**）。
- 复制兜底：提示区显示 `[恢复选择] <sids>` + 「复制」按钮（`navigator.clipboard.writeText` 失败时自动降级 `document.execCommand('copy')`），供 `sendPrompt` 失效时手动粘贴。
- 样式：主题自适应（颜色用 CSS 变量 + fallback）、圆角、hover/按压反馈、白底圆角展示框、无阴影（已在生成器内固化）。

## 安全约束（不可省略）
- 写库前自动备份 `workbuddy.db`（`recover --apply` 和 `execute_recover_plan` 都会先备份）。
  ⚠️ 备份用的是 `shutil.copy`，**非 WAL 安全**：WorkBuddy 运行中复制主库文件，可能拿到
  不含最新 WAL 数据的陈旧快照。所以**写入前先关闭 WorkBuddy 不是建议，是必需步骤**。
- **sids 语义**：不传 = 处理全部「账号不匹配/已删除」；空 = 什么都不做；非空 = 只处理指定。用户没勾选时绝不写库。
- 默认只处理"账号不匹配/已删除"；未注册旧 jsonl 除非用户点名才登记（避免灌满侧边栏）。
- 提醒用户：真正写入前先关闭 WorkBuddy（运行中的 WB 会并发改写 sessions 表，WAL 视图可能瞬时不一致）。

## 手动兜底（万一脚本不可用）
- 查注册：`SELECT id,user_id,deleted_at,title FROM sessions WHERE id='<sid>'`（sid=文件名去 .jsonl）。
- 改账号：`UPDATE sessions SET user_id='<当前uid>' WHERE id='<sid>'`。
- 撤销：把最近的 `workbuddy.db.bak_*` 复制回 `workbuddy.db`。

## 局限（要告诉用户）
- 一个 session 行只有一个 user_id。记录"拉到"账号 A 后就不再属于账号 B，
  切回 B 会再次"账号不匹配"，需再跑一次恢复。
- ⚠️ **云端会话的归档可能不在本地**。WorkBuddy 的 `setArchived` 有两套实现：
  - **本地 provider** → `patchConversation(id, {status:'archived'})`，改的是本地 SQLite，**本脚本能处理**；
  - **云端 provider** → `POST /v2/as/conversations/{id}/archive`，状态在服务端，**本地脚本够不着**。

  如果某段对话归档后本脚本扫不到（`status` 也不是 `archived`），先确认它是否走云端通道。
  验证方法：归档一段测试对话，前后各跑一次 `scan`，看 `status` 列有没有变成 `archived`。
