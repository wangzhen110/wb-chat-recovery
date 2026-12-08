#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WorkBuddy 聊天记录选择表格 - 生成器（✅ 定版 2026-08-14）
================================================================
生成「聊天框内可勾选选择表格」的最终版 HTML，供 show_widget 直接渲染。

定版设计（用户验收通过）：
  - 列表只列「需要恢复」的对话：未注册 / 已删除 / 已归档 / 账号不匹配；
    「正常」和判定为空壳的不出现。
  - 基于"高级感平铺表格"：深墨主按钮、圆角、悬停/按压反馈、极淡阴影、白底圆角展示框。
  - 按项目文件夹(工作区)归组；每个项目一条可点击折叠的分组条（▶/▼ 箭头 + 项目级复选框 + 项目名 + N 段）。
  - 默认【展开】（第一眼是平铺列表，不是折叠卡片）；点分组条收起/展开。
  - 子对话行 = 复选框 + 状态 + 标题 + 最后聊天时间 + 消息数（工作区名提升到分组条，不重复）。
  - 排序：按工作区名字典序；组内按最后聊天时间倒序（最新的在前）。
  - 顶部工具栏：全选 / 清空 / 全部展开 / 全部收起 / 已选 X/Y。
  - 勾选只累积：勾选/取消勾选仅更新本地集合和「已选 X/Y」计数，**不自动发送任何消息**。
    工具栏可直接切换动作（默认「恢复」，可切「彻底删除」）；复制出的文本自带动作后缀，
    形如 `[恢复选择] <sids> | 恢复`，用户粘贴即可，无需再回一个词。
    ⚠️ 不要改回「勾选即 sendPrompt」—— 那会导致勾第一个就触发执行，多选彻底用不了。

用法：
  import wb_chat_selection_widget as w
  html = w.generate()              # 定版分组表格
  html = w.generate(simple=True)   # 极简平铺列表（用户要简单样式时用，仍是本脚本生成）
  # 再交给 show_widget 渲染（环境无该工具时可用 Markdown 表格降级）

CLI:
  python wb_chat_selection_widget.py            # 定版表格 HTML
  python wb_chat_selection_widget.py --simple   # 极简列表 HTML
"""
import os
import sys
import re
import json
import html as htmllib
from collections import defaultdict

# 从本文件所在目录 import 核心模块（避免硬编码绝对路径，适配任意安装位置）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wb_chat_recovery as core


def _json_for_script(obj):
    """JSON 序列化后转义 </，防止标题里的 </script> 提前闭合 script 标签。"""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def clean_ws(w):
    """工作区名清洗：去掉本机前缀，保留可读项目名。"""
    # 去掉 c-Users-<任意用户名>- 前缀（Windows 路径 sanitize 产物，用户名不写死）
    w = re.sub(r'^c-Users-[^-]+-', '', w)
    for p in ['Desktop-项目-', 'Desktop-', '.workbuddy-workspace-files-', 'WorkBuddy-']:
        w = w.replace(p, '')
    if w.startswith('ws/'):
        w = w[3:]
    return w


_TS_RE = re.compile(r'^\d{4}[-_]\d{2}[-_]\d{2}[-_]\d{2}[-_]\d{2}([-_]\d{2})?$')
_UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


def is_timestamp_ws(w):
    """判断工作区名是否为纯时间戳目录（如 2026-07-05-09-09-21），这种目录不可读。"""
    return bool(_TS_RE.match(w))


def is_readable_ws(w):
    """判断工作区名是否可读。不可读（UUID / 时间戳 / 长 Markdown / 含换行）时回退用会话标题。"""
    if not w or len(w) > 30:
        return False
    if '\n' in w or '\r' in w or '#' in w:
        return False
    if _UUID_RE.match(w) or is_timestamp_ws(w):
        return False
    return True


_CSS = """<style>
.tb{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
.btn{font-size:12px;font-weight:500;padding:7px 14px;border-radius:8px;border:0.5px solid var(--color-border-secondary, rgba(0,0,0,.28));background:transparent;color:var(--color-text-primary, #1f2329);cursor:pointer;transition:background .16s,border-color .16s,color .16s,transform .05s}
.btn:hover{background:var(--color-background-secondary, #f1efe8);border-color:var(--color-border-primary, rgba(0,0,0,.4))}
.btn:active{transform:translateY(1px);background:var(--color-background-tertiary, #d3d1c7)}
.btn:focus-visible{outline:2px solid var(--color-border-info, #85b7eb);outline-offset:2px}
.btn-primary{background:var(--color-text-primary, #1f2329);border-color:var(--color-text-primary, #1f2329);color:var(--color-background-primary, #ffffff)}
.btn-primary:hover{opacity:.86}
.btn-primary:active{transform:translateY(1px);opacity:.72}
.cnt{font-size:12px;color:var(--color-text-secondary, #5f5e5a);font-variant-numeric:tabular-nums}
.sp{flex:1}
.list{max-height:470px;overflow:auto;border:0.5px solid var(--color-border-tertiary, rgba(0,0,0,.15));border-radius:14px;background:var(--color-background-primary, #ffffff)}
.gh{display:flex;align-items:center;gap:10px;padding:8px 16px;background:var(--color-background-secondary, #f1efe8);cursor:pointer;user-select:none;transition:background .12s}
.gh:hover{background:var(--color-background-tertiary, #d3d1c7)}
.chev{width:0;height:0;border-left:5px solid var(--color-text-tertiary, #888780);border-top:4px solid transparent;border-bottom:4px solid transparent;transition:transform .18s;flex-shrink:0}
.chev.open{transform:rotate(90deg)}
.gc{margin:0;width:15px;height:15px;accent-color:var(--color-text-primary, #1f2329);cursor:pointer;flex-shrink:0}
.gnm{font-size:12px;font-weight:500;color:var(--color-text-secondary, #5f5e5a)}
.gcnt{margin-left:auto;font-size:12px;color:var(--color-text-tertiary, #888780);font-variant-numeric:tabular-nums}
.row{display:flex;gap:12px;align-items:center;padding:10px 16px;border-bottom:0.5px solid var(--color-border-tertiary, rgba(0,0,0,.15));cursor:pointer;transition:background .12s}
.row:hover{background:var(--color-background-secondary, #f1efe8)}
.row input{accent-color:var(--color-text-primary, #1f2329);margin:0;width:15px;height:15px;cursor:pointer;flex-shrink:0}
.rt{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:400}
.rd{font-size:11px;color:var(--color-text-tertiary, #888780);white-space:nowrap;font-variant-numeric:tabular-nums;flex-shrink:0}
.rn{font-size:11px;color:var(--color-text-tertiary, #888780);white-space:nowrap;font-variant-numeric:tabular-nums;min-width:38px;text-align:right}
.sub{font-size:12px;color:var(--color-text-tertiary, #888780);margin:0 0 12px;line-height:1.5}
.rst{font-size:10px;font-weight:500;color:var(--color-text-secondary, #5f5e5a);background:var(--color-background-tertiary, #d3d1c7);padding:2px 7px;border-radius:4px;flex-shrink:0;white-space:nowrap;line-height:1.3}
.hint{display:none;font-size:12px;color:var(--color-text-secondary, #5f5e5a);background:var(--color-background-secondary, #f1efe8);border:0.5px solid var(--color-border-tertiary, rgba(0,0,0,.15));border-radius:8px;padding:10px 14px;margin-top:12px;line-height:1.7}
.hint-sid{display:flex;align-items:center;gap:8px;margin-top:8px;flex-wrap:wrap}
.hint code{font-family:Menlo,Consolas,monospace;background:rgba(0,0,0,.06);padding:4px 8px;border-radius:4px;font-size:12px;word-break:break-all;flex:1;min-width:0;line-height:1.4;white-space:pre-wrap}
.hint-copy{font-size:11px;padding:4px 12px;border-radius:6px;flex-shrink:0}
.hint-restart{margin-top:8px;font-size:12px;font-weight:600;color:#8a5a00;background:#fff4d6;border:0.5px solid #e6b800;padding:6px 10px;border-radius:6px;line-height:1.6}
.act{display:inline-flex;gap:0;border:0.5px solid var(--color-border-secondary, rgba(0,0,0,.28));border-radius:8px;overflow:hidden;flex-shrink:0}
.act button{font-size:12px;font-weight:500;padding:7px 13px;border:0;background:transparent;color:var(--color-text-primary, #1f2329);cursor:pointer;transition:background .16s,color .16s}
.act button:hover:not(.on){background:var(--color-background-secondary, #f1efe8)}
.act button.on{background:var(--color-text-primary, #1f2329);color:var(--color-background-primary, #ffffff)}
.act button.on.del{background:#a9342b;color:#ffffff}
.hint-warn{display:none;margin-top:8px;font-size:12px;font-weight:600;color:#a9342b;background:#fff0ee;border:0.5px solid #e0aba6;padding:6px 10px;border-radius:6px;line-height:1.6}
</style>"""

_JS = """<script>
const D={DATA}
const ORDER={ORDER}
const G={{}}
D.forEach(r=>{{(G[r.w]=G[r.w]||[]).push(r)}})
let sel=new Set()
let act='recover'
function setAct(a){{
  act=a
  document.getElementById('actRec').classList.toggle('on',a==='recover')
  document.getElementById('actDel').classList.toggle('on',a==='delete')
  document.getElementById('actDel').classList.toggle('del',a==='delete')
  notify()
}}
function copyText(t){{
  const fb=()=>{{
    try{{
      const ta=document.createElement('textarea')
      ta.value=t;ta.setAttribute('readonly','');ta.style.position='fixed';ta.style.opacity='0';ta.style.left='-9999px'
      document.body.appendChild(ta);ta.focus();ta.select()
      const ok=document.execCommand('copy')
      document.body.removeChild(ta)
      return !!ok
    }}catch(e){{return false}}
  }}
  if(navigator.clipboard&&navigator.clipboard.writeText){{
    return navigator.clipboard.writeText(t).then(()=>true).catch(()=>fb())
  }}
  return Promise.resolve(fb())
}}
function syncGC(gc,w){{
  const recs=G[w]
  const all=recs.every(r=>sel.has(r.sid))
  const some=recs.some(r=>sel.has(r.sid))
  gc.checked=all
  gc.indeterminate=!all&&some
}}
function notify(){{
  const hint=document.getElementById('hint'),msgEl=document.getElementById('hintMsg'),codeEl=document.getElementById('hintCode'),copyBtn=document.getElementById('hintCopy'),warnEl=document.getElementById('hintWarn')
  const sids=Array.from(sel).join(',')
  const label=act==='delete'?'彻底删除':'恢复'
  const msg='[恢复选择] '+sids+' | '+label
  // 刻意【不】自动发送：勾选只累积，动作由工具栏显式选择并随复制文本带出。
  // （自动 sendPrompt 会让「勾第一个」就触发执行，多选彻底没法用）
  if(sel.size===0){{hint.style.display='none'}}
  else{{
    msgEl.textContent='已选 '+sel.size+' 条，动作：'+label+'。复制下面这行发给 AI 即可：'
    warnEl.style.display=act==='delete'?'block':'none'
    codeEl.textContent=msg
    copyBtn.textContent='复制';copyBtn.style.display=''
    copyBtn.onclick=async()=>{{
      const ok=await copyText(msg)
      copyBtn.textContent=ok?'已复制':'复制失败，请手动选中复制'
      setTimeout(()=>{{copyBtn.textContent='复制'}},1500)
    }}
    hint.style.display='block'
  }}
  document.getElementById('cnt').textContent='已选 '+sel.size+' / '+D.length
  document.querySelectorAll('.gc').forEach(gc=>syncGC(gc,gc.dataset.w))
}}
document.querySelectorAll('.list input[data-sid]').forEach(cb=>{{
  cb.addEventListener('change',()=>{{
    if(cb.checked) sel.add(cb.dataset.sid)
    else sel.delete(cb.dataset.sid)
    notify()
  }})
}})
document.querySelectorAll('.gc').forEach(gc=>{{
  gc.addEventListener('click',e=>e.stopPropagation())
  gc.addEventListener('change',()=>{{
    const recs=G[gc.dataset.w]||[]
    if(gc.checked) recs.forEach(r=>sel.add(r.sid))
    else recs.forEach(r=>sel.delete(r.sid))
    notify()
  }})
}})
document.querySelectorAll('.gh').forEach(gh=>{{
  gh.addEventListener('click',e=>{{
    if(e.target.matches('input')) return
    const cw=gh.nextElementSibling
    if(cw){{cw.style.display=cw.style.display==='none'?'':'none';gh.querySelector('.chev').classList.toggle('open')}}
  }})
}})
document.getElementById('actRec').onclick=()=>setAct('recover')
document.getElementById('actDel').onclick=()=>setAct('delete')
document.getElementById('all').onclick=()=>{{D.forEach(r=>sel.add(r.sid));notify()}}
document.getElementById('none').onclick=()=>{{sel.clear();notify()}}
document.getElementById('expall').onclick=()=>{{document.querySelectorAll('.gh').forEach(h=>{{h.querySelector('.chev').classList.add('open');h.nextElementSibling.style.display=''}})}}
document.getElementById('colall').onclick=()=>{{document.querySelectorAll('.gh').forEach(h=>{{h.querySelector('.chev').classList.remove('open');h.nextElementSibling.style.display='none'}})}}
notify()
</script>"""

_TOOLBAR = """<p class="sub">以下是你磁盘上有、但侧边栏没显示的对话。勾选后直接在上方选「恢复」或「彻底删除」，复制提示区那一行发给 AI 即可，不用再回一个词。</p>
<div class="tb">
  <button class="btn" id="all">全选</button>
  <button class="btn" id="none">清空</button>
  <button class="btn" id="expall">全部展开</button>
  <button class="btn" id="colall">全部收起</button>
  <span class="cnt" id="cnt"></span>
  <span class="sp"></span>
  <span class="cnt">动作</span>
  <div class="act" id="act">
    <button type="button" class="on" id="actRec">恢复</button>
    <button type="button" id="actDel">彻底删除</button>
  </div>
</div>
<!--LIST_PLACEHOLDER-->
<div class="hint" id="hint">
  <div id="hintMsg"></div>
  <div class="hint-warn" id="hintWarn">⚠️ 彻底删除不可逆（正文 + 元数据 + 数据库）。AI 收到后会先打印清单让你核对，核对无误才会真正删除。</div>
  <div class="hint-sid"><code id="hintCode"></code><button class="btn hint-copy" id="hintCopy">复制</button></div>
  <div class="hint-restart">⚠️ 操作完成后请<b>重启 WorkBuddy</b> 才会看到效果（恢复的对话重新出现 / 已删除的彻底消失）。</div>
</div>"""

# ---- 极简模式（用户要「简单列表 / 不要分组条 / 不要一堆按钮」时用）----
# 仍然是本脚本生成，不是让 AI 手搓 HTML —— 这是「唯一调用路径」的简化分支。
_SIMPLE_CSS = """<style>
.s-list{max-height:470px;overflow:auto;border:0.5px solid var(--color-border-tertiary, rgba(0,0,0,.15));border-radius:10px;background:var(--color-background-primary,#ffffff)}
.s-row{display:flex;gap:8px;align-items:center;padding:7px 12px;border-bottom:0.5px solid var(--color-border-tertiary, rgba(0,0,0,.12));cursor:pointer}
.s-row:hover{background:var(--color-background-secondary,#f1efe8)}
.s-row input{width:14px;height:14px;margin:0;accent-color:var(--color-text-primary,#1f2329);cursor:pointer;flex-shrink:0}
.s-t{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.s-st{font-size:11px;color:var(--color-text-tertiary,#888780);flex-shrink:0}
.s-n{font-size:11px;color:var(--color-text-tertiary,#888780);min-width:40px;text-align:right;flex-shrink:0}
.s-hint{display:none;font-size:12px;color:var(--color-text-secondary,#5f5e5a);margin-top:10px;line-height:1.7;background:var(--color-background-secondary,#f1efe8);border:0.5px solid var(--color-border-tertiary, rgba(0,0,0,.15));border-radius:8px;padding:8px 12px}
.s-hint code{font-family:Menlo,Consolas,monospace;background:rgba(0,0,0,.06);padding:3px 6px;border-radius:4px;font-size:12px;word-break:break-all;display:block;margin:6px 0;white-space:pre-wrap}
.s-hint button{font-size:11px;padding:4px 10px;border-radius:6px;border:0.5px solid var(--color-border-secondary,rgba(0,0,0,.28));background:transparent;cursor:pointer}
.s-act{font-size:12px;padding:4px 8px;border-radius:6px;border:0.5px solid var(--color-border-secondary,rgba(0,0,0,.28));background:var(--color-background-primary,#ffffff);color:var(--color-text-primary,#1f2329);margin-left:4px}
</style>"""

_SIMPLE_JS = """<script>
const D={DATA}
let sel=new Set()
const actEl=document.getElementById('sAct')
function upd(){
  const hint=document.getElementById('sHint')
  if(sel.size===0){hint.style.display='none';return}
  const sids=Array.from(sel).join(',')
  document.getElementById('sCode').textContent='[恢复选择] '+sids+' | '+actEl.value
  hint.style.display='block'
}
document.querySelectorAll('.s-row input[data-sid]').forEach(cb=>{
  cb.addEventListener('change',()=>{ if(cb.checked) sel.add(cb.dataset.sid); else sel.delete(cb.dataset.sid); upd() })
})
actEl.addEventListener('change',upd)
document.getElementById('sCopy').onclick=async()=>{
  const t=document.getElementById('sCode').textContent
  const b=document.getElementById('sCopy')
  try{ await navigator.clipboard.writeText(t); b.textContent='已复制' }catch(e){ b.textContent='复制失败' }
  setTimeout(()=>{b.textContent='复制'},1500)
}
</script>"""


def generate(target_user=None, simple=False, fields=None):
    """扫描并生成 widget HTML 字符串。

    simple=False（默认）：定版分组表格（分组条 + 状态 + 时间 + 条数 + 顶部按钮）。
    simple=True：极简平铺列表（复选框 + 选定列，无分组/无工具栏）。
    fields：**自定义显示列**，可选值 title/status/msgs/time 的任意子集，
            用于「用户要的结构比极简还简、或列组合不同」的场景。
            例：fields=['title','msgs'] → 只显示标题和消息数。
            ⚠️ 结构变化**一律用本参数控制**，不要在外部新建脚本或手写 HTML。
    """
    rows = core.scan_structured(target_user or core.detect_target_user())
    # 只保留需要恢复的对话，让用户一眼看到要救哪些：排除「正常」和空壳。
    # ⚠️ status 现在可能是「空壳/已删除」这种带前缀的形式（保留底层状态，
    #    否则空壳型的已删除/已归档会丢掉真实状态），所以空壳一律用 is_empty 判断，
    #    不再靠 status 字面匹配。
    rows = [r for r in rows if r['status'] != '正常' and not r.get('is_empty')]
    data = []
    for r in rows:
        ws = clean_ws(r['workspace'])
        # 不可读的目录名（UUID / 时间戳 /长 Markdown 等）回退用会话标题作分组名
        if not is_readable_ws(ws):
            ws = (r['title'] or '(未命名会话)').strip() or '(未命名会话)'
        st = r['status']
        if st == '账号不匹配':
            st_short = '账号错'
        elif st == '已删除':
            st_short = '已删'
        elif st == '已归档':
            st_short = '已归档'
        elif st == '未注册':
            st_short = '未注册'
        elif st == '项目归属异常':
            st_short = '项目错位'
        else:
            st_short = st
        upd = r.get('updated_str') or '-'
        data.append({'sid': r['sid'], 't': r['title'], 'w': ws, 'n': r['msg_count'],
                     'st': st_short, 'd': upd,
                     'ua': r.get('updated_at') or 0})
    # 组内按最后聊天时间倒序；时间缺失的排最后。
    data.sort(key=lambda x: (x['w'], -x['ua']))

    if simple:
        # 极简平铺列表：不复用分组，直接按「工作区 + 时间倒序」铺平。
        # fields 控制显示哪些列（title/status/msgs/time），默认全显示。
        cols = fields or ['title', 'status', 'msgs']
        cols = [c for c in cols if c in ('title', 'status', 'msgs', 'time')]
        flat = sorted(data, key=lambda x: -x['ua'])
        parts = ['<div class="s-list">']
        for r in flat:
            cell = []
            if 'title' in cols:
                cell.append('<span class="s-t">' + htmllib.escape(r['t']) + '</span>')
            if 'status' in cols:
                cell.append('<span class="s-st">' + htmllib.escape(r['st']) + '</span>')
            if 'time' in cols:
                cell.append('<span class="s-st">' + htmllib.escape(r['d']) + '</span>')
            if 'msgs' in cols:
                cell.append('<span class="s-n">' + str(r['n']) + ' 条</span>')
            parts.append(
                '<label class="s-row">'
                '<input type="checkbox" data-sid="' + htmllib.escape(r['sid'], quote=True) + '">'
                + ''.join(cell) +
                '</label>'
            )
        parts.append('</div>')
        js_data = '[\n' + ',\n'.join(_json_for_script(d) for d in data) + '\n]'
        return (
            '<h2 class="sr-only">选择要保留的聊天记录（简版列表）</h2>\n'
            + _SIMPLE_CSS + '\n'
            + '\n'.join(parts)
            + '\n<div class="s-hint" id="sHint">'
              '<span id="sMsg">已选 0 条，动作：</span>'
              '<select class="s-act" id="sAct"><option value="恢复">恢复</option>'
              '<option value="彻底删除">彻底删除</option></select>'
              '<code id="sCode"></code>'
              '<button class="btn" id="sCopy">复制</button>'
              '</div>\n'
            + _SIMPLE_JS.replace('{DATA}', js_data)
        )

    groups = defaultdict(list)
    for d in data:
        groups[d['w']].append(d)
    order = sorted(groups.keys())

    # 构建静态 LIST HTML（让"展示详情"面板不执行 JS 也能看到列表；JS 只负责交互绑定）
    list_parts = ['<div class="list" id="list">']
    for w in order:
        recs = groups[w]
        w_esc = htmllib.escape(w, quote=True)
        list_parts.append(
            '<div class="gh" data-w="' + w_esc + '">'
            '<span class="chev open"></span>'
            '<input type="checkbox" class="gc" data-w="' + w_esc + '">'
            '<span class="gnm">' + htmllib.escape(w) + '</span>'
            '<span class="gcnt">' + str(len(recs)) + ' 段</span>'
            '</div>'
            '<div class="cw">'
        )
        for r in recs:
            list_parts.append(
                '<label class="row">'
                '<input type="checkbox" data-sid="' + htmllib.escape(r['sid'], quote=True) + '">'
                '<span class="rst">' + htmllib.escape(r['st']) + '</span>'
                '<span class="rt">' + htmllib.escape(r['t']) + '</span>'
                '<span class="rd" title="最后聊天 ' + htmllib.escape(r['d'], quote=True) + '">' + htmllib.escape(r['d']) + '</span>'
                '<span class="rn">' + str(r['n']) + ' 条</span>'
                '</label>'
            )
        list_parts.append('</div>')
    list_parts.append('</div>')
    list_html = '\n'.join(list_parts)

    js_data = '[\n' + ',\n'.join(_json_for_script(d) for d in data) + '\n]'
    js_order = _json_for_script(order)

    return (
        '<h2 class="sr-only">选择要保留的聊天记录（按项目分组）</h2>\n'
        + _CSS + '\n'
        + _TOOLBAR.replace('<!--LIST_PLACEHOLDER-->', list_html) + '\n'
        + _JS.replace('{DATA}', js_data).replace('{ORDER}', js_order)
             .replace('{{', '{').replace('}}', '}')
    )


if __name__ == '__main__':
    _simple = '--simple' in sys.argv or '--minimal' in sys.argv
    _fields = None
    for a in sys.argv:
        if a.startswith('--fields='):
            _fields = [c.strip() for c in a.split('=', 1)[1].split(',') if c.strip()]
    print(generate(simple=_simple, fields=_fields))
