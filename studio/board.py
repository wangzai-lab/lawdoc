#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""法墨 · 交互式案件看板（单文件 HTML，无外网依赖）。

把底稿（casefile.json）+ 材料原文拼成可交互页面：
时间线 / 事实逐条点回原文 / 争点对照 / 法律关系图 / 证据表 / 待审 / 统计。
底线同 docgen：只搬运、不判断、不补结论。
"""
import html
import json

ETYPE = {
    "comm": "沟通往来", "agree": "协议约定", "pay": "款项往来", "perf": "履行",
    "notice": "通知催告", "decision": "决定审批", "proc": "诉讼程序", "other": "其他",
}


def _esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


_CERT_LABEL = {"day": "", "month": "月", "year": "年", "range": "区间"}


def _date_label(date, cert):
    """日期显示：有值照原样（YYYY-MM-DD / YYYY-MM / YYYY），空值统一写「未载明」。"""
    d = str(date or "").strip()
    return d if d else "未载明"


def _cert_label(cert):
    return _CERT_LABEL.get(str(cert or "").strip().lower(), "")


def build_data(cf, domain_label, decisions=None, vex=None):
    facts = []
    for i, f in enumerate(cf.get("facts") or [], 1):
        facts.append({
            "fid": f.get("fid") or f"F{i:03d}",
            "date": f.get("date") or "",
            "date_certainty": f.get("date_certainty") or "",
            "date_label": _date_label(f.get("date"), f.get("date_certainty")),
            "date_tag": _cert_label(f.get("date_certainty")),
            "item": f.get("item") or "",
            "content": f.get("content") or "",
            "etype": f.get("etype") or "other",
            "amount": f.get("amount"),
            "key": bool(f.get("key")),
            "parties": f.get("parties") or [],
            "mid": f.get("mid") or "",
            "locator": f.get("locator") or "",
            "evidence_no": f.get("evidence_no") or "",
            "evidence_status": f.get("evidence_status") or "",
        })
    parties = {}
    for p in cf.get("parties") or []:
        parties[p.get("pid")] = p.get("name") or p.get("pid")
    mats = {}
    for m in cf.get("materials") or []:
        mats[m.get("mid")] = m.get("name") or m.get("mid")
    return {
        "case": cf.get("case") or {},
        "domain_label": domain_label,
        "parties": parties,
        "materials": mats,
        "facts": facts,
        "claims": cf.get("claims") or [],
        "issues": cf.get("issues") or [],
        "relations": cf.get("relations") or [],
        "uncertainties": cf.get("uncertainties") or [],
        "decisions": decisions or {},
        "vector_dups": (vex or {}).get("dups") or [],
        "vector_issues": (vex or {}).get("issues") or {},
        "case_id": cf.get("case_id"),
        "etype_labels": ETYPE,
    }, facts


TPL = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 案件看板</title>
<style>

:root{--paper:#e4d8bd;--paper2:#efe5cd;--card:#fcf7ea;--card2:#f4ecd7;--ink:#20190f;--muted:#655741;--muted2:#84755a;
  --line:#cdbb96;--line2:#b6a172;--accent:#a02a18;--accent-dark:#7a1a0c;--accent-soft:#f3e1d1;--accent2:#1f4a3f;--jade-soft:#e4ede5;
  --warn:#8a5610;--warn-soft:#f6ecd4;
  --sans:"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif;
  --serif:"Songti SC","STSong","Noto Serif CJK SC","Source Han Serif SC","SimSun",serif;
  --kai:"Kaiti SC","STKaiti","KaiTi","AR PL UKai CN",var(--serif);
  --fang:"STFangsong","FangSong","FangSong_GB2312",var(--serif)}
*{box-sizing:border-box}
body{margin:0;font:14px/1.75 var(--sans);background-color:var(--paper);color:var(--ink);
  background-image:radial-gradient(900px 320px at 50% -120px,rgba(160,42,24,.07),transparent 72%)}
header{position:sticky;top:0;z-index:5;background:var(--card);border-bottom:3px double var(--line2);padding:14px 24px 0}
header h1{font:700 22px/1.2 var(--serif);margin:0 0 4px;letter-spacing:.1em}
header .sub{font:12px/1.5 var(--kai);color:var(--muted);letter-spacing:.1em}
nav{display:flex;gap:2px;flex-wrap:wrap;margin-top:10px;background:transparent;border-radius:0;padding:0;width:max-content;max-width:100%;
  border-bottom:1px solid var(--line2)}
nav button{font:600 14px/1.1 var(--kai);letter-spacing:.08em;padding:9px 13px 8px;border:none;border-bottom:2px solid transparent;border-radius:0;
  background:transparent;color:var(--muted);cursor:pointer;transition:all .15s;margin-bottom:-1px}
nav button:hover{color:var(--ink);background:transparent;border-bottom-color:var(--line2)}
nav button.on{background:transparent;color:var(--accent);border-bottom-color:var(--accent);box-shadow:none}
main{max-width:1180px;margin:20px auto;padding:0 20px 60px}
.pane{display:none}.pane.on{display:block}
.card{background:var(--card);border:1px solid var(--line);border-top:3px double var(--line2);border-radius:3px;padding:18px 20px;margin-bottom:14px;
  box-shadow:0 1px 0 rgba(70,50,20,.05)}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
input,select,textarea{font:inherit;font-size:13px;padding:7px 10px;border:1px solid var(--line2);border-radius:3px;background:#fffcf2;color:var(--ink);outline:none}
input:focus,select:focus,textarea:focus{border-color:var(--accent);box-shadow:0 0 0 2px rgba(160,42,24,.14)}
input.grow{flex:1;min-width:180px}
button.btn{font:inherit;font-size:13px;font-weight:600;letter-spacing:.05em;padding:7px 14px;border-radius:3px;border:1px solid var(--accent);background:var(--accent);color:#fffdf2;cursor:pointer}
button.btn:hover{background:var(--accent-dark)}
button.ghost{background:transparent;color:var(--ink);border-color:var(--line2)}
button.ghost:hover{border-color:var(--accent);color:var(--accent)}
button.mini{font-size:12px;padding:3px 9px;border-radius:2px}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:9px 8px;text-align:left;vertical-align:top}
th{color:#5b4e3a;font-weight:600;font-size:12px;letter-spacing:.13em;position:sticky;top:0;background:var(--card2);z-index:2;border-bottom:2px solid var(--line2)}
tr.fact{cursor:pointer}tr.fact:hover td{background:#fdf8ea}tr.fact.sel td{background:var(--accent-soft)}
.tag{display:inline-block;font-size:11px;padding:1px 7px;border:1px solid var(--line2);border-radius:2px;color:#5b4e3a;margin-right:4px;background:var(--card2);letter-spacing:.04em}
.tag.k{color:var(--accent);border-color:#d8a898;background:var(--accent-soft)}
.tag.w{color:var(--warn);border-color:#dcc28d;background:var(--warn-soft)}
.tag.g{color:var(--accent2);border-color:#a9c6b6;background:var(--jade-soft)}
.content{color:#2a2318;max-width:44em;white-space:pre-wrap}
.muted{color:var(--muted);font-size:12px}
.srcbox{background:#fffcf0;border:1px solid var(--line2);border-left:3px solid var(--line2);border-radius:2px;padding:14px 16px;margin-top:10px;
  font-family:var(--fang);font-size:14.5px;line-height:1.95;white-space:pre-wrap;max-height:420px;overflow:auto}
mark{background:#f2d98b;padding:0 3px;border-radius:1px}
.tl{position:relative;margin-left:8px;padding-left:28px;border-left:2px solid var(--accent)}
.tl .ev{position:relative;margin:0 0 16px;cursor:pointer;padding:2px 0}
.tl .ev:before{content:"";position:absolute;left:-34px;top:6px;width:10px;height:10px;border-radius:1px;background:var(--accent);box-shadow:0 0 0 3px var(--card)}
.tl .ev:hover{opacity:.85}
.tl .d{font:600 12.5px/1.5 var(--serif);color:var(--accent);font-variant-numeric:tabular-nums;letter-spacing:.02em}
.tl .t{font-weight:600;font-size:14px}
.tl .c{font-size:12px;color:var(--muted);margin-top:2px}
.grid{display:grid;gap:12px}
@media(min-width:900px){.g2{grid-template-columns:1fr 1fr}}
.issue{border:1px solid var(--line);border-top:2px solid var(--line2);border-radius:2px;padding:12px 14px;background:#fffdf4}
.issue h4{margin:0 0 8px;font:700 15px/1.4 var(--serif);letter-spacing:.06em}
.issue .lab{font-size:11px;color:var(--muted);margin-top:6px;letter-spacing:.08em}
.graphwrap{overflow:auto;background:#fffdf5;border:1px solid var(--line2);border-radius:2px}
svg text{font-family:"Noto Serif CJK SC","Songti SC",serif}
.bar{height:14px;background:var(--accent);border-radius:1px;display:inline-block;vertical-align:middle}
.mini-note{border-left:3px solid var(--warn);background:var(--warn-soft);padding:8px 10px;font-size:12px;border-radius:2px;margin-top:8px}
.card h3{margin:14px 0 8px;font:600 13px/1.5 var(--kai);color:var(--muted);letter-spacing:.16em}
.lanes{display:grid;gap:10px;overflow-x:auto;padding-bottom:4px}
.lane{background:var(--card);border:1px solid var(--line);border-top:3px double var(--line2);border-radius:3px;padding:10px 12px;min-width:220px}
.lane h4{margin:0 0 8px;font:700 13px/1.4 var(--kai);letter-spacing:.1em;color:var(--muted);border-bottom:1px solid var(--line);padding-bottom:6px}
.lane .ev2{border-left:2px solid var(--accent);padding:2px 0 2px 9px;margin-bottom:9px;cursor:pointer}
.lane .ev2:hover{opacity:.8}
.lane .ev2 .d{font:600 11.5px/1.4 var(--serif);color:var(--accent)}
.lane .ev2 .t{font-size:12.5px;font-weight:600}
.lane .ev2 .c{font-size:11.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mx{border:1px solid var(--line);border-top:2px solid var(--line2);border-radius:2px;padding:12px 14px;margin-bottom:12px;background:#fffdf4}
.mx h4{margin:0 0 8px;font:700 14px/1.4 var(--serif)}
.mx table{margin-top:0}
main ::-webkit-scrollbar{width:10px;height:10px}
main ::-webkit-scrollbar-thumb{background:#bfa97c;border-radius:5px;border:2px solid transparent;background-clip:content-box}
main ::-webkit-scrollbar-track{background:#efe5cf;border-radius:5px}
@media print{header{position:static}nav,.noprint{display:none!important}body{background:#fff}.card{box-shadow:none;break-inside:avoid}}
</style></head>
<body>
<header>
  <h1 id="ttl"></h1>
  <div class="sub" id="sub"></div>
  <nav id="nav">
    <button data-p="facts" class="on">事实经过</button>
    <button data-p="timeline">时间线</button>
    <button data-p="tlsum">时间轴图</button>
    <button data-p="matrix">对照矩阵</button>
    <button data-p="issues">争点对照</button>
    <button data-p="relations">法律关系</button>
    <button data-p="evidence">证据</button>
    <button data-p="dups">疑似重复 <span id="dupN"></span></button>
    <button data-p="review">待审 <span id="revN"></span></button>
    <button data-p="stats">统计</button>
  </nav>
</header>
<main>
<section class="pane on" id="p-facts">
  <div class="card noprint">
    <div class="row">
      <input id="q" class="grow" placeholder="搜索日期 / 事项 / 内容 / 证据编号">
      <select id="fp"><option value="">全部主体</option></select>
      <select id="fe"><option value="">全部类型</option></select>
      <label class="muted"><input type="checkbox" id="fk"> 只看关键事实</label>
      <button class="btn" onclick="window.print()">打印</button>
      <button class="btn ghost" onclick="exportCf()">导出底稿 JSON</button>
    </div>
  </div>
  <div class="card" style="overflow:auto">
    <table><thead><tr><th>#</th><th>日期</th><th>事项</th><th>主要内容（照录）</th><th>主体</th><th>出处</th></tr></thead>
    <tbody id="fb"></tbody></table>
    <div class="muted" id="fcount" style="margin-top:8px"></div>
  </div>
  <div class="card" id="srcCard" style="display:none">
    <h3 id="srcHead" style="margin:0 0 8px;font-size:14px"></h3>
    <div class="srcbox" id="srcBox"></div>
  </div>
</section>

<section class="pane" id="p-timeline">
  <div class="card"><div class="row"><span class="muted" id="tlHint"></span>
    <span class="grow"></span>
    <select id="tlLane"><option value="">单一时间轴</option><option value="etype">按事件类型分泳道</option><option value="mid">按材料分泳道</option><option value="party">按当事人分泳道</option></select></div></div>
  <div class="card"><div class="tl" id="tl"></div></div>
  <div id="lanes"></div>
</section>

<section class="pane" id="p-tlsum">
  <div class="card"><div class="row"><span class="muted" id="tlsumHint">正在加载时间轴摘要图…</span><span class="grow"></span><a class="btn ghost" id="tlsumOpen" target="_blank" style="display:none">↗ 新窗口看大图</a><a class="btn ghost" id="tlsumSrc" target="_blank" style="display:none">↗ 溯源索引</a></div></div>
  <div class="card" id="tlsumBox" style="text-align:center"></div>
</section>

<section class="pane" id="p-matrix">
  <div class="card"><p class="muted">同一件事各份材料怎么说：一行一份材料，照录原文，不一致的标出来，不替你择一。</p>
    <label class="muted"><input type="checkbox" id="mxAll"> 也显示只有单一材料来源的事实</label></div>
  <div id="mxBox"></div>
</section>

<section class="pane" id="p-issues">
  <div id="issuesBox"></div>
</section>

<section class="pane" id="p-relations">
  <div class="card"><div class="graphwrap" id="graph"></div><div class="muted" id="graphHint" style="margin-top:8px"></div></div>
  <div class="card" id="relCard" style="display:none"><h3 style="margin:0 0 6px;font-size:14px" id="relHead"></h3><div class="muted" id="relBody"></div></div>
</section>

<section class="pane" id="p-evidence">
  <div class="card" style="overflow:auto">
    <table><thead><tr><th>证据编号</th><th>证据名称</th><th>证明对象（照录）</th><th>对应事实</th><th>状态</th></tr></thead>
    <tbody id="evb"></tbody></table>
  </div>
</section>

<section class="pane" id="p-review">
  <div class="card"><p class="muted">以下由脚本自动核对，只提示不替你下结论；裁决可在页面里点选，随底稿导出。</p></div>
  <div id="revBox"></div>
</section>

<section class="pane" id="p-dups">
  <div class="card"><p class="muted">同一件事在不同材料里各抽了一条（按向量相似度 ≥ 0.80 或字面重叠挑出（召回优先），再按日期/数字是否一致分置信）。这里只做提示：点哪边「保留」，另一条就并进去 —— 原文不会丢，会存到保留那条的 merged 字段里，争点引用自动改指保留的那条。</p>
    <label class="muted"><input type="checkbox" id="dupLow" onchange="renderDups()"> 也看仅相似的（低置信）</label></div>
  <div id="dupBox"></div>
</section>

<section class="pane" id="p-stats">
  <div class="card" id="statsBox"></div>
</section>
</main>

<script>
const LV = __DATA__;
const MATS = __MATERIALS__;
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const norm = s => String(s || '').replace(/\s+/g, '');
const partyName = k => LV.parties[k] || k;
const partyList = ids => (ids || []).map(partyName).join('、');
const decisions = Object.assign({}, LV.decisions || {});
const CASE_ID = LV.case_id || (location.pathname.match(/\/cases\/(\d+)\//) || [])[1] || '';
const TOK = new URLSearchParams(location.search).get('token') || '';
function saveDecision(k, v) {
  if (!CASE_ID) return;
  try {
    fetch('../../decisions?token=' + encodeURIComponent(TOK), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({key: k, value: v})
    }).catch(() => {});
  } catch (e) {}
}

// ---- 导航 ----
document.querySelectorAll('#nav button').forEach(b => b.onclick = () => {
  document.querySelectorAll('#nav button').forEach(x => x.classList.toggle('on', x === b));
  document.querySelectorAll('.pane').forEach(p => p.classList.toggle('on', p.id === 'p-' + b.dataset.p));
});

// ---- 顶部 ----
$('ttl').textContent = (LV.case.title || '案件') + ' · 案件看板';
$('sub').textContent = '共 ' + LV.facts.length + ' 项事实 · ' + (LV.domain_label || '') + ' · 内部庭审准备材料，不对外提交';

// ---- 事实 ----
const fp = $('fp'), fe = $('fe');
Object.entries(LV.parties).forEach(([k, v]) => {
  const o = document.createElement('option'); o.value = k; o.textContent = v; fp.appendChild(o);
});
Object.entries(LV.etype_labels).forEach(([k, v]) => {
  const o = document.createElement('option'); o.value = k; o.textContent = v; fe.appendChild(o);
});

function rows() {
  const q = $('q').value.trim().toLowerCase(), pf = fp.value, ef = fe.value, ko = $('fk').checked;
  return LV.facts.filter(f => {
    if (pf && !(f.parties || []).includes(pf)) return false;
    if (ef && f.etype !== ef) return false;
    if (ko && !f.key) return false;
    if (!q) return true;
    return (f.date + ' ' + f.item + ' ' + f.content + ' ' + f.evidence_no + ' ' + f.locator).toLowerCase().includes(q);
  });
}
function renderFacts() {
  const rs = rows();
  $('fb').innerHTML = rs.map(f => {
    const k = f.key ? '<span class="tag k">关键</span>' : '';
    const cert = f.date_tag ? '<span class="tag w">' + esc(f.date_tag) + '</span>' : '';
    const noev = f.evidence_no ? '' : '<span class="tag w">待补出处</span>';
    return '<tr class="fact" data-fid="' + esc(f.fid) + '"><td>' + esc(f.fid) + '</td><td>' + esc(f.date_label) + ' ' + cert +
      '</td><td>' + k + esc(f.item) + '<div class="muted">' + esc(LV.etype_labels[f.etype] || '') + '</div></td>' +
      '<td class="content">' + esc(f.content) + '</td><td>' + esc(partyList(f.parties)) +
      '</td><td>' + noev + esc(f.evidence_no || '') + '<div class="muted">' + esc(f.locator || '') + '</div></td></tr>';
  }).join('') || '<tr><td colspan="6" class="muted">没有符合条件的事实</td></tr>';
  $('fcount').textContent = '显示 ' + rs.length + ' / ' + LV.facts.length + ' 项';
  document.querySelectorAll('#fb tr.fact').forEach(tr => tr.onclick = () => showSrc(tr.dataset.fid));
}
function showSrc(fid) {
  const f = LV.facts.find(x => x.fid === fid); if (!f) return;
  document.querySelectorAll('#fb tr.fact').forEach(t => t.classList.toggle('sel', t.dataset.fid === fid));
  const mt = MATS[f.mid] || MATS[Object.keys(MATS)[0]] || {name: '(无材料原文)', text: ''};
  const idx = norm(mt.text).indexOf(norm(f.content).slice(0, Math.min(30, norm(f.content).length)));
  let box = '';
  if (norm(f.content) && idx >= 0 && mt.text) {
    // 在原文本里找近似片段（忽略空白差异）
    let pos = 0, start = -1;
    const target = norm(f.content).slice(0, 40);
    for (let i = 0; i <= mt.text.length; i++) {
      if (norm(mt.text.slice(i, i + 600)).startsWith(target)) { start = i; break; }
    }
    if (start >= 0) {
      const len = f.content.length + 5;
      box = esc(mt.text.slice(Math.max(0, start - 120), start)) + '<mark>' + esc(mt.text.slice(start, start + len)) + '</mark>' + esc(mt.text.slice(start + len, start + len + 160));
    } else box = esc(mt.text.slice(0, 900));
  } else box = esc(mt.text.slice(0, 900)) || '<span class="muted">（材料原文未上传或不可见）</span>';
  $('srcHead').textContent = f.fid + ' · ' + f.item + ' · 出处：' + (mt.name || '') + ' ' + (f.locator || '');
  $('srcBox').innerHTML = box;
  $('srcCard').style.display = '';
  $('srcCard').scrollIntoView({behavior: 'smooth', block: 'nearest'});
}
$('q').oninput = renderFacts; fp.onchange = renderFacts; fe.onchange = renderFacts; $('fk').onchange = renderFacts;
renderFacts();

// ---- 时间线（单一时间轴 / 分泳道） ----
const padD = d => { d = String(d || ''); if (/^\d{4}$/.test(d)) return d + '-12-31'; if (/^\d{4}-\d{2}$/.test(d)) return d + '-31'; return d; };
function renderTimeline() {
  const mode = ($('tlLane') || {}).value || '';
  const dkey = f => (f.date ? padD(f.date) : '9999-12-31') + '|' + (f.fid || '');
  const fs = LV.facts.slice().sort((a, b) => dkey(a).localeCompare(dkey(b)));
  if (!mode) {
    $('lanes').innerHTML = ''; $('tl').style.display = '';
    const nod = fs.filter(f => !f.date).length;
    $('tlHint').textContent = '按日期排序，共 ' + fs.length + ' 项' + (nod ? '（其中 ' + nod + ' 项未载明日期，排在最后）' : '') + '；点任一事件看原文出处。';
    $('tl').innerHTML = fs.map(f =>
      '<div class="ev" onclick="showSrcAndGo(\'' + esc(f.fid) + '\')"><div class="d">' + esc(f.date_label || '未载明') + ' · ' + esc(f.fid) + '</div>' +
      '<div class="t">' + esc(f.item) + '</div><div class="c">' + esc(f.content).slice(0, 120) + '</div></div>').join('') ||
      '<div class="muted">暂无事实</div>';
    return;
  }
  $('tl').style.display = 'none';
  const lanes = {};
  fs.forEach(f => {
    let keys = [];
    if (mode === 'etype') keys = [LV.etype_labels[f.etype] || '其他'];
    else if (mode === 'mid') keys = [LV.materials[f.mid] || '（未指向材料）'];
    else if (mode === 'party') keys = (f.parties || []).map(partyName);
    if (!keys.length) keys = ['（未标主体）'];
    keys.forEach(k => { (lanes[k] = lanes[k] || []).push(f); });
  });
  const names = Object.keys(lanes);
  $('tlHint').textContent = '分泳道视图：' + names.length + ' 条泳道，每条按日期排；点事件看原文出处。';
  $('lanes').innerHTML = names.length ? '<div class="lanes" style="grid-template-columns:repeat(' + Math.min(names.length, 4) + ',minmax(220px,1fr))">' +
    names.map(k => '<div class="lane"><h4>' + esc(k) + '（' + lanes[k].length + '）</h4>' +
      lanes[k].map(f => '<div class="ev2" onclick="showSrcAndGo(\'' + esc(f.fid) + '\')"><div class="d">' + esc(f.date_label || '未载明') + ' · ' + esc(f.fid) + '</div>' +
        '<div class="t">' + esc(f.item) + '</div><div class="c">' + esc(f.content).slice(0, 60) + '</div></div>').join('') + '</div>').join('') + '</div>'
    : '<div class="card muted">暂无事实</div>';
}
if ($('tlLane')) $('tlLane').onchange = renderTimeline;
function showSrcAndGo(fid) {
  document.querySelector('#nav button[data-p="facts"]').click();
  showSrc(fid);
  document.querySelectorAll('#fb tr.fact').forEach(t => { if (t.dataset.fid === fid) t.scrollIntoView({block: 'center'}); });
}
renderTimeline();

// ---- 对照矩阵：同一件事各份材料怎么说 ----
function renderMatrix() {
  const key = s => String(s || '').replace(/[\s，。；、,.：:「」『』（）()“”\"']/g, '');
  const groups = {};
  LV.facts.forEach(f => {
    const k = key(f.item) || key(f.content).slice(0, 12) || ('__' + f.fid);
    (groups[k] = groups[k] || []).push(f);
  });
  const showAll = $('mxAll').checked;
  const cards = [];
  Object.values(groups).forEach(rows => {
    const mids = new Set(rows.map(r => r.mid || ''));
    if (!showAll && (rows.length < 2 || mids.size < 2)) return;
    rows.sort((a, b) => String(a.date || '').localeCompare(String(b.date || '')));
    const dates = new Set(rows.map(r => r.date || '').filter(Boolean));
    const conts = new Set(rows.map(r => key(r.content).slice(0, 60)));
    const flags = [];
    if (dates.size > 1) flags.push('<span class="tag w">日期不一致</span>');
    if (conts.size > 1) flags.push('<span class="tag w">表述不一致</span>');
    if (!flags.length) flags.push('<span class="tag g">各份一致</span>');
    cards.push('<div class="mx"><h4>' + esc(rows[0].item || '（未命名事项）') + ' ' + flags.join(' ') +
      ' <span class="muted">' + rows.length + ' 条记载</span></h4>' +
      '<table><thead><tr><th>材料</th><th>日期</th><th>主要内容（照录）</th><th>出处 / 事实号</th></tr></thead><tbody>' +
      rows.map(f => '<tr class="fact" data-fid="' + esc(f.fid) + '"><td>' + esc(LV.materials[f.mid] || f.mid || '—') + '</td><td>' + esc(f.date_label) +
        '</td><td class="content">' + esc(f.content) + '</td><td>' + esc(f.evidence_no || '') + '<div class="muted">' + esc(f.locator || '') + ' · ' + esc(f.fid) + '</div></td></tr>').join('') +
      '</tbody></table></div>');
  });
  $('mxBox').innerHTML = cards.join('') || '<div class="card muted">没有多份材料就同一事项的记载（勾上上面的选项可看全部事实）。</div>';
  document.querySelectorAll('#mxBox tr.fact').forEach(tr => tr.onclick = () => showSrc(tr.dataset.fid));
}
if ($('mxAll')) $('mxAll').onchange = renderMatrix;
renderMatrix();

// ---- 争点对照 ----
function renderIssues() {
  const iss = LV.issues || [], cl = LV.claims || [];
  const clHtml = cl.length ? '<div class="card"><h3 style="margin:0 0 8px;font-size:15px">诉讼请求 / 主张</h3>' +
    cl.map(c => '<div style="margin-bottom:8px"><span class="tag">' + esc(partyName(c.by)) + '</span>' + esc(c.text) +
      (c.basis ? '<div class="muted">依据：' + esc(c.basis) + '</div>' : '') + '</div>').join('') + '</div>' : '';
  const isHtml = iss.length ? iss.map(i =>
    '<div class="issue" style="margin-bottom:12px' + (i.decisive ? ';border-left:4px solid #7a1a0c;background:#fdf1ec' : '') + '"><h4>' + esc(i.iid || '') + ' ' + esc(i.title || '') +
    (i.decisive ? ' <span class="tag k">决定性要件</span>' : '') + '</h4>' +
    (i.requirement ? '<div class="lab">要件</div><div>' + esc(i.requirement) + '</div>' : '') +
    '<div class="lab">主张</div><div>' + esc(i.claim || '—') + '</div>' +
    '<div class="lab">对方抗辩</div><div>' + esc(i.counter || '—') + '</div>' +
    '<div class="lab">待证 / 审查要点</div><div>' + esc(i.focus || '—') + '</div>' +
    '<div class="lab">关联事实</div><div>' + ((i.fact_fids || []).map(x => '<span class="tag">' + esc(x) + '</span>').join('') || '—') + '</div></div>').join('')
    : '<div class="card muted">底稿里还没有 issues（争点）。可先在「事实抽取」里重跑模型，或在法墨工作台编辑底稿补上。</div>';
  $('issuesBox').innerHTML = clHtml + '<div class="card">' + isHtml + '</div>';
}
renderIssues();

// ---- 法律关系图 ----
function renderGraph() {
  const rels = LV.relations || [];
  if (!rels.length) { $('graph').innerHTML = '<div class="muted" style="padding:16px">底稿里还没有 relations（法律关系），可在工作台「争点 · 关系」页补，或点「AI 提炼争点与关系」。</div>'; $('graphHint').textContent = ''; return; }
  if (LV.graph_svg) {
    $('graph').innerHTML = LV.graph_svg;
    $('graphHint').textContent = '共 ' + rels.length + ' 条关系；点连线看依据。';
    return;
  }
  const ids = Object.keys(LV.parties);
  rels.forEach(r => { if (r.from && !ids.includes(r.from)) ids.push(r.from); if (r.to && !ids.includes(r.to)) ids.push(r.to); });
  const W = 900, H = Math.max(360, 220 + ids.length * 30), cx = W / 2, cy = H / 2, R = Math.min(220, 70 + ids.length * 22);
  const pos = {};
  ids.forEach((id, i) => { const a = -Math.PI / 2 + i * 2 * Math.PI / ids.length; pos[id] = {x: cx + R * Math.cos(a), y: cy + R * Math.sin(a)}; });
  let svg = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '">';
  rels.forEach(r => {
    const a = pos[r.from], b = pos[r.to]; if (!a || !b) return;
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 - 18;
    const same = r.from === r.to;
    const d = same ? 'M' + a.x + ' ' + (a.y - 20) + ' C' + (a.x + 90) + ' ' + (a.y - 90) + ' ' + (a.x - 90) + ' ' + (a.y - 90) + ' ' + (a.x - 2) + ' ' + (a.y - 20)
                   : 'M' + a.x + ' ' + a.y + ' L' + b.x + ' ' + b.y;
    svg += '<path d="' + d + '" stroke="' + (same ? '#1f4d3a' : '#9a1c1c') + '" stroke-width="1.8" fill="none" marker-end="url(#ar)" style="cursor:pointer" onclick="showRel(\'' + esc(r.rid || '') + '\')"/>';
    svg += '<text x="' + mx + '" y="' + my + '" font-size="12" text-anchor="middle" fill="#333">' + esc(r.kind || '') + (r.object ? '·' + esc(r.object) : '') + '</text>';
  });
  ids.forEach(id => {
    const p = pos[id];
    svg += '<circle cx="' + p.x + '" cy="' + p.y + '" r="26" fill="#fff" stroke="#1a1a1a" stroke-width="1.5"/>';
    svg += '<text x="' + p.x + '" y="' + (p.y + 4) + '" font-size="12" text-anchor="middle">' + esc((LV.parties[id] || id).slice(0, 6)) + '</text>';
  });
  svg += '<defs><marker id="ar" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L7,3 L0,6 z" fill="#666"/></marker></defs></svg>';
  $('graph').innerHTML = svg;
  $('graphHint').textContent = '共 ' + rels.length + ' 条关系；点连线看依据。';
}
function showRel(rid) {
  const r = (LV.relations || []).find(x => x.rid === rid); if (!r) return;
  $('relHead').textContent = r.rid + ' · ' + partyName(r.from) + ' → ' + partyName(r.to) + ' · ' + (r.kind || '');
  $('relBody').innerHTML = '标的：' + esc(r.object || '—') + '<br>依据：' + esc(r.basis || '—') + '<br>关联事实：' + esc(r.fact_fid || '—');
  $('relCard').style.display = '';
}
renderGraph();

// ---- 时间轴摘要图（build 目录里的 时间轴-摘要.png，和看板同目录）----
(function(){
  const tk = new URLSearchParams(location.search).get('token') || '';
  const q = 'inline=1' + (tk ? '&token=' + encodeURIComponent(tk) : '');
  const base = '时间轴-摘要.png?' + q;
  const box = $('tlsumBox'), hint = $('tlsumHint');
  const img = new Image();
  img.alt = '时间轴摘要图';
  img.style.cssText = 'max-width:100%;height:auto;border:1px solid var(--line);border-radius:3px;background:#fff;cursor:zoom-in';
  img.onload = () => {
    hint.textContent = '时间轴摘要图 · 由底稿事实生成（点图看大图；节点明细见「时间轴-溯源索引.docx」）';
    box.appendChild(img);
    const op = $('tlsumOpen'); op.href = base; op.style.display = '';
    const sr = $('tlsumSrc'); sr.href = encodeURIComponent('时间轴-溯源索引.docx') + '?token=' + encodeURIComponent(tk); sr.style.display = '';
    img.onclick = () => window.open(base, '_blank');
  };
  img.onerror = () => {
    hint.textContent = '这次生成的产物里没有「时间轴摘要图」——在文书列表勾上「时间轴摘要图」重新生成即可（旧版本生成的不含此图）。';
    box.innerHTML = '<div class="muted" style="padding:26px 8px">暂无图片</div>';
  };
  img.src = base;
})();

// ---- 证据 ----
function renderEvidence() {
  const map = {};
  LV.facts.forEach(f => {
    if (!f.evidence_no) return;
    const k = f.evidence_no;
    map[k] = map[k] || {no: k, names: new Set(), proofs: [], fids: [], status: new Set()};
    const mn = LV.materials[f.mid] || '';
    if (mn) map[k].names.add(mn);
    map[k].proofs.push(f.item + '：' + String(f.content).slice(0, 80));
    map[k].fids.push(f.fid);
    if (f.evidence_status) map[k].status.add(f.evidence_status);
  });
  const list = Object.values(map).sort((a, b) => a.no.localeCompare(b.no, 'zh'));
  $('evb').innerHTML = list.map(e =>
    '<tr><td>' + esc(e.no) + '</td><td>' + esc([...e.names].join('、') || '—') + '</td><td>' + esc(e.proofs.join('\n')) +
    '</td><td>' + esc(e.fids.join(' ')) + '</td><td>' + esc([...e.status].join('、')) + '</td></tr>').join('') ||
    '<tr><td colspan="5" class="muted">还没有带证据编号的事实</td></tr>';
}
renderEvidence();

// ---- 待审 ----
function buildReview() {
  const out = [];
  LV.facts.forEach(f => {
    if (!f.evidence_no) out.push({t: '无证据编号', fid: f.fid, d: '事实「' + f.item + '」没有填证据编号，引用时需人工补出处。'});
    if (f.date_certainty && f.date_certainty !== 'day') out.push({t: '日期精度：' + (f.date_tag || f.date_certainty), fid: f.fid, d: '事实「' + f.item + '」的日期只到 ' + f.date_label + '，可与材料核对。'});
    if (!f.mid) out.push({t: '无材料出处', fid: f.fid, d: '事实「' + f.item + '」未指向具体材料。'});
    if (f.quote_ok === false) out.push({t: '照录未匹配原文', fid: f.fid, d: '事实「' + f.item + '」的照录内容未能在材料原文里逐字对上，请核对。'});
  });
  const seen = {};
  LV.facts.forEach(f => {
    const k = (f.date || '') + '|' + u(f.item);
    if (seen[k]) out.push({t: '疑似重复', fid: f.fid, d: '与 ' + seen[k] + ' 同日同事项：「' + f.item + '」'});
    else seen[k] = f.fid;
  });
  (LV.issues || []).forEach(i => {
    (i.fact_fids || []).forEach(x => { if (!LV.facts.find(f => f.fid === x)) out.push({t: '争点引用失效', fid: x, d: '争点「' + (i.title || '') + '」引用了不存在的事实 ' + x}); });
  });
  return out;
}
function u(s) { return String(s || '').replace(/[\s，。；、,.「」『』"']/g, ''); }
function renderReview() {
  const items = buildReview();
  $('revN').textContent = items.length ? '(' + items.length + ')' : '';
  $('revBox').innerHTML = items.map((x, i) =>
    '<div class="card" style="padding:10px 14px"><span class="tag w">' + esc(x.t) + '</span><b>' + esc(x.fid) + '</b> ' + esc(x.d) +
    '<div class="noprint" style="margin-top:6px">' + ['确认', '存疑', '待补'].map(v =>
      '<button class="ghost mini" onclick="dec(\'' + esc(x.fid) + '\',' + i + ',\'' + v + '\',this,\'' + esc(x.t) + '\')">' + v + '</button>').join(' ') +
    '<span class="muted" id="dec' + i + '">' + (decisions[x.fid + '#' + x.t] ? '已标：' + esc(decisions[x.fid + '#' + x.t]) : '') + '</span></div></div>').join('') ||
    '<div class="card ok muted">自动核对没有发现待审项。</div>';
}
function dec(fid, i, v, btn, t) { const k = fid + '#' + (t || i); decisions[k] = v; $('dec' + i).textContent = '已标：' + v; saveDecision(k, v); }
// ---- 疑似重复（人工确认合并）----
function mergeDup(keep, drop) {
  if (!CASE_ID) { alert('缺少案件编号，无法合并'); return; }
  fetch('../../vectors/merge?token=' + encodeURIComponent(TOK), {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({keep: keep, drop: drop})
  }).then(r => r.json()).then(j => {
    if (j && j.ok) { location.reload(); } else { alert('合并失败：' + JSON.stringify(j).slice(0, 200)); }
  }).catch(e => alert('合并失败：' + e));
}
function renderDups() {
  const all = LV.vector_dups || [];
  const showLow = $('dupLow') && $('dupLow').checked;
  // 有模型判定时：默认只显示「同一事实」或「未判定」；判为不同/低置信的收进复选框
  const pairs = all.filter(p => showLow || (p.same !== false && p.conf !== 'low'));
  $('dupN').textContent = all.length ? '(' + all.length + ')' : '';
  if (!all.length) {
    $('dupBox').innerHTML = '<div class="card muted">没有发现疑似重复的事实（阈值 0.80）。</div>';
    return;
  }
  const CONF = {high: '高度疑似重复（日期相同、数字一致）', mid: '疑似重复（日期一致或缺日期）', low: '仅相似（日期或数字不同，谨慎）'};
  const fmap = {}; LV.facts.forEach(f => fmap[f.fid] = f);
  if (!pairs.length) {
    $('dupBox').innerHTML = '<div class="card muted">勾上「也看仅相似的」可查看低置信的 ' + all.length + ' 对。</div>';
    return;
  }
  $('dupBox').innerHTML = pairs.map((p, i) => {
    const a = fmap[p.a] || {}, b = fmap[p.b] || {};
    const canMerge = p.same !== false;
    const side = (f, fid) => '<div class="issue" style="flex:1;min-width:280px"><h4>' + esc(fid) + ' ' + esc(f.item || '') + '</h4>'
      + '<div class="muted">' + esc(f.date || '日期未载明') + ' · ' + esc(f.mid || '') + ' · ' + esc(f.locator || '') + '</div>'
      + '<div style="margin-top:6px">' + esc(f.content || '') + '</div>'
      + (canMerge ? '<div style="margin-top:8px"><button class="btn" onclick="mergeDup(\'' + fid + '\',\'' + (fid === p.a ? p.b : p.a) + '\')">保留这条，合并另一条</button></div>' : '')
      + '</div>';
    const tag = p.conf === 'high' ? '<span class="tag k">' + esc(CONF.high) + '</span>'
      : p.conf === 'mid' ? '<span class="tag w">' + esc(CONF.mid) + '</span>'
      : '<span class="muted">' + esc(CONF.low) + '</span>';
    const verdict = p.same === true ? '<span class="tag k">模型判定：同一事实</span> ' + esc(p.why || '')
      : p.same === false ? '<span class="tag w">模型判定：不同</span> ' + esc(p.why || '')
      : '<span class="muted">未判定</span>';
    return '<div class="card"><div style="margin-bottom:8px">' + verdict + '</div>'
      + '<div class="muted" style="margin-bottom:8px">' + tag + ' 相似度 ' + Number(p.score).toFixed(3) + '</div>'
      + '<div class="row" style="align-items:stretch">' + side(a, p.a) + side(b, p.b) + '</div></div>';
  }).join('');
}
renderDups();
renderReview();

// ---- 统计 ----
function renderStats() {
  const byType = {}, byParty = {};
  LV.facts.forEach(f => {
    byType[f.etype || 'other'] = (byType[f.etype || 'other'] || 0) + 1;
    (f.parties || []).forEach(p => { byParty[p] = (byParty[p] || 0) + 1; });
  });
  const maxT = Math.max(1, ...Object.values(byType));
  const bars = Object.entries(byType).sort((a, b) => b[1] - a[1]).map(([k, n]) =>
    '<div style="margin-bottom:6px"><span style="display:inline-block;width:88px;font-size:12px">' + esc(LV.etype_labels[k] || k) + '</span>' +
    '<span class="bar" style="width:' + Math.round(360 * n / maxT) + 'px"></span> <span class="muted">' + n + '</span></div>').join('');
  const withEv = LV.facts.filter(f => f.evidence_no).length;
  const withMid = LV.facts.filter(f => f.mid).length;
  const amt = LV.facts.filter(f => typeof f.amount === 'number' && !isNaN(f.amount)).reduce((s, f) => s + f.amount, 0);
  $('statsBox').innerHTML =
    '<h3 style="margin:0 0 10px;font-size:15px">事件类型分布</h3>' + (bars || '<span class="muted">暂无</span>') +
    '<h3 style="margin:16px 0 8px;font-size:15px">覆盖度</h3>' +
    '<div class="muted">事实 ' + LV.facts.length + ' 项 · 带证据编号 ' + withEv + ' 项（' + Math.round(100 * withEv / Math.max(1, LV.facts.length)) + '%）· 指向材料 ' + withMid + ' 项' +
    (amt ? ' · 原文载明金额合计（元）：' + amt.toLocaleString() : '') + '</div>' +
    '<h3 style="margin:16px 0 8px;font-size:15px">按主体</h3>' +
    Object.entries(byParty).map(([k, n]) => '<span class="tag">' + esc(partyName(k)) + ' ' + n + '</span>').join(' ') +
    ((LV.uncertainties || []).length ? '<h3 style="margin:16px 0 8px;font-size:15px">抽取时标注的不确定</h3>' + LV.uncertainties.map(x => '<div class="mini-note">' + esc(x) + '</div>').join('') : '');
}
renderStats();

// ---- 导出 ----
function exportCf() {
  const out = JSON.parse(JSON.stringify(LV));
  out.decisions = decisions;
  out.exported_at = new Date().toISOString();
  const blob = new Blob([JSON.stringify(out, null, 2)], {type: 'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = (LV.case.title || 'case') + '-看板导出.json';
  a.click();
}
</script>
</body></html>
"""


def build_html(cf, domain_label, materials_text, decisions=None, vex=None):
    """materials_text: {mid: {'name':..., 'text':...}}"""
    import graph as _graph
    data, _ = build_data(cf, domain_label, decisions, vex=vex)
    try:
        _lay = _graph.layout(cf.get("parties") or [], cf.get("relations") or [])
        data["graph_svg"] = _graph.svg(_lay, interactive=True)
    except Exception:
        data["graph_svg"] = ""
    mats_payload = {}
    # 只用 cf.materials 里出现的 mid；文本从 materials_text 取
    for m in cf.get("materials") or []:
        mid = m.get("mid")
        t = materials_text.get(mid) or {}
        mats_payload[mid] = {"name": m.get("name") or t.get("name") or mid,
                             "text": (t.get("text") or "")[:60000]}
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    mats_js = json.dumps(mats_payload, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape((cf.get("case") or {}).get("title", "案件"))
    return TPL.replace("__TITLE__", title).replace("__DATA__", payload).replace("__MATERIALS__", mats_js)
