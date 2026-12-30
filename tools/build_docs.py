#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lawdoc 固定模板生成器：证据目录 / 起诉状事实部分 / 时间轴 / 案件看板。

输入统一是案件目录下的 casefile.json（事实底稿，与上游大事记同一份）。
所有版式写死在这里（A4、上下 2.54cm、左右 3.0cm、宋体 12pt、行距 1.4、首行缩进 2 字）。
判断性内容（诉请、质证结论、当事人信息、落款日期）一律留空或标【待律师确认】。
"""
import html
import json
import os
import re

FONT_CN = "宋体"
FONT_EN = "Times New Roman"
BLANK = "＿＿＿＿＿＿"


# ---------- 公共 ----------

def load_case(case_dir):
    cf = json.load(open(os.path.join(case_dir, "casefile.json"), encoding="utf-8-sig"))
    ev = None
    p = os.path.join(case_dir, "evidence.json")
    if os.path.exists(p):
        ev = json.load(open(p, encoding="utf-8-sig"))
    return cf, ev


def _set_cn_font(run, size=24, bold=False, cn=FONT_CN, en=FONT_EN):
    """size 是 half-points：24 = 12pt。"""
    from docx.oxml.ns import qn
    from docx.shared import Pt
    run.font.name = en
    run.font.size = Pt(size / 2)
    run.font.bold = bold
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.append(rFonts)
    rFonts.set(qn("w:eastAsia"), cn)
    rFonts.set(qn("w:ascii"), en)
    rFonts.set(qn("w:hAnsi"), en)


def _new_doc():
    from docx import Document
    from docx.shared import Cm
    from docx.oxml.ns import qn
    doc = Document()
    for s in doc.sections:
        s.page_height, s.page_width = Cm(29.7), Cm(21.0)
        s.top_margin = s.bottom_margin = Cm(2.54)
        s.left_margin = s.right_margin = Cm(3.0)
    st = doc.styles["Normal"]
    st.font.name = FONT_EN
    st.font.size = None if False else st.font.size
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_CN)
    return doc


def _para(doc, text="", size=24, bold=False, indent_chars=0, align=None, space_after=0):
    from docx.shared import Pt
    p = doc.add_paragraph()
    if align == "center":
        p.alignment = 1
    elif align == "right":
        p.alignment = 2
    pf = p.paragraph_format
    pf.line_spacing = 1.4
    pf.space_after = Pt(space_after)
    if indent_chars:
        pf.first_line_indent = Pt(size / 2 * indent_chars)
    if text:
        r = p.add_run(text)
        _set_cn_font(r, size, bold)
    return p


def _cell(cell, text, size=21, bold=False):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.line_spacing = 1.2
    r = p.add_run(str("" if text is None else text))
    _set_cn_font(r, size, bold)


# ---------- ① 证据目录 ----------

def _evidence_items(cf, ev):
    """有 evidence.json 用它；否则从底稿的 materials + facts 机械派生（缺的字段留空，不编）。"""
    if ev and ev.get("items"):
        return ev["items"], ev.get("register") or {}
    items, seen = [], {}
    names = {m.get("mid"): m.get("name") for m in cf.get("materials") or []}
    for f in cf.get("facts") or []:
        no = f.get("evidence_no")
        if not no:
            continue
        if no not in seen:
            seen[no] = {"no": no, "name": names.get(f.get("mid")) or BLANK, "source": BLANK,
                        "form": BLANK, "pages": "", "span": "", "proof": []}
            items.append(seen[no])
        if f.get("item"):
            seen[no]["proof"].append(f["item"])
    for it in items:
        it["proof"] = "；".join(dict.fromkeys(it["proof"])) or BLANK
    return items, {}


def check_evidence(items, register):
    """法茉莉要求的三条硬校验：编号唯一、页数合计、空白计数。返回 (errors, warnings)。"""
    errs, warns = [], []
    nos = [str(x.get("no", "")) for x in items]
    if len(nos) != len(set(nos)):
        errs.append("证据编号重复：" + "、".join(sorted({n for n in nos if nos.count(n) > 1})))
    for x in items:
        if not x.get("proof") or x.get("proof") == BLANK:
            errs.append(f"{x.get('no')} 缺证明对象")
        if x.get("pages") in ("", None) or x.get("form") == BLANK or x.get("source") == BLANK:
            warns.append(f"{x.get('no')} 有字段留空（页数/来源/形式），提交前由律师补")
    total = register.get("total_pages")
    if total:
        try:
            s = sum(int(x["pages"]) for x in items if str(x.get("pages", "")).strip().isdigit())
            if s != int(total):
                errs.append(f"页数合计 {s} ≠ 声明总页数 {total}（证据册对不上）")
        except Exception as e:  # 页数写得不是数字
            warns.append(f"页数栏含非数字，无法对账：{e}")
    else:
        warns.append("未声明总页数（evidence.json register.total_pages），跳过三处「共N页」对账")
    return errs, warns


def build_evidence(case_dir, outdir):
    from docx.shared import Cm
    cf, ev = load_case(case_dir)
    items, register = _evidence_items(cf, ev)
    errs, warns = check_evidence(items, register)
    case = cf.get("case") or {}

    cols = [("序号", 1.0), ("证据编号", 1.6), ("证据名称", 3.6), ("来源", 2.2),
            ("形式", 1.4), ("页数", 1.0), ("册内页码", 1.4), ("证明对象", 3.0)]
    doc = _new_doc()
    _para(doc, (case.get("title") or "") + "　证据目录", size=32, bold=True, align="center", space_after=6)
    _para(doc, f"（提交人：{register.get('submitter', BLANK)}　提交日期：{BLANK}年{BLANK}月{BLANK}日）",
          size=21, align="center", space_after=8)
    t = doc.add_table(rows=1, cols=len(cols))
    t.style = "Table Grid"
    t.autofit = False
    for i, (name, w) in enumerate(cols):
        t.columns[i].width = Cm(w)
        _cell(t.rows[0].cells[i], name, size=21, bold=True)
    for idx, it in enumerate(items, 1):
        row = t.add_row().cells
        vals = [str(idx), it.get("no", ""), it.get("name", ""), it.get("source", ""),
                it.get("form", ""), it.get("pages", ""), it.get("span", ""), it.get("proof", "")]
        for i, v in enumerate(vals):
            _cell(row[i], v, size=20)
    n = len(items)
    total = register.get("total_pages") or BLANK
    _para(doc, f"本目录共列证据 {n} 项，计 {total} 页。", size=21, space_after=4)
    _para(doc, f"提交人（签名/盖章）：{BLANK}", size=21, align="right", space_after=2)
    _para(doc, f"{BLANK}年{BLANK}月{BLANK}日", size=21, align="right")
    _para(doc, "（本表由 lawdoc 固定模板生成：编号、页数、证明对象来自案件事实底稿；"
               "来源、形式、落款由律师核定后填写。）", size=18, space_after=0)
    p1 = os.path.join(outdir, "证据目录.docx")
    doc.save(p1)

    # Excel 母表
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    wb = Workbook()
    ws = wb.active
    ws.title = "证据目录"
    ws.append([c[0] for c in cols])
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for idx, it in enumerate(items, 1):
        ws.append([idx, it.get("no", ""), it.get("name", ""), it.get("source", ""), it.get("form", ""),
                   it.get("pages", ""), it.get("span", ""), it.get("proof", "")])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="center", wrap_text=True)
    widths = [6, 10, 30, 16, 10, 7, 10, 40]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = "A2"
    p2 = os.path.join(outdir, "证据目录母表.xlsx")
    wb.save(p2)
    return {"files": ["证据目录.docx", "证据目录母表.xlsx"],
            "errors": errs, "warnings": warns, "count": n}


# ---------- ② 起诉状事实部分 ----------

ORD = "一二三四五六七八九十"


def _cn_num(i):
    if i <= 10:
        return ORD[i - 1]
    if i < 20:
        return "十" + ORD[i - 11]
    return str(i)


def build_complaint(case_dir, outdir):
    cf, ev = load_case(case_dir)
    facts = cf.get("facts") or []
    case = cf.get("case") or {}
    parties = {p["pid"]: p for p in cf.get("parties") or []}
    errs, warns = [], []

    doc = _new_doc()
    _para(doc, "民事起诉状（事实部分·草稿）", size=36, bold=True, align="center", space_after=4)
    _para(doc, "原告：" + BLANK + "　被告：" + BLANK, size=24, space_after=2)
    _para(doc, "案由：" + BLANK, size=24, space_after=8)
    _para(doc, "事实与理由", size=28, bold=True, space_after=4)
    _para(doc, "（诉讼请求：由律师填写——金额、利息起算日与计算方式须逐个核定。）", size=21, space_after=6)

    n_anchor = 0
    for i, f in enumerate(facts, 1):
        d = f.get("date") or "（日期不详）"
        item = f.get("item") or ""
        content = f.get("content") or ""
        ev_no = f.get("evidence_no")
        loc = f.get("locator") or ""
        if ev_no:
            anchor = f"［{ev_no}{('·' + loc) if loc else ''}］"
            n_anchor += 1
        else:
            anchor = "［待补出处］"
            warns.append(f"{f.get('fid', i)}「{item}」无证据编号，已标［待补出处］")
        _para(doc, f"{_cn_num(i)}、{d}，{item}。{content}{anchor}", size=24, indent_chars=2, space_after=2)

    _para(doc, "", size=24)
    _para(doc, "（以上事实均照录案件事实底稿，未作法律定性；引用锚点为自动生成，"
               "每条可回底稿核对原文。）", size=20, space_after=6)
    _para(doc, "此致", size=24, space_after=0)
    _para(doc, BLANK + "人民法院", size=24, space_after=8)
    _para(doc, "具状人（签名/盖章）：" + BLANK, size=24, align="right", space_after=2)
    _para(doc, f"{BLANK}年{BLANK}月{BLANK}日", size=24, align="right")
    _para(doc, case.get("program") or "", size=18, align="right")

    # 占位符闸门：未替换的占位符数量写进警告
    full = "\n".join(p.text for p in doc.paragraphs)
    left = full.count(BLANK)
    if left:
        warns.append(f"正文残留 {left} 处待填空白（当事人/法院/落款），提交前由律师填")
    if "【待律师确认】" in full:
        warns.append("含【待律师确认】标记")

    p = os.path.join(outdir, "起诉状-事实部分.docx")
    doc.save(p)
    return {"files": ["起诉状-事实部分.docx"], "errors": errs, "warnings": warns,
            "anchors": n_anchor}


# ---------- ③ 时间轴 ----------

def _esc(s):
    return html.escape(str(s or ""), quote=True)


def _wrap(text, width_chars):
    out, cur, n = [], "", 0
    for ch in str(text or ""):
        w = 1 if ord(ch) < 128 else 2
        if n + w > width_chars * 2 and cur:
            out.append(cur)
            cur, n = "", 0
        cur += ch
        n += w
    if cur:
        out.append(cur)
    return out or [""]


def build_timeline(case_dir, outdir):
    cf, ev = load_case(case_dir)
    facts = cf.get("facts") or []
    case = cf.get("case") or {}
    W = 794  # A4 竖版 96dpi
    M = 48
    ROW_MIN = 62
    rows = []
    y = 0
    for f in facts:
        lines = _wrap(f.get("item", ""), 26)
        src = " ".join(x for x in [f.get("evidence_no") or "", f.get("locator") or ""] if x)
        src_lines = _wrap(src, 28) if src else []
        h = max(ROW_MIN, 26 * len(lines) + 20 * len(src_lines) + 34)
        rows.append({"y": y, "h": h, "f": f, "lines": lines, "src": src_lines})
        y += h
    H = M * 2 + 120 + y
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
             f'font-family="Noto Serif CJK SC, Songti SC, STSong, serif">',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{M}" y="{M + 26}" font-size="24" font-weight="700" fill="#111">'
             f'{_esc((case.get("title") or "") + " · 事实时间轴")}</text>',
             f'<text x="{M}" y="{M + 52}" font-size="13" fill="#666">'
             f'共 {len(facts)} 项 · 每条照录事实底稿，右下方为出处 · lawdoc 固定模板</text>']
    top = M + 90
    parts.append(f'<line x1="{M + 96}" y1="{top}" x2="{M + 96}" y2="{top + y + 10}" stroke="#9a1c1c" stroke-width="2"/>')
    for i, r in enumerate(rows):
        cy = top + r["y"]
        f = r["f"]
        d = str(f.get("date") or "")
        parts.append(f'<circle cx="{M + 96}" cy="{cy + 12}" r="5" fill="#9a1c1c"/>')
        parts.append(f'<text x="{M + 84}" y="{cy + 17}" font-size="14" fill="#9a1c1c" text-anchor="end">{_esc(d)}</text>')
        ty = cy + 18
        for ln in r["lines"]:
            parts.append(f'<text x="{M + 112}" y="{ty}" font-size="15" fill="#111">{_esc(ln)}</text>')
            ty += 26
        for ln in r["src"]:
            parts.append(f'<text x="{M + 112}" y="{ty}" font-size="11" fill="#777">{_esc(ln)}</text>')
            ty += 20
    parts.append("</svg>")
    p = os.path.join(outdir, "时间轴.svg")
    open(p, "w", encoding="utf-8").write("\n".join(parts) + "\n")
    return {"files": ["时间轴.svg"], "errors": [], "warnings": ["时间轴为工作底稿，不进证据册；随代理词提交时注明“仅供法庭参考”"]}


# ---------- ④ 案件看板 ----------

def build_board(case_dir, outdir):
    cf, ev = load_case(case_dir)
    facts = cf.get("facts") or []
    parties = {p["pid"]: p.get("name", p["pid"]) for p in cf.get("parties") or []}
    case = cf.get("case") or {}
    data = {
        "case": {"title": case.get("title", ""), "program": case.get("program", "")},
        "facts": [{"fid": f.get("fid"), "date": f.get("date"), "certainty": f.get("date_certainty"),
                   "item": f.get("item"), "content": f.get("content"), "parties": f.get("parties") or [],
                   "evidence_no": f.get("evidence_no"), "locator": f.get("locator"),
                   "evidence_status": f.get("evidence_status")} for f in facts],
        "parties": parties,
    }
    pj = os.path.join(outdir, "案件看板数据.json")
    with open(pj, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    tpl = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>__TITLE__ · 案件看板</title>
<style>
body{font-family:"Noto Serif CJK SC","Songti SC",serif;margin:24px;color:#1a1a1a;background:#fff}
h1{font-size:22px;margin:0 0 4px} .sub{color:#666;font-size:13px;margin-bottom:16px}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
input,select{font:inherit;padding:4px 8px;border:1px solid #bbb;border-radius:4px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border:1px solid #d0d0d0;padding:6px 8px;vertical-align:top;text-align:left}
th{background:#f4f4f4;position:sticky;top:0}
tr:hover td{background:#fafafa}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border:1px solid #9a1c1c;color:#9a1c1c;border-radius:10px}
.content{color:#444;max-width:46em}
</style></head><body>
<h1 id="t"></h1><div class="sub" id="s"></div>
<div class="bar"><input id="q" placeholder="搜索日期/事项/内容/证据"><select id="p"><option value="">全部主体</option></select></div>
<table><thead><tr><th>#</th><th>日期</th><th>事项</th><th>主要内容（照录）</th><th>主体</th><th>出处</th><th>证据状态</th></tr></thead><tbody id="b"></tbody></table>
<script>
const D=__DATA__;
document.getElementById('t').textContent=(D.case.title||'')+' · 案件看板';
document.getElementById('s').textContent='共 '+D.facts.length+' 项 · 每项照录底稿、可回原文 · 本看板为内部庭审准备材料，不对外提交';
const pb=document.getElementById('p');Object.entries(D.parties).forEach(([k,v])=>{const o=document.createElement('option');o.value=k;o.textContent=v;pb.appendChild(o)});
function render(){
 const q=document.getElementById('q').value.trim(), pf=document.getElementById('p').value;
 const rows=D.facts.filter(f=>{
   if(pf&&!(f.parties||[]).includes(pf))return false;
   if(!q)return true;return JSON.stringify(f).includes(q);
 });
 document.getElementById('b').innerHTML=rows.map((f,i)=>`<tr><td>${f.fid||i+1}</td><td>${esc(f.date||'')}</td><td>${esc(f.item||'')}</td><td class="content">${esc(f.content||'')}</td><td>${(f.parties||[]).map(p=>esc(D.parties[p]||p)).join('、')}</td><td>${esc((f.evidence_no||'')+' '+(f.locator||''))}</td><td>${esc(f.evidence_status||'')}</td></tr>`).join('');
}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
document.getElementById('q').oninput=render;pb.onchange=render;render();
</script></body></html>
"""
    html_out = tpl.replace("__TITLE__", html.escape(case.get("title", "案件"))).replace("__DATA__", payload)
    ph = os.path.join(outdir, "案件看板.html")
    open(ph, "w", encoding="utf-8").write(html_out)
    return {"files": ["案件看板.html", "案件看板数据.json"], "errors": [],
            "warnings": ["看板是内部庭审准备工具：法院不收 HTML；数据 JSON 可复现核对，前端壳不参与 digest 比对"]}
