#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WorkBuddy 聊天记录恢复工具
================================
原理（已实测验证）：
  WorkBuddy 的聊天记录原文以 .jsonl 文件形式保存在
  ~/.workbuddy/projects/<项目文件夹>/<session_id>.jsonl
  而「侧边栏是否显示某段对话」只取决于 workbuddy.db 的 sessions 表里的两件事：
    1) 该 session_id 是否已在 sessions 表中注册；
    2) 该行的 user_id 是否等于「当前登录账号」的 user_id。
  只要 sid 已注册 且 user_id == 当前账号，对话就会显示；否则就“消失”。
  切账号后旧对话不显示，本质是 user_id 对不上了（数据一直都在磁盘上）。

本工具做什么：
  - 扫描磁盘上所有 .jsonl 聊天记录；
  - 与 sessions 表交叉比对，标注每段的「注册状态 / 所属账号 / 是否空壳 / 是否已删除 / 是否已归档」；
  - 安全地把丢失的对话「拉回来」：未注册的就登记、账号不对的就改 user_id、
    被删的取消删除、被归档的取消归档；
  - 任何写操作前都会自动备份 workbuddy.db，可随时用备份回滚。

四种「看不见」的原因（互不相同，可以叠加）：
  1) 未注册     —— jsonl 在磁盘上，但 sessions 表里没有这一行；
  2) 账号不匹配 —— user_id 不等于当前登录账号（切账号后最常见）；
  3) 已删除     —— deleted_at 不为 NULL（软删除，正文仍在磁盘）；
  4) 已归档     —— status == 'archived'。
     ⚠️ 「归档」和「删除」是**两条独立路径**：归档只改 status，不动 deleted_at。

  一条会话可能同时中多条（例如「已归档 + 账号不匹配」），本工具会把需要的动作
  收集成列表逐条执行，不会只挑一个做。

用法：
  python wb_chat_recovery.py scan                 # 扫描并列出全部记录（只读）
  python wb_chat_recovery.py accounts             # 列出所有账号(user_id)及会话数
  python wb_chat_recovery.py recover --dry-run    # 预览将要恢复的（不改动）
  python wb_chat_recovery.py recover --apply      # 真正执行恢复（先自动备份）
  python wb_chat_recovery.py recover --apply --target <user_id>  # 恢复到指定账号
  python wb_chat_recovery.py recover --apply --sid <sid1> --sid <sid2>  # 只恢复指定段
  python wb_chat_recovery.py recover --apply --include-unregistered  # 连同未注册旧对话也登记
  python wb_chat_recovery.py recover --apply --include-empty          # 连同空壳也恢复

  python wb_chat_recovery.py purge --sid <sid>                       # 预览彻底删除（不改动）
  python wb_chat_recovery.py purge --apply --sid <sid>               # 真正彻底删除（不可逆！先备份）
  python wb_chat_recovery.py purge --apply --sid <a> --sid <b> --include-logs  # 多段 + 连日志一起删

注意：
  - 默认恢复目标是「当前账号」= sessions 里 updated_at 最新且未删除的那段会话的 user_id；
    切到别的账号后，重新跑一次 recover 即可把记录拉到新账号下。
  - ⚠️ 默认只处理「已注册但被隐藏」的记录：账号不匹配 / 已删除 / 已归档。
    磁盘上「未注册」的旧 .jsonl 默认【不动】，避免把一堆旧对话全灌进侧边栏
    （之前踩过的坑）。只有显式加 --include-unregistered 或指定 --sid 才会登记它们。
  - 空壳（<=2 条消息、首条只是系统工作区信息）默认跳过，加 --include-empty 才恢复。
"""

import os
import sys
import re
import json
import glob
import shutil
import sqlite3
import datetime
import argparse
import uuid

# Windows 下强制 stdout/stderr 用 UTF-8，避免中文标题/状态打印乱码（影响 AI 从 stdout 解析）
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

# ---------- 路径 ----------
HOME = os.path.expanduser("~")
# 支持 WB_HOME 环境变量覆盖（适应非默认安装位置 / 多账号隔离）
WORKBUDDY = os.environ.get("WB_HOME") or os.path.join(HOME, ".workbuddy")
PROJECTS = os.path.join(WORKBUDDY, "projects")
DB = os.path.join(WORKBUDDY, "workbuddy.db")

# sid 安全白名单：只允许字母 / 数字 / 下划线 / 连字符。
# 实测：sid 含 ../ 时，os.path.join + normpath 会拼出工作目录外的路径，purge 的 rmtree 会误删。
_SID_SAFE_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_sid(sid):
    """校验 sid；非法直接抛错，绝不静默跳过（避免误删）。"""
    if not isinstance(sid, str) or not _SID_SAFE_RE.fullmatch(sid):
        raise ValueError("非法 sid（只允许字母/数字/下划线/连字符）: {!r}".format(sid))
    return sid


def assert_within(base, p):
    """纵深防御：确认 p 位于 base 目录内（含 base 本身），否则抛错。"""
    base_r = os.path.realpath(base)
    p_r = os.path.realpath(p)
    if p_r != base_r and not p_r.startswith(base_r + os.sep):
        raise ValueError("路径越界，拒绝操作: {}".format(p))
    return p


def _remove_dir_tree(dp):
    """自底向上逐项删除目录树。不用 shutil.rmtree —— 静默吞错会掩盖残留。"""
    for root, dirs, files in os.walk(dp, topdown=False):
        for f in files:
            os.remove(os.path.join(root, f))
        for d in dirs:
            os.rmdir(os.path.join(root, d))
    os.rmdir(dp)


def now_ts():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


# ---------- 扫描磁盘上的 jsonl ----------
def find_jsonls():
    """返回 [(sid, folder_name, filepath), ...]"""
    result = []
    if not os.path.isdir(PROJECTS):
        return result
    for folder in sorted(os.listdir(PROJECTS)):
        d = os.path.join(PROJECTS, folder)
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.endswith(".jsonl"):
                result.append((f[:-6], folder, os.path.join(d, f)))
    return result


def _extract_user_text(o):
    """从一条消息里提取用户文本，兼容多种结构（content 为 parts 列表 / 直接字符串 / 顶层 text 字段）。"""
    c = o.get("content")
    if isinstance(c, list):
        for p in c:
            if isinstance(p, dict) and p.get("type") == "input_text":
                return p.get("text", "")
    if isinstance(c, str):
        return c
    if isinstance(o.get("text"), str):
        return o["text"]
    return None


def _clean_title(t):
    """统一清洗标题：取首行，限长 60 字符，去空白。处理来自 DB 或 jsonl 的多行/超长标题。"""
    if not t:
        return None
    s = str(t).strip().splitlines()[0][:60].strip()
    return s or None


# 系统注入的工作区信息：整段被这些标签包裹，或整段都是已知 key: value 行。
_SYS_TAG_RE = re.compile(
    r"^<(system-reminder|user_info|identity_context|project_context|"
    r"environment_context|user-context|additional-data)\b[^>]*>[\s\S]*</\1>\s*$",
    re.I,
)
_SYS_KV_KEYS = (
    "OS Version", "Shell", "IDE Theme", "Workspace Folder", "Note",
    "Current Time", "当前时间", "Primary workspace", "Other accessible",
)


def _is_system_injection(text):
    """整段文本是否只是系统注入的工作区信息（而非用户真实提问）。"""
    if not text:
        return False
    s = text.strip()
    if _SYS_TAG_RE.match(s):
        return True
    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    if lines and all(
        any(ln.startswith(k + ":") or ln.startswith(k + "：") for k in _SYS_KV_KEYS)
        for ln in lines
    ):
        return True
    return False


def parse_jsonl(fp):
    """从 jsonl 提取元数据。返回 dict。"""
    cwd = None
    title = None
    first_ts = None
    last_ts = None
    n_msg = 0
    first_user_text = None
    try:
        with open(fp, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = o.get("type")
                ts = o.get("timestamp")
                if ts:
                    if first_ts is None:
                        first_ts = ts
                    last_ts = ts
                if not cwd and o.get("cwd"):
                    cwd = o["cwd"]
                if t == "ai-title" and not title:
                    raw_title = (o.get("aiTitle") or "").strip()
                    if raw_title:
                        title = raw_title.splitlines()[0][:60].strip()
                elif t == "message":
                    n_msg += 1
                    if not first_user_text and o.get("role") == "user":
                        first_user_text = _extract_user_text(o)
    except Exception:
        pass

    # 判断是否为空壳：消息极少、无 ai-title，且首条用户消息【整段】只是系统注入。
    # ⚠️ 不能只看首行前缀 —— 贴 HTML/SVG/OS Version 的正常对话会被误判成空壳、从表格里消失。
    is_empty = False
    if n_msg <= 2 and title is None and first_user_text is not None:
        if _is_system_injection(first_user_text):
            is_empty = True

    # 取标题：优先 ai-title，否则首条用户消息第一行（去掉系统块）
    if not title and first_user_text:
        for ln in first_user_text.splitlines():
            s = ln.strip()
            if s.startswith("<") or not s:
                continue
            title = _clean_title(s)
            break

    return {
        "cwd": cwd,
        "title": title,
        "created_at": first_ts or 0,
        "updated_at": last_ts or (first_ts or 0),
        "msg_count": n_msg,
        "is_empty": is_empty,
    }


# ---------- 读取 sessions 表 ----------
def load_sessions():
    """返回 {sid: row_dict}"""
    if not os.path.exists(DB):
        return {}
    c = sqlite3.connect(DB)
    cols = [r[1] for r in c.execute("PRAGMA table_info(sessions)")]
    rows = c.execute(f"SELECT {','.join(cols)} FROM sessions").fetchall()
    c.close()
    out = {}
    for r in rows:
        d = dict(zip(cols, r))
        out[d["id"]] = d
    return out


def load_spaces():
    """返回 {space_id: row_dict}（spaces 表 = 侧边栏的「项目」）"""
    if not os.path.exists(DB):
        return {}
    c = sqlite3.connect(DB)
    try:
        cols = [r[1] for r in c.execute("PRAGMA table_info(spaces)")]
        if not cols:
            return {}
        rows = c.execute(f"SELECT {','.join(cols)} FROM spaces").fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        c.close()
    out = {}
    for r in rows:
        d = dict(zip(cols, r))
        out[d["id"]] = d
    return out


def space_problem(existing, target_user, spaces=None):
    """检查会话的「项目归属」：sessions.space_id → spaces.user_id。

    2026-12-07 实测：只改 sessions.user_id 不改 space，会出现
    「对话可见，但不在当前账号的项目下」。这种错位四字段全正常，
    scan 报「正常」却位置不对，所以单独判定。

    返回 (kind, detail) 或 None：
      no-space       space_id 缺失 / -1（旧会话没项目）
      dangling       space_id 指向的 spaces 行不存在
      owner-mismatch 项目属于别的账号
    """
    if not existing or not target_user:
        return None
    if spaces is None:
        spaces = load_spaces()
    sid_sp = existing.get("space_id")
    if sid_sp is None or str(sid_sp) in ("", "-1"):
        return ("no-space", "无项目(space_id={})".format(sid_sp))
    sp = spaces.get(sid_sp)
    if sp is None:
        return ("dangling", "项目行缺失({})".format(sid_sp))
    if sp.get("user_id") != target_user:
        return ("owner-mismatch", "项目属于别的账号({})".format(sp.get("name") or sid_sp))
    return None


def _norm_path(p):
    """Windows 路径归一：分隔符统一 + 去尾斜杠 + 小写。用于跨账号比对同一项目。"""
    if not p:
        return ""
    return str(p).replace("/", "\\").rstrip("\\").lower()


def _ensure_space_for(c, target_user, old_space_id, cwd=None):
    """把会话的「项目」落到目标账号名下，返回可用的 space_id。

    背景（2026-12-07 实测）：只改 sessions.user_id 是不够的。侧边栏按
    sessions.space_id → spaces 分组，而 spaces 也有 user_id。旧账号的项目行
    不会因为会话改账号就跟着过来，于是对话「恢复了但挂不到项目下」。
    做法：① 目标账号已有同路径项目 → 复用（路径要归一化，E:/x 与 E:////x 是同一个）；
         ② 有旧项目行 → 克隆一份到目标账号；③ 连项目都没有（space_id = -1/NULL）
          → 用会话 cwd 新建一个项目，至少让它有个落点。
    """
    cols = [r[1] for r in c.execute("PRAGMA table_info(spaces)")]
    if not cols:
        return None

    old = None
    if old_space_id and str(old_space_id) not in ("", "-1"):
        row = c.execute(
            "SELECT {} FROM spaces WHERE id=?".format(",".join(cols)), (old_space_id,)
        ).fetchone()
        if row:
            old = dict(zip(cols, row))

    cands = []
    if old:
        for k in ("create_folder_path", "primary_folder_path"):
            v = old.get(k)
            if v and v not in cands:
                cands.append(v)
    if cwd and cwd not in cands:
        cands.append(cwd)

    # ① 目标账号已有同一路径的项目 → 复用，不重复建
    mine = [
        dict(zip(cols, r))
        for r in c.execute(
            "SELECT {} FROM spaces WHERE user_id=? AND deleted_at=-1".format(
                ",".join(cols)
            ),
            (target_user,),
        ).fetchall()
    ]
    for p in cands:
        np = _norm_path(p)
        if not np:
            continue
        for sp in mine:
            if _norm_path(sp.get("create_folder_path")) == np or _norm_path(
                sp.get("primary_folder_path")
            ) == np:
                return sp["id"]

    # ②/③ 克隆旧项目；没有旧项目就用 cwd 新建
    if not old and not cwd:
        return None
    ts = now_ts()
    row = {k: (old or {}).get(k) for k in cols}
    row["id"] = str(uuid.uuid4())
    row["user_id"] = target_user
    row["created_at"] = ts
    row["updated_at"] = ts
    row["last_activity_at"] = (old or {}).get("last_activity_at") or ts
    row["deleted_at"] = -1          # -1 = 未删除（实测该表约定）
    row["status"] = "active"
    if not row.get("create_folder_path"):
        row["create_folder_path"] = cwd or ""
    if "primary_folder_path" in row and not old:
        row["primary_folder_path"] = None
    if not row.get("device_id"):
        d = c.execute(
            "SELECT device_id FROM spaces WHERE user_id=? LIMIT 1", (target_user,)
        ).fetchone()
        row["device_id"] = d[0] if d else ""
    if not row.get("name"):
        p = (cwd or row.get("create_folder_path") or "").replace("\\", "/").rstrip("/")
        row["name"] = p.rsplit("/", 1)[-1] or "项目"

    # NOT NULL 列必须给值（实测 pinned 是 NOT NULL 且无默认值，直接插入会报错）。
    # 没有旧项目可抄时（space_id = -1/NULL 的旧对话），按表约定补齐。
    info = {r[1]: (r[2], r[3], r[4]) for r in c.execute("PRAGMA table_info(spaces)")}
    DEFAULTS = {
        "pinned": 0, "deleted_at": -1, "status": "active", "transport": "local",
        "source_kind": "seed", "device_id": "", "user_id": target_user,
        "created_at": ts, "updated_at": ts, "name": "项目",
    }
    for k in cols:
        if row.get(k) is not None:
            continue
        typ, notnull, _dflt = info.get(k, ("TEXT", 0, None))
        if not notnull:
            continue
        if k in DEFAULTS:
            row[k] = DEFAULTS[k]
        else:
            row[k] = 0 if str(typ).upper().startswith("INT") else ""

    keys = [k for k in cols if row.get(k) is not None]
    c.execute(
        "INSERT INTO spaces ({}) VALUES ({})".format(
            ",".join(keys), ",".join("?" for _ in keys)
        ),
        [row[k] for k in keys],
    )
    return row["id"]


def is_archived(row):
    """判断一行 session 是否处于「已归档」状态。

    WorkBuddy 的归档机制（由 app.asar 源码实测确认）：
      - 归档     = patchConversation(id, {status: 'archived'})
      - 取消归档 = updateSessionStatus(id, 'completed')
      - 判定     = archivedAt != null 或 status.toLowerCase() === 'archived'
      - 官方 unarchiveSession(sessionId, restoreStatus = 'completed')，
        默认恢复成 'completed'；判定按 toLowerCase() 比较，大小写不敏感。

    ⚠️ 归档 ≠ 删除：归档只改 status，deleted_at 保持 NULL，两者可同时存在。
    archivedAt 是官方判定用到的另一种表达；本地 schema 目前没有这一列，
    这里做兼容处理，将来加了也能直接识别。
    """
    if not row:
        return False
    if row.get("archived_at") is not None or row.get("archivedAt") is not None:
        return True
    st = row.get("status")
    return isinstance(st, str) and st.strip().lower() == "archived"


def list_accounts():
    """返回 {user_id: count}（仅未删除）"""
    c = sqlite3.connect(DB)
    res = c.execute(
        "SELECT user_id, COUNT(*) FROM sessions WHERE deleted_at IS NULL "
        "GROUP BY user_id ORDER BY COUNT(*) DESC"
    ).fetchall()
    c.close()
    return {uid: cnt for uid, cnt in res}


def detect_target_user():
    """默认目标账号 = updated_at 最新且未删除会话的 user_id"""
    c = sqlite3.connect(DB)
    r = c.execute(
        "SELECT user_id FROM sessions WHERE deleted_at IS NULL "
        "ORDER BY updated_at DESC LIMIT 1"
    ).fetchone()
    c.close()
    return r[0] if r else None


# ---------- 备份 ----------
def backup_db():
    """备份主库，返回备份文件路径。失败抛错 —— 绝不允许无备份写库。"""
    ts = now_ts()
    bak = os.path.join(WORKBUDDY, f"workbuddy.db.bak_recovery_{ts}")
    if not _sqlite_backup(DB, bak, strict=True):
        raise RuntimeError("数据库备份失败，已中止（未做任何改动）")
    return bak


def _sqlite_backup(src_path, dst_path, strict=False):
    """用 SQLite backup API 做一致性备份（含 WAL 内容）。

    strict=True（写库前备份专用）：失败即返回 False，绝不退回 shutil.copy ——
    WAL 模式下直接复制主文件会拿到陈旧快照，等回滚时才发现缺数据。
    """
    try:
        src = sqlite3.connect(src_path)
        dst = sqlite3.connect(dst_path)
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
            src.close()
        return True
    except Exception:
        if strict:
            return False
        try:
            shutil.copy(src_path, dst_path)
            for ext in ("-wal", "-shm"):
                if os.path.isfile(src_path + ext):
                    shutil.copy(src_path + ext, dst_path + ext)
            return True
        except Exception:
            return False


# ---------- 写操作 ----------
def required_insert_cols(c):
    """计算 INSERT 时必须提供的列（notnull 且无默认值，且非 id）。"""
    info = c.execute("PRAGMA table_info(sessions)").fetchall()
    req = []
    for col in info:
        name, notnull, dflt = col[1], col[3], col[4]
        if name == "id":
            continue
        if notnull == 1 and dflt is None:
            req.append(name)
    return req


def recover(sids, target_user, include_empty=False, include_unregistered=False, apply=False):
    """CLI 入口：构建计划并打印；apply=True 时执行。"""
    plan = build_recover_plan(sids, target_user, include_empty, include_unregistered)
    if not plan:
        print("✅ 没有需要恢复的对话（都已正常注册且账号匹配）。")
        return

    print("\n目标账号 user_id: {}".format(target_user))
    print("待处理对话: {} 段\n".format(len(plan)))
    print("{:<22}{:<8}{:<40}{}".format("动作", "消息数", "标题", "说明"))
    print("-" * 112)
    for it in plan:
        print(
            "{:<22}{:<8}{:<40}{}".format(
                it["action"], it["msg_count"], (it["title"] or "")[:38], it["detail"]
            )
        )

    if not apply:
        print("\n⚠️ 当前为预览模式（--dry-run），未做任何改动。")
        print("   确认无误后加 --apply 真正执行（会自动备份 workbuddy.db）。")
        return

    summary = execute_recover_plan(plan, target_user)
    if not summary["backup"]:
        print("❌ 备份失败，已中止，未做任何改动：{}".format("；".join(summary["errors"])))
        return
    print("\n📦 已备份数据库 -> {}".format(os.path.basename(summary["backup"])))
    print(
        "✅ 已处理 {} 段对话（失败 {} 段）。重启/刷新 WorkBuddy 即可看到。".format(
            summary["applied_count"], len(summary["errors"])
        )
    )
    for e in summary["errors"]:
        print("  ⚠️ {}".format(e))


def build_recover_plan(sids, target_user, include_empty=False, include_unregistered=False):
    """扫描磁盘并生成恢复计划（结构化列表）。不改动任何数据。

    返回每项: {sid, fp, actions, action, detail, title, msg_count, cwd, created_at, updated_at}
    actions 是动作列表，元素 ∈ {REGISTER, UNDELETE, UNARCHIVE, FIX_USERID}；
    action 是它的 "/" 连接形式（保留给旧调用方和 CLI 展示用）。
    """
    sessions = load_sessions()
    spaces = load_spaces()
    jsonls = find_jsonls()
    # 区分三种情况：None=未指定(处理全部)；空集合=明确选了空(什么都不做)；非空=只处理指定。
    sids_set = set(sids) if sids is not None else None
    plan = []
    for sid, folder, fp in jsonls:
        meta = parse_jsonl(fp)
        if meta["is_empty"] and not include_empty:
            continue
        existing = sessions.get(sid)
        actions = []
        details = []
        if existing is None:
            # 未注册：默认不动（避免把一堆旧对话全灌进侧边栏）。
            # 仅在显式 --include-unregistered 或指定 --sid 时才登记。
            if include_unregistered or (sids_set is not None and sid in sids_set):
                actions.append("REGISTER")
                details.append("未注册 -> 登记到目标账号")
        else:
            # 一条会话可能同时中多条（如「已归档 + 账号不匹配」），收集成列表逐条执行，
            # 不能像以前那样只挑第一条 —— 否则修了 user_id 却还留着 archived，照样看不见。
            if existing.get("deleted_at") is not None:
                actions.append("UNDELETE")
                details.append("已删除 -> 取消删除")
            if is_archived(existing):
                actions.append("UNARCHIVE")
                details.append("已归档 -> 取消归档")
            if target_user and existing.get("user_id") != target_user:
                actions.append("FIX_USERID")
                details.append(
                    "账号不匹配({}) -> 改为目标账号".format(existing.get("user_id"))
                )
            # 项目归属：spaces 也有 user_id。只改会话账号，对话会挂不到任何项目下
            # （侧边栏按 space 分组），表现为「恢复了但不在项目里」。
            if target_user:
                sp = spaces.get(existing.get("space_id"))
                if sp is None or sp.get("user_id") != target_user:
                    actions.append("REMAP_SPACE")
                    details.append(
                        "所属项目不属于目标账号({}) -> 挂到目标账号的同路径项目".format(
                            (sp or {}).get("name") or "无项目"
                        )
                    )
        if not actions:
            continue  # 正常，无需操作
        if sids_set is not None and sid not in sids_set:
            continue
        plan.append(
            {
                "sid": sid,
                "fp": fp,
                "actions": actions,
                "action": "/".join(actions),
                "detail": "；".join(details),
                "title": meta["title"],
                "msg_count": meta["msg_count"],
                "cwd": meta["cwd"],
                "space_id": existing.get("space_id") if existing else None,
                "created_at": meta["created_at"],
                "updated_at": meta["updated_at"],
            }
        )
    return plan


def execute_recover_plan(plan, target_user):
    """按计划写入数据库（先备份），返回结构化结果。"""
    summary = {"backup": None, "applied": [], "errors": [], "applied_count": 0}
    if not plan:
        return summary
    try:
        summary["backup"] = backup_db()
    except Exception as e:
        summary["errors"].append("备份失败，已中止写操作: {}".format(e))
        return summary
    c = sqlite3.connect(DB)
    req_cols = required_insert_cols(c)
    for it in plan:
        sid = it["sid"]
        try:
            for action in it["actions"]:
                if action == "REGISTER":
                    cols = ["id", "cwd", "status", "created_at", "updated_at", "user_id"]
                    for rc in req_cols:
                        if rc not in cols:
                            cols.append(rc)
                    vals = [
                        sid,
                        it["cwd"] or "",
                        "completed",
                        it["created_at"] or 0,
                        it["updated_at"] or it["created_at"] or 0,
                        target_user,
                    ]
                    for rc in req_cols:
                        if rc in ("cwd", "created_at", "updated_at", "user_id"):
                            continue
                        vals.append(0 if rc in ("is_playground", "use_sandbox_cli") else "")
                    placeholders = ",".join("?" for _ in cols)
                    c.execute(
                        "INSERT INTO sessions ({}) VALUES ({})".format(
                            ",".join(cols), placeholders
                        ),
                        vals,
                    )
                elif action == "UNDELETE":
                    c.execute(
                        "UPDATE sessions SET deleted_at=NULL WHERE id=?", (sid,)
                    )
                elif action == "UNARCHIVE":
                    # 取消归档 = 把 status 从 'archived' 改回 'completed'。
                    # 依据：官方 unarchiveSession(sessionId, restoreStatus='completed') 的默认值；
                    # 判定侧按 status.toLowerCase()=='archived' 比较，大小写不敏感。
                    c.execute(
                        "UPDATE sessions SET status='completed' WHERE id=?", (sid,)
                    )
                elif action == "FIX_USERID":
                    c.execute(
                        "UPDATE sessions SET user_id=? WHERE id=?", (target_user, sid)
                    )
                elif action == "REMAP_SPACE":
                    new_sp = _ensure_space_for(
                        c, target_user, it.get("space_id"), it.get("cwd")
                    )
                    if new_sp:
                        c.execute(
                            "UPDATE sessions SET space_id=? WHERE id=?", (new_sp, sid)
                        )
                    else:
                        summary["errors"].append(
                            "{}: 找不到可挂靠的项目，space 未改".format(sid)
                        )
            summary["applied"].append(sid)
        except Exception as e:
            summary["errors"].append("{}: {}".format(sid, e))
    c.commit()
    c.close()
    summary["applied_count"] = len(summary["applied"])
    return summary


# ---------- 彻底删除 ----------
PURGE_FILE_TEMPLATES = (
    "changes-index/{sid}.json",
    "file-tree-manifests/{sid}.json",
)
PURGE_DIR_TEMPLATES = (
    "changes-detail/{sid}",
    "file-history/{sid}",
    "workspace/sessions/{sid}",
)
# projects/<工作区>/ 下与 sid 同名的文件（后缀白名单）
PURGE_PROJECT_SUFFIXES = (".jsonl", ".meta.json", ".file-rollback.ndjson")


def find_purge_targets(sid, include_logs=False):
    """列出某个 session 在磁盘上的全部落点，返回 (files, dirs)。

    覆盖范围：
      projects/<工作区>/<sid>{.jsonl, .meta.json, .file-rollback.ndjson}
      changes-index/<sid>.json      changes-detail/<sid>/
      file-tree-manifests/<sid>.json  file-history/<sid>/
      workspace/sessions/<sid>/

    日志（logs/<日期>/sdk/conversations/<sid>.log）默认【不动】——
    它是排障用的、且不含对话正文；include_logs=True 才一并纳入。
    """
    validate_sid(sid)  # 拒绝 ../ 等路径逃逸，防止误删工作目录外的文件
    files, dirs = [], []

    if os.path.isdir(PROJECTS):
        for folder in sorted(os.listdir(PROJECTS)):
            d = os.path.join(PROJECTS, folder)
            if not os.path.isdir(d):
                continue
            for suffix in PURGE_PROJECT_SUFFIXES:
                fp = os.path.join(d, sid + suffix)
                if os.path.isfile(fp):
                    files.append(fp)

    for tpl in PURGE_FILE_TEMPLATES:
        fp = os.path.join(WORKBUDDY, *tpl.format(sid=sid).split("/"))
        if os.path.isfile(fp):
            files.append(fp)

    for tpl in PURGE_DIR_TEMPLATES:
        dp = os.path.join(WORKBUDDY, *tpl.format(sid=sid).split("/"))
        if os.path.isdir(dp):
            dirs.append(dp)

    if include_logs:
        lroot = os.path.join(WORKBUDDY, "logs")
        if os.path.isdir(lroot):
            for date in sorted(os.listdir(lroot)):
                fp = os.path.join(lroot, date, "sdk", "conversations", sid + ".log")
                if os.path.isfile(fp):
                    files.append(fp)

    return files, dirs


def build_purge_plan(sids, include_logs=False):
    """构建彻底删除计划（只扫不改）。sids 必须显式给出，不接受 None。"""
    sessions = load_sessions()
    plan = []
    for sid in sids:
        files, dirs = find_purge_targets(sid, include_logs=include_logs)
        row = sessions.get(sid) or {}
        meta = {}
        for fp in files:
            if fp.endswith(".jsonl"):
                meta = parse_jsonl(fp)
                break
        title = (
            _clean_title(row.get("custom_title"))
            or _clean_title(row.get("title"))
            or _clean_title(meta.get("title"))
            or "(未知标题)"
        )
        plan.append(
            {
                "sid": sid,
                "registered": sid in sessions,
                "title": title,
                "msg_count": meta.get("msg_count", 0),
                "files": files,
                "dirs": dirs,
            }
        )
    return plan


def execute_purge_plan(plan, include_logs=False):
    """执行彻底删除。⚠️ 不可逆。

    写库前会备份 workbuddy.db，也会备份 edge-sync 映射库
    （否则本地删了、云端那份可能被重新拉回来）。
    """
    summary = {"backup": None, "purged": [], "errors": [], "files": 0, "dirs": 0, "purged_count": 0}
    if not plan:
        return summary

    try:
        summary["backup"] = backup_db()
    except Exception as e:
        summary["errors"].append("备份失败，已中止删除: {}".format(e))
        return summary
    edge = os.path.join(WORKBUDDY, "edge-sync-mapping-v4.db")
    if os.path.isfile(edge):
        if not _sqlite_backup(edge, edge + ".bak_purge_" + now_ts(), strict=True):
            summary["errors"].append("备份 edge-sync 映射库失败，已中止删除")
            return summary

    con = sqlite3.connect(DB)
    for it in plan:
        sid = it["sid"]
        try:
            for fp in it["files"]:
                assert_within(WORKBUDDY, fp)  # 纵深防御，越界即抛错
                if os.path.isfile(fp):
                    os.remove(fp)
                    summary["files"] += 1
            for dp in it["dirs"]:
                assert_within(WORKBUDDY, dp)  # 纵深防御，越界即抛错
                if os.path.isdir(dp):
                    _remove_dir_tree(dp)  # 逐项删除，失败记入 summary.errors
                    summary["dirs"] += 1
            con.execute("DELETE FROM session_usage WHERE session_id=?", (sid,))
            con.execute("DELETE FROM sessions WHERE id=?", (sid,))
            summary["purged"].append(sid)
        except Exception as e:
            summary["errors"].append("{}: {}".format(sid, e))
    con.commit()
    con.close()

    if os.path.isfile(edge):
        try:
            c2 = sqlite3.connect(edge)
            for it in plan:
                c2.execute("DELETE FROM edge_sync_mapping WHERE session_id=?", (it["sid"],))
                c2.execute("DELETE FROM edge_sync_mapping WHERE conversation_id=?", (it["sid"],))
            c2.commit()
            c2.close()
        except Exception as e:
            summary["errors"].append("edge-sync-mapping: {}".format(e))

    summary["purged_count"] = len(summary["purged"])
    return summary


def purge(sids, include_logs=False, apply=False):
    """CLI 入口：彻底删除指定对话。"""
    for sid in sids:
        try:
            validate_sid(sid)
        except ValueError as e:
            print("❌ {}".format(e))
            return
    plan = build_purge_plan(sids, include_logs=include_logs)
    if not plan:
        print("没有可处理的 session。")
        return

    print("\n⚠️ 彻底删除计划（不可逆，请逐项核对）：\n")
    for it in plan:
        print("  sid    : {}".format(it["sid"]))
        print("  标题   : {}   ({} 条消息)".format(it["title"], it["msg_count"]))
        print(
            "  数据库 : {}".format(
                "sessions 行 + session_usage 行 + edge-sync 映射行"
                if it["registered"]
                else "(sessions 表里没有这行)"
            )
        )
        print("  文件   : {} 个".format(len(it["files"])))
        for fp in it["files"]:
            print("        - {}".format(os.path.relpath(fp, WORKBUDDY)))
        print("  目录   : {} 个".format(len(it["dirs"])))
        for dp in it["dirs"]:
            print("        - {}/".format(os.path.relpath(dp, WORKBUDDY)))
        print("")

    if not apply:
        print("⚠️ 当前为预览模式，未做任何改动。确认无误后加 --apply 真正删除。")
        return

    summary = execute_purge_plan(plan, include_logs=include_logs)
    if not summary["backup"]:
        print("❌ 备份失败，已中止，未删除任何内容：{}".format("；".join(summary["errors"])))
        return
    print("📦 已备份 workbuddy.db -> {}".format(os.path.basename(summary["backup"])))
    print(
        "🗑️  已彻底删除 {} 段对话：文件 {} 个、目录 {} 个（失败 {} 段）。".format(
            summary["purged_count"],
            summary["files"],
            summary["dirs"],
            len(summary["errors"]),
        )
    )
    for e in summary["errors"]:
        print("  ⚠️ {}".format(e))
    print("   重启 WorkBuddy 后它们会从侧边栏消失。")


# ---------- 扫描展示 ----------
def scan(target_user=None):
    sessions = load_sessions()
    spaces = load_spaces()
    jsonls = find_jsonls()
    print(f"扫描目录: {PROJECTS}")
    print(f"磁盘 .jsonl 文件: {len(jsonls)} 个 | sessions 表已注册: {len(sessions)} 段\n")

    rows = []
    for sid, folder, fp in jsonls:
        rows.append(parse_jsonls_row(sid, sessions, target_user, fp, spaces))

    # 排序：按更新时间倒序
    rows.sort(key=lambda r: r["updated_at"] or 0, reverse=True)

    print("{:<16}{:<6}{:<18}{:<34}{}".format("状态", "消息", "更新时间", "标题", "sid"))
    print("-" * 112)
    for r in rows:
        title = (r["title"] or "")[:32]
        print(
            "{:<16}{:<6}{:<18}{:<34}{}".format(
                r["status"], r["msg_count"], r["updated_str"], title, r["sid"]
            )
        )
    print(
        "\n状态说明: 正常=已注册、账号匹配且项目归属正确 | 账号不匹配=需改user_id | "
        "未注册=需登记 | 已删除=需取消删除 | 已归档=需取消归档 | "
        "项目归属异常=可见但不在当前账号的项目下(需REMAP_SPACE) | "
        "空壳=无实质内容(默认跳过)"
    )
    bad_space = [r for r in rows if r["status"] == "项目归属异常"]
    if bad_space:
        print("\n⚠️ 项目归属异常 {} 段：四字段都对、但空间归属错位；恢复时脚本会补 REMAP_SPACE。".format(len(bad_space)))
        for r in bad_space[:10]:
            print("   {} | {} | {}".format(r["sid"], r["space_detail"], (r["title"] or "")[:28]))


def parse_jsonls_row(sid, sessions, target_user, fp, spaces=None):
    meta = parse_jsonl(fp)
    existing = sessions.get(sid)
    if existing is None:
        status = "未注册"
    elif existing.get("deleted_at") is not None:
        status = "已删除"
    elif is_archived(existing):
        status = "已归档"
    elif target_user and existing.get("user_id") != target_user:
        status = "账号不匹配"
    else:
        status = "正常"
    prob = space_problem(existing, target_user, spaces)
    if status == "正常" and prob:
        # 四字段全正常但项目归属错位：以前报「正常」，实际「可见但不在项目里」。
        status = "项目归属异常"
    if meta["is_empty"]:
        status = "空壳/" + status
    upd = meta["updated_at"]
    upd_str = (
        datetime.datetime.fromtimestamp(upd / 1000).strftime("%Y-%m-%d %H:%M")
        if upd
        else "-"
    )
    return {
        "sid": sid,
        "status": status,
        "msg_count": meta["msg_count"],
        "updated_at": upd,
        "updated_str": upd_str,
        "title": meta["title"],
        "space_status": prob[0] if prob else "ok",
        "space_detail": prob[1] if prob else "",
    }


def scan_structured(target_user=None):
    """返回所有聊天记录的结构化列表（供 GUI / MCP 使用）。"""
    sessions = load_sessions()
    spaces = load_spaces()
    jsonls = find_jsonls()
    rows = []
    for sid, folder, fp in jsonls:
        meta = parse_jsonl(fp)
        existing = sessions.get(sid)
        owner = existing.get("user_id") if existing else None
        if existing is None:
            status = "未注册"
        elif existing.get("deleted_at") is not None:
            status = "已删除"
        elif is_archived(existing):
            status = "已归档"
        elif target_user and owner != target_user:
            status = "账号不匹配"
        else:
            status = "正常"
        prob = space_problem(existing, target_user, spaces)
        if status == "正常" and prob:
            # 四字段全正常但项目归属错位：以前报「正常」，实际挂不到当前账号的项目下。
            status = "项目归属异常"
        if meta["is_empty"]:
            # 保留底层状态而不是覆盖成「空壳」—— 否则「空壳 + 已删除/已归档」
            # 会丢掉真实状态，连 --include-empty 都找不到入口。
            status = "空壳/" + status
        upd = meta["updated_at"]
        upd_str = (
            datetime.datetime.fromtimestamp(upd / 1000).strftime("%Y-%m-%d %H:%M")
            if upd
            else "-"
        )
        # 标题优先用 DB 里的（custom_title > title），其次才从 jsonl 提取；统一清洗去多行/超长
        db_title = None
        if existing:
            db_title = _clean_title(existing.get("custom_title")) or _clean_title(existing.get("title"))
        title = db_title or _clean_title(meta["title"]) or "(无标题)"
        rows.append(
            {
                "sid": sid,
                "status": status,
                "title": title,
                "msg_count": meta["msg_count"],
                "workspace": folder,
                "owner": owner,
                "updated_at": upd,
                "updated_str": upd_str,
                "is_empty": meta["is_empty"],
                "space_status": prob[0] if prob else "ok",
                "space_detail": prob[1] if prob else "",
            }
        )
    rows.sort(key=lambda r: r["updated_at"] or 0, reverse=True)
    return rows


def write_report(out_dir, target_user=None):
    """把扫描诊断结论写成文件（Markdown + JSON）。

    只含元数据（sid / 状态 / 标题 / 最后聊天时间 / 消息数 / 项目归属），
    **不含对话正文**——这是诊断报告，不是批量导出，不泄露聊天内容。
    返回 (md_path, json_path)。
    """
    rows = scan_structured(target_user)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    md_path = os.path.join(out_dir, "chat-recovery-report.md")
    json_path = os.path.join(out_dir, "report.json")

    # 按状态统计，供「先结论」段落使用
    counts = {}
    for r in rows:
        st = r.get("status") or "?"
        counts[st] = counts.get(st, 0) + 1

    payload = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "target_user": target_user,
        "total": len(rows),
        "status_counts": counts,
        "note": "元数据诊断报告，不含对话正文",
        "rows": rows,
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    # 先结论、再明细（状态名 + 消息数）、最后下一步 —— 与常见交付格式一致
    need = sum(v for k, v in counts.items() if k not in ("正常",))
    lines = [
        "# WorkBuddy 聊天记录诊断报告",
        "",
        "## 结论",
        "",
        "- 生成时间：{}".format(payload["generated_at"]),
        "- 目标账号：{}".format(target_user or "(未识别)"),
        "- 会话总数：{} 段，其中需要处理 {} 段".format(len(rows), need),
        "",
    ]
    for st in sorted(counts, key=lambda k: (-counts[k], k)):
        lines.append("- {}：{} 段".format(st, counts[st]))
    lines += [
        "",
        "> 说明：本报告只含元数据（标题 / 状态 / 时间 / 消息数），不含对话正文。",
        "",
        "## 明细",
        "",
        "| 状态 | 标题 | 项目 | 最后聊天 | 消息数 | sid |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        def cell(v):
            return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")
        lines.append("| {} | {} | {} | {} | {} | {} |".format(
            cell(r.get("status")), cell(r.get("title")), cell(r.get("workspace")),
            cell(r.get("updated_str") or "-"), cell(r.get("msg_count", 0)),
            cell(r.get("sid"))))
    lines += [
        "",
        "## 下一步",
        "",
        "1. 要恢复：在表格里勾选后复制 `[恢复选择] <sids> | 恢复` 发回，或直接指定 sid。",
        "2. 要彻底删除：说明 `彻底删除` + 指定 sid；如需连日志一起删，明确说「日志也删」。",
        "3. 只想看诊断：本报告已够，无需执行任何写库操作。",
        "",
    ]
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return md_path, json_path


def main():
    parser = argparse.ArgumentParser(
        description="WorkBuddy 聊天记录恢复工具（账号无关）"
    )
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("scan", help="扫描并列出全部聊天记录（只读）")
    sub.add_parser("accounts", help="列出所有账号(user_id)及会话数")
    p_report = sub.add_parser(
        "report",
        help="把扫描诊断结论写成文件（Markdown + JSON，只含元数据，不含正文）",
    )
    p_report.add_argument(
        "--out", default="./output", help="输出目录（默认 ./output）"
    )

    p_purge = sub.add_parser("purge", help="⚠️ 彻底删除指定对话（不可逆，会先备份）")
    p_purge.add_argument("--apply", action="store_true", help="真正执行（默认只预览）")
    p_purge.add_argument(
        "--sid",
        action="append",
        required=True,
        help="要彻底删除的 session_id（可多次；必须显式给出，不接受全量删除）",
    )
    p_purge.add_argument(
        "--include-logs",
        action="store_true",
        help="连 logs/<日期>/sdk/conversations/<sid>.log 一起删",
    )

    p_rec = sub.add_parser("recover", help="恢复丢失的聊天记录")
    p_rec.add_argument("--dry-run", action="store_true", help="仅预览，不改动（默认）")
    p_rec.add_argument("--apply", action="store_true", help="真正执行（先自动备份）")
    p_rec.add_argument("--target", help="恢复到指定 user_id（默认=当前账号）")
    p_rec.add_argument("--sid", action="append", help="只恢复指定 session_id（可多次）")
    p_rec.add_argument(
        "--include-empty", action="store_true", help="连同空壳会话也恢复"
    )
    p_rec.add_argument(
        "--include-unregistered",
        action="store_true",
        help="连同磁盘上「未注册」的旧对话也登记（默认不动，避免灌满侧边栏）",
    )

    args = parser.parse_args()
    cmd = args.cmd or "scan"

    if not os.path.exists(DB):
        print(f"❌ 找不到数据库: {DB}")
        sys.exit(1)

    target = (
        args.target
        if (cmd == "recover" and args.target)
        else detect_target_user()
    )

    if cmd == "scan":
        scan(target)
    elif cmd == "report":
        md, js = write_report(args.out, target)
        print(f"✅ 诊断报告已写入（只含元数据，不含对话正文）：")
        print(f"   Markdown: {md}")
        print(f"   JSON:     {js}")
    elif cmd == "accounts":
        accs = list_accounts()
        print("检测到以下账号(user_id)及未删除会话数：\n")
        for i, (uid, cnt) in enumerate(accs.items(), 1):
            mark = "  ← 当前/默认目标" if uid == target else ""
            print(f"  {i}. {uid}  ({cnt} 段){mark}")
        print(f"\n当前默认恢复目标 = {target}")
        print("提示：切到别的账号后，重新跑一次 recover 即可把记录拉到新账号下。")
    elif cmd == "recover":
        apply = bool(args.apply)
        recover(
            sids=set(args.sid) if args.sid else None,
            target_user=target,
            include_empty=args.include_empty,
            include_unregistered=args.include_unregistered,
            apply=apply,
        )
    elif cmd == "purge":
        # 宁可少删也不要误删：必须显式给 sid（argparse 已要求 required），不接受全量。
        purge(
            sids=list(args.sid),
            include_logs=args.include_logs,
            apply=bool(args.apply),
        )
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
