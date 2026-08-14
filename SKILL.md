---
name: wb-chat-recovery
description: 恢复/找回 WorkBuddy 本地聊天记录。当用户切换账号后侧边栏对话消失、聊天记录丢失/不见了/找不回、或想把磁盘上未显示的旧对话拉回当前账号时使用。触发词：恢复聊天记录、聊天记录丢了、找回对话、找回聊天记录、切账号记录没了、会话不见了。核心原理：让 sessions 表的 sid 注册 + user_id 对齐当前登录账号。本技能自带恢复脚本，AI 直接用 Bash 跑脚本即可，无需 MCP、无需 GUI、无需任何安装。
---

# WorkBuddy 聊天记录恢复（纯技能 · 零安装 · 对话内使用）

> 本技能目录自带全部脚本，AI 触发后用 Bash 直接跑，**不依赖 MCP 连接器、不依赖浏览器 GUI、不依赖任何双击安装**。

## 何时使用
用户说"聊天记录没了/消失了/找不回""切账号后对话不见了""恢复/找回聊天记录""把记录拉回来"等。

## 原理（实测）
- 对话原文在 `~/.workbuddy/projects/<项目>/<sid>.jsonl`（数据一直在磁盘上，不丢）。
- 侧边栏是否显示只取决于 `workbuddy.db` 的 `sessions` 表：① sid 是否注册 ② `user_id` 是否等于当前登录账号。
- 所谓"丢失"几乎都是 user_id 对不上（切账号）或没注册/被删。

## 脚本位置（就在本技能目录，与 SKILL.md 同目录）
- `wb_chat_recovery.py` —— 恢复核心：`scan_structured(target)` 扫描、`build_recover_plan(...)` 建计划、`execute_recover_plan(...)` 执行（自动备份）；也有 CLI：`accounts / scan / recover`。
- `wb_chat_selection_widget.py` —— 表格生成器：`generate()` 返回可勾选表格 HTML。
- 本技能目录 = 本 SKILL.md 所在目录（装好后通常是 `~/.workbuddy/skills/wb-chat-recovery/`）。执行时 `cd` 到该目录即可（脚本用相对同目录 import，无绝对路径硬编码，适配任意用户名/安装位置）。

## 执行方式（AI 用 Bash + Python，全程不出 WorkBuddy）
用受管 Python 跑（环境里通常已提供，如 `~/.workbuddy/binaries/python/versions/*/python.exe`；找不到就退回 `python` 命令）。`<技能目录>` 请用本 SKILL.md 的真实所在目录替换。

### 第 1 步：扫描（只读）
```bash
cd "<技能目录>" && "<python>" wb_chat_recovery.py scan
```
或拿结构化数据：
```bash
cd "<技能目录>" && "<python>" -c "import wb_chat_recovery as c; import json; print(json.dumps(c.scan_structured(c.detect_target_user()), ensure_ascii=False))"
```

### 第 2 步：在聊天框渲染可勾选表格
```bash
cd "<技能目录>" && "<python>" -c "import wb_chat_selection_widget as w; print(w.generate())"
```
⚠️ **渲染表格的正确姿势（务必遵守，踩过两个坑）**：
- ❌ **绝对不要用 Read 工具读任何 .html 文件**——Read HTML 会触发 WorkBuddy 右侧弹出预览面板（视觉上像"打开了浏览器"），用户很反感。
- ✅ 让 `print(w.generate())` 把 HTML 直接打印到 **stdout**，AI 从 stdout 拿到完整 HTML 后，**完整地**作为 `widget_code` 参数传给 `show_widget` 内联渲染。
- ⚠️ `widget_code` 必须**完整**——尤其 `function render(){...}` 函数体一字不落，否则 JS 报 `render is not defined`、表格空白。粘贴前先用下面关键字校验完整性，全部存在才算 OK：
  `function render(` / `function upd(` / `function syncGC(` / `sendPrompt(` / `render()` / `const D=[` / `const ORDER=`
- ✅ **全程不写临时文件、不 Read HTML**，就不会触发右侧预览面板。

### 第 3 步：收到用户勾选后定向执行
用户点「提交保留」会经 `sendPrompt` 回传形如 `[保留选择] ... <逗号分隔 sids>` 的消息。解析出 sids 后：
- 恢复指定段：`"<python>" wb_chat_recovery.py recover --apply --sid <sid1> --sid <sid2> ...`
- 或"保留勾选的、隐藏其余"：对**未勾选**的段执行软删除 `UPDATE sessions SET deleted_at=<now_ms> WHERE id IN (...)`（可逆）。

### 第 4 步：收尾
告知结果 + 备份文件名，提示用户重启/刷新 WorkBuddy 查看。

## 聊天框表格（定版要点）
- 用 `show_widget` 渲染 `wb_chat_selection_widget.generate()` 的 HTML。
- 定版结构：按项目(工作区)归组；每项目一条可折叠分组条（▶/▼ + 项目级复选框 + 项目名 + N 段）；子行 = `复选框+标题+消息数`；**默认展开**、按工作区字典序；顶部「全选/清空/全部展开/全部收起/已选 X/Y/提交保留 ↗」。
- 提交回传：`sendPrompt('[保留选择] 请保留以下 sid，其余软删除隐藏：\n'+sids)`。
- 样式：深墨主按钮 `#1f2329`、圆角、hover/按压反馈、白底圆角展示框（已在生成器内固化）。

## 安全约束（不可省略）
- 写库前自动备份 `workbuddy.db`（`recover --apply` 和 `execute_recover_plan` 都会先备份）。
- **sids 语义**：不传 = 处理全部「账号不匹配/已删除」；空 = 什么都不做；非空 = 只处理指定。用户没勾选时绝不写库。
- 默认只处理"账号不匹配/已删除"；未注册旧 jsonl 除非用户点名才登记（避免灌满侧边栏）。
- 提醒用户：真正写入前先关闭 WorkBuddy（运行中的 WB 会并发改写 sessions 表，WAL 视图可能瞬时不一致）。

## 手动兜底（万一脚本不可用）
- 查注册：`SELECT id,user_id,deleted_at,title FROM sessions WHERE id='<sid>'`（sid=文件名去 .jsonl）。
- 改账号：`UPDATE sessions SET user_id='<当前uid>' WHERE id='<sid>'`。
- 撤销：把最近的 `workbuddy.db.bak_*` 复制回 `workbuddy.db`。

## 局限（要告诉用户）
一个 session 行只有一个 user_id。记录"拉到"账号 A 后就不再属于账号 B，切回 B 会再次"账号不匹配"，需再跑一次恢复。
