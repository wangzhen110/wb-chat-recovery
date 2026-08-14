#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WorkBuddy 聊天记录选择表格 - 生成器（✅ 定版 2026-08-14）
================================================================
生成「聊天框内可勾选选择表格」的最终版 HTML，供 show_widget 直接渲染。

定版设计（用户验收通过）：
  - 基于"高级感平铺表格"：深墨主按钮、圆角、悬停/按压反馈、极淡阴影、白底圆角展示框。
  - 按项目文件夹(工作区)归组；每个项目一条可点击折叠的分组条（▶/▼ 箭头 + 项目级复选框 + 项目名 + N 段）。
  - 默认【展开】（第一眼是平铺列表，不是折叠卡片）；点分组条收起/展开。
  - 子对话行 = 复选框 + 标题 + 消息数（工作区名提升到分组条，不重复）。
  - 排序：按工作区名字典序。
  - 顶部工具栏：全选 / 清空 / 全部展开 / 全部收起 / 已选 X/Y / 提交保留 ↗。
  - 提交：sendPrompt('[保留选择] 请保留以下 sid，其余软删除隐藏：\n'+sids) 把勾选的 sid 回传给 agent。

用法：
  import wb_chat_selection_widget as w
  html = w.generate()              # 返回完整 widget HTML 字符串
  # 再交给 show_widget 渲染
"""
import os
import sys
import re
import json
from collections import defaultdict

# 从本文件所在目录 import 核心模块（避免硬编码绝对路径，适配任意安装位置）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wb_chat_recovery as core


def clean_ws(w):
    """工作区名清洗：去掉本机前缀，保留可读项目名。"""
    # 去掉 c-Users-<任意用户名>- 前缀（Windows 路径 sanitize 产物，用户名不写死）
    w = re.sub(r'^c-Users-[^-]+-', '', w)
    for p in ['Desktop-项目-', 'Desktop-', '.workbuddy-workspace-files-', 'WorkBuddy-']:
        w = w.replace(p, '')
    if w.startswith('ws/'):
        w = w[3:]
    return w


_CSS = """<style>
.tb{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
.btn{font-size:12px;font-weight:500;padding:7px 14px;border-radius:8px;border:0.5px solid var(--color-border-secondary);background:transparent;color:var(--color-text-primary);cursor:pointer;transition:background .16s,border-color .16s,color .16s,box-shadow .16s,transform .05s}
.btn:hover{background:var(--color-background-secondary);border-color:var(--color-border-primary)}
.btn:active{transform:translateY(1px);background:var(--color-background-tertiary)}
.btn:focus-visible{outline:2px solid var(--color-border-info);outline-offset:2px}
.btn-primary{background:#1f2329;border-color:#1f2329;color:#ffffff;box-shadow:0 1px 2px rgba(0,0,0,.10),0 2px 8px rgba(0,0,0,.06)}
.btn-primary:hover{background:#2b3038;border-color:#2b3038;box-shadow:0 2px 4px rgba(0,0,0,.14),0 4px 14px rgba(0,0,0,.10)}
.btn-primary:active{transform:translateY(1px);box-shadow:0 1px 2px rgba(0,0,0,.10)}
.cnt{font-size:12px;color:var(--color-text-secondary);font-variant-numeric:tabular-nums}
.sp{flex:1}
.list{max-height:470px;overflow:auto;border:0.5px solid var(--color-border-tertiary);border-radius:14px;background:var(--color-background-primary);box-shadow:0 1px 3px rgba(0,0,0,.04),0 4px 16px rgba(0,0,0,.03)}
.gh{display:flex;align-items:center;gap:10px;padding:8px 16px;background:var(--color-background-secondary);cursor:pointer;user-select:none;transition:background .12s}
.gh:hover{background:var(--color-background-tertiary)}
.chev{width:0;height:0;border-left:5px solid var(--color-text-tertiary);border-top:4px solid transparent;border-bottom:4px solid transparent;transition:transform .18s;flex-shrink:0}
.chev.open{transform:rotate(90deg)}
.gc{margin:0;width:15px;height:15px;accent-color:#1f2329;cursor:pointer;flex-shrink:0}
.gnm{font-size:12px;font-weight:500;color:var(--color-text-secondary)}
.gcnt{margin-left:auto;font-size:12px;color:var(--color-text-tertiary);font-variant-numeric:tabular-nums}
.row{display:flex;gap:12px;align-items:center;padding:10px 16px;border-bottom:0.5px solid var(--color-border-tertiary);cursor:pointer;transition:background .12s}
.row:hover{background:var(--color-background-secondary)}
.row input{accent-color:#1f2329;margin:0;width:15px;height:15px;cursor:pointer;flex-shrink:0}
.rt{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:400}
.rn{font-size:11px;color:var(--color-text-tertiary);white-space:nowrap;font-variant-numeric:tabular-nums;min-width:38px;text-align:right}
</style>"""

_JS = """<script>
const D={DATA}
const ORDER={ORDER}
const G={{}}
D.forEach(r=>{{(G[r.w]=G[r.w]||[]).push(r)}})
let sel=new Set()
function syncGC(w){{
  const recs=G[w]
  const el=document.querySelector('.gc[data-w="'+CSS.escape(w)+'"]')
  if(!el)return
  const all=recs.every(r=>sel.has(r.sid))
  const some=recs.some(r=>sel.has(r.sid))
  el.checked=all
  el.indeterminate=!all&&some
}}
function upd(){{
  document.getElementById('cnt').textContent='已选 '+sel.size+' / '+D.length
  ORDER.forEach(syncGC)
}}
function render(){{
  const box=document.getElementById('list')
  box.innerHTML=''
  ORDER.forEach(w=>{{
    const recs=G[w]
    const h=document.createElement('div');h.className='gh'
    const ch=document.createElement('span');ch.className='chev open'
    const gc=document.createElement('input')
    gc.type='checkbox';gc.className='gc';gc.dataset.w=w
    gc.addEventListener('click',e=>e.stopPropagation())
    gc.addEventListener('change',()=>{{recs.forEach(r=>gc.checked?sel.add(r.sid):sel.delete(r.sid));upd()}})
    const nm=document.createElement('span');nm.className='gnm';nm.textContent=w
    const cnt=document.createElement('span');cnt.className='gcnt';cnt.textContent=recs.length+' 段'
    h.appendChild(ch);h.appendChild(gc);h.appendChild(nm);h.appendChild(cnt)
    const cw=document.createElement('div')
    recs.forEach(r=>{{
      const row=document.createElement('label');row.className='row'
      const cb=document.createElement('input');cb.type='checkbox';cb.value=r.sid
      if(sel.has(r.sid))cb.checked=true
      cb.addEventListener('change',()=>{{cb.checked?sel.add(r.sid):sel.delete(r.sid);upd()}})
      const t=document.createElement('span');t.className='rt';t.textContent=r.t;t.title=r.t
      const n=document.createElement('span');n.className='rn';n.textContent=r.n+' 条'
      row.appendChild(cb);row.appendChild(t);row.appendChild(n)
      cw.appendChild(row)
    }})
    let open=true
    h.addEventListener('click',()=>{{open=!open;ch.classList.toggle('open',open);cw.style.display=open?'':'none'}})
    box.appendChild(h);box.appendChild(cw)
  }})
  upd()
}}
document.getElementById('all').onclick=()=>{{D.forEach(r=>sel.add(r.sid));render()}}
document.getElementById('none').onclick=()=>{{sel.clear();render()}}
document.getElementById('expall').onclick=()=>{{document.querySelectorAll('.gh').forEach(h=>{{const cw=h.nextElementSibling;if(cw)cw.style.display='';const c=h.querySelector('.chev');if(c)c.classList.add('open')}})}}
document.getElementById('colall').onclick=()=>{{document.querySelectorAll('.gh').forEach(h=>{{const cw=h.nextElementSibling;if(cw)cw.style.display='none';const c=h.querySelector('.chev');if(c)c.classList.remove('open')}})}}
document.getElementById('sub').onclick=()=>{{
  if(sel.size===0){{alert('请先勾选要保留的记录');return}}
  sendPrompt('[保留选择] 请保留以下 sid，其余软删除隐藏：\\n'+Array.from(sel).join(','))
}}
render()
</script>"""

_TOOLBAR = """<div class="tb">
  <button class="btn" id="all">全选</button>
  <button class="btn" id="none">清空</button>
  <button class="btn" id="expall">全部展开</button>
  <button class="btn" id="colall">全部收起</button>
  <span class="cnt" id="cnt"></span>
  <span class="sp"></span>
  <button class="btn btn-primary" id="sub">提交保留 ↗</button>
</div>
<div class="list" id="list"></div>"""


def generate(target_user=None):
    """扫描并生成定版 widget HTML 字符串。"""
    rows = core.scan_structured(target_user or core.detect_target_user())
    rows = [r for r in rows if r['status'] == '正常']
    data = [{'sid': r['sid'], 't': r['title'], 'w': clean_ws(r['workspace']), 'n': r['msg_count']}
            for r in rows]
    data.sort(key=lambda x: (x['w'], -x['n']))

    groups = defaultdict(list)
    for d in data:
        groups[d['w']].append(d)
    order = sorted(groups.keys())

    js_data = '[\n' + ',\n'.join(json.dumps(d, ensure_ascii=False) for d in data) + '\n]'
    js_order = json.dumps(order, ensure_ascii=False)

    return (
        '<h2 class="sr-only">选择要保留的聊天记录（按项目分组）</h2>\n'
        + _CSS + '\n' + _TOOLBAR + '\n'
        + _JS.replace('{DATA}', js_data).replace('{ORDER}', js_order)
             .replace('{{', '{').replace('}}', '}')
    )


if __name__ == '__main__':
    print(generate())
