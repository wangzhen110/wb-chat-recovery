# WorkBuddy 聊天记录恢复工具

> 切账号后聊天记录"消失"了？装这个，在对话里说一句「恢复聊天记录」就能找回来。

---

## 一、安装（3 步，约 1 分钟）

**第 1 步：打开技能目录**
- Windows：文件资源管理器地址栏输入 `%USERPROFILE%\.workbuddy\skills` 回车
- macOS / Linux：`~/.workbuddy/skills`

**第 2 步：把整个文件夹复制进去，并确保文件夹名是 `wb-chat-recovery`**
（如果拿到手文件夹名不是 `wb-chat-recovery`，先改名为 `wb-chat-recovery` 再复制）
放好后路径应该是这样的：
```
.workbuddy\skills\wb-chat-recovery\SKILL.md
.workbuddy\skills\wb-chat-recovery\wb_chat_recovery.py
.workbuddy\skills\wb-chat-recovery\wb_chat_selection_widget.py
```

**第 3 步：重启 WorkBuddy**（或新开一个对话）

---

## 二、使用（在对话里说一句话）

直接对 AI 说下面任意一句即可：

- 「恢复聊天记录」
- 「聊天记录丢了」
- 「找回对话」
- 「切账号记录没了」

AI 会自动扫描你电脑里的聊天记录，弹出一张**可勾选的表格**——勾选后，复制提示区那一行 `[恢复选择] ...` 发给 AI，并写明要「恢复」还是「彻底删除」。AI 会先备份再执行，完成后按提示重启 WorkBuddy 即可看到恢复的对话。

> ⚠️ 勾选只是在本地累积，**不会自动发送**。必须你自己复制清单、自己下指令，AI 才会动手。

---

## 三、触发词（说任意一个都行）

恢复聊天记录、聊天记录丢了、找回对话、找回聊天记录、切账号记录没了、会话不见了

---

## 四、常见问题

**Q：说了触发词没反应？**
先确认 `wb-chat-recovery` 文件夹确实放进了 `.workbuddy\skills\`（不是套了一层子目录）；然后重启 WorkBuddy 再试。

**Q：恢复了但侧边栏没变化？**
重启 / 刷新 WorkBuddy，侧边栏就会刷新出来。

**Q：会不会误删我的记录？**
不会。每次操作前都会自动备份数据库；隐藏操作是可逆的"软删除"，原始记录始终保留在磁盘上，随时能还原。

**Q：想换成我自己的触发词？**
打开 `SKILL.md` 文件，把最上面 `description:` 那行里的「触发词：…」改成你想要的词即可。

---

## 五、它是怎么工作的（原理，可不看）

你的聊天记录原文一直存在本地 `~/.workbuddy/projects/` 里，从没丢过。侧边栏"看不到"只是因为数据库里记录的归属账号对不上当前登录账号。本工具就是把记录重新对齐到当前账号。
